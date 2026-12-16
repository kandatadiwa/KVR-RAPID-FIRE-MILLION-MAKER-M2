from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import Response

from kvr_rapid_fire.basket_harvest import IndependentBasketHarvester
from kvr_rapid_fire.config import get_settings
from kvr_rapid_fire.cross_asset import build_cross_asset_intelligence
from kvr_rapid_fire.execution import DemoExecutionEngine
from kvr_rapid_fire.execution_journal import ExecutionJournal
from kvr_rapid_fire.instruments import classify_approved_symbol
from kvr_rapid_fire.logging_config import configure_logging
from kvr_rapid_fire.mt5.adapter import MT5Adapter
from kvr_rapid_fire.portfolio_robustness import (
    build_walk_forward_portfolio_replay,
    build_walk_forward_robustness,
)
from kvr_rapid_fire.research import (
    audit_ohlc_history,
    build_causal_feature_dataset,
    evaluate_ema_parameter_stability,
    evaluate_predictive_model,
    evaluate_predictive_walk_forward,
    evaluate_walk_forward,
    run_ema_backtest,
    summarize_directional_trade_metrics,
)
from kvr_rapid_fire.safety import assert_read_only_demo
from kvr_rapid_fire.scanner import MarketScanner

settings = get_settings()
journal = ExecutionJournal(settings.journal_path)
configure_logging(settings.log_level)
logger = logging.getLogger("kvr.api")

state: dict[str, Any] = {
    "service": "KVR RAPID FIRE M2",
    "connection": "STARTING",
    "account_mode": "DEMO REQUIRED",
    "execution_mode": "READ_ONLY",
    "execution_report": None,
    "trading_enabled": bool(settings.execution_armed and settings.account_mode == "DEMO"),
    "execution_armed": bool(settings.execution_armed),
    "selected_lot_size": settings.default_lot_size,
    "basket_report": {
        "target_usd": 2.0,
        "global_portfolio": {
            "target_usd": 5.0, "realised_pnl_since_last_harvest": 0.0,
            "floating_net_pnl": 0.0, "combined_net_pnl": 0.0,
            "harvest_status": "IDLE", "completed_global_harvests": 0,
        },
        "symbols": [],
    },
    "journal_summary": journal.summary(),
    "entry_timeframe": "M1",
    "virtual_capital_usd": settings.virtual_capital_usd,
    "broker_balance": None,
    "server": None,
    "company": None,
    "currency": None,
    "universe_count": 0,
    "assessed_count": 0,
    "eligible_count": 0,
    "ranked": [],
    "errors": [],
    "last_scan": None,
    "last_error": None,
    "scan_interval_seconds": settings.scan_interval_seconds,
    "basket_poll_interval_seconds": settings.basket_poll_interval_seconds,
    "configuration_warnings": settings.configuration_warnings,
    "execution_limits": {
        "requested_max_total_open_risk": settings.max_total_open_risk,
        "effective_max_total_open_risk": settings.effective_max_total_open_risk,
        "requested_max_positions_per_asset": settings.max_positions_per_asset,
        "effective_max_positions_per_asset": settings.effective_max_positions_per_asset,
        "requested_max_total_open_positions": settings.max_total_open_positions,
        "effective_max_total_open_positions": settings.effective_max_total_open_positions,
    },
}
state_lock = threading.RLock()
scan_lock = threading.Lock()
execution_lock = threading.RLock()
adapter: MT5Adapter | None = None
scanner: MarketScanner | None = None
execution_engine: DemoExecutionEngine | None = None
basket_harvester: IndependentBasketHarvester | None = None
poll_task: asyncio.Task[None] | None = None
basket_task: asyncio.Task[None] | None = None


def snapshot() -> dict[str, Any]:
    with state_lock:
        return dict(state)


def update_state(**values: Any) -> None:
    with state_lock:
        state.update(values)


journaled_outcomes: set[tuple[str, str, str]] = {
    (
        (
            f"ENGINE_{row.get('engine')}"
            if row.get("event") == "ENGINE_SIGNAL"
            else str(row.get("event"))
        ),
        str(row.get("symbol", "")),
        str(row.get("signal_bar_time") or row.get("scan_time") or ""),
    )
    for row in journal.rows()
    if row.get("event") in {"SIGNAL", "ENTRY_BLOCKED", "ENGINE_SIGNAL"}
}


def _journal_scan_outcomes(report: dict[str, Any]) -> None:
    """Persist one signal assessment per symbol/M1 bar and every blocked entry."""
    scan_time = str(report.get("generated_at") or datetime.now(UTC).isoformat())
    trading_enabled = bool(snapshot().get("trading_enabled"))
    for candidate in report.get("ranked", []):
        symbol = str(candidate.get("symbol", ""))
        bar_time = str(candidate.get("signal_bar_time") or scan_time)
        key = ("SIGNAL", symbol, bar_time)
        if key not in journaled_outcomes:
            journal.record(
                "SIGNAL",
                symbol=symbol,
                timeframe="M1",
                signal_bar_time=candidate.get("signal_bar_time"),
                direction=candidate.get("direction"),
                regime=candidate.get("regime"),
                eligible=candidate.get("eligible"),
                setup=candidate.get("setup"),
                reason=candidate.get("reason"),
                execution_status=candidate.get("execution_status"),
                execution_reason=candidate.get("execution_reason"),
                score=candidate.get("score"),
                close=candidate.get("close"),
                atr=candidate.get("atr"),
                ema9=candidate.get("ema9"),
                ema21=candidate.get("ema21"),
                ema50=candidate.get("ema50"),
                spread=candidate.get("spread"),
                spread_atr_fraction=candidate.get("spread_atr_fraction"),
            )
            journaled_outcomes.add(key)

        for engine_signal in candidate.get("entry_engines", []):
            engine = str(engine_signal.get("engine", "UNKNOWN"))
            engine_key = (f"ENGINE_{engine}", symbol, bar_time)
            if engine_key not in journaled_outcomes:
                journal.record(
                    "ENGINE_SIGNAL",
                    engine=engine,
                    symbol=symbol,
                    timeframe="M1",
                    signal_bar_time=engine_signal.get("signal_bar_time"),
                    status=engine_signal.get("status"),
                    direction=engine_signal.get("direction"),
                    reason=engine_signal.get("reason"),
                    variant=engine_signal.get("variant"),
                    entry_price=engine_signal.get("entry_price"),
                    stop_loss=engine_signal.get("stop_loss"),
                    take_profit=engine_signal.get("take_profit"),
                )
                journaled_outcomes.add(engine_key)

        ready_signals = [
            signal for signal in candidate.get("entry_engines", [])
            if signal.get("status") == "READY"
            and signal.get("engine") in {"A", "B", "C"}
        ]
        if (
            trading_enabled
            and (ready_signals or bool(candidate.get("setup")))
            and candidate.get("execution_status") != "SUBMITTED"
        ):
            selected_signal = (
                sorted(
                    ready_signals,
                    key=lambda item: {"A": 0, "B": 1, "C": 2}.get(
                        str(item.get("engine")), 99
                    ),
                )[0]
                if ready_signals
                else candidate
            )
            blocked_key = ("ENTRY_BLOCKED", symbol, bar_time)
            if blocked_key not in journaled_outcomes:
                journal.record(
                    "ENTRY_BLOCKED",
                    symbol=symbol,
                    engine=selected_signal.get("engine"),
                    variant=selected_signal.get("variant"),
                    timeframe="M1",
                    signal_bar_time=selected_signal.get("signal_bar_time"),
                    direction=selected_signal.get("direction"),
                    reason=candidate.get("execution_reason") or "ENTRY_NOT_SUBMITTED",
                    requested_volume=snapshot().get("selected_lot_size"),
                )
                journaled_outcomes.add(blocked_key)

    for error in report.get("errors", []):
        journal.record(
            "SCAN_ERROR",
            symbol=error.get("symbol"),
            error=error.get("error"),
            scan_time=scan_time,
        )


def scan_once() -> dict[str, Any]:
    with scan_lock:
        return _scan_once_locked()


def _scan_once_locked() -> dict[str, Any]:
    if scanner is None:
        raise RuntimeError("MT5 scanner is not connected.")
    report = scanner.scan()
    account = adapter.account_snapshot() if adapter else {}
    if bool(snapshot().get("trading_enabled")):
        if basket_harvester is None or execution_engine is None:
            raise RuntimeError("DEMO execution services are not initialized.")
        engine_candidates: list[dict[str, Any]] = []
        selected_signal_by_symbol: dict[str, dict[str, Any]] = {}
        existing_entries = [
            item for item in journal.rows() if item.get("event") == "ENTRY"
        ]
        engine_counts = {
            engine: len({
                str(item.get("setup_id") or (
                    str(item.get("symbol")) + ":" + str(item.get("signal_bar_time"))
                ))
                for item in existing_entries if item.get("engine") == engine
            })
            for engine in ("A", "B", "C")
        }
        for row in report["ranked"]:
            symbol = str(row.get("symbol", ""))
            ready_signals = [
                signal for signal in row.get("entry_engines", [])
                if signal.get("status") == "READY"
                and signal.get("engine") in {"A", "B", "C"}
            ]
            if not ready_signals:
                continue
            # One two-leg basket per broker symbol. Prefer the least-used READY
            # engine from actual ENTRY records; deterministic tie-breaking avoids
            # permanently privileging engine A when several engines agree.
            signal = sorted(
                ready_signals,
                key=lambda item: (
                    engine_counts.get(str(item.get("engine")), 0),
                    (int(item.get("signal_bar_time") or 0) // 60
                     + {"A": 0, "B": 1, "C": 2}.get(str(item.get("engine")), 99)) % 3,
                ),
            )[0]
            selected_signal_by_symbol[symbol] = signal
            engine_candidates.append({
                "symbol": symbol,
                "setup": True,
                "engine": str(signal["engine"]),
                "variant": str(signal.get("variant") or ""),
                "signal_reason": str(signal.get("reason") or ""),
                "setup_id": (
                    f"{symbol}:{int(signal.get('signal_bar_time') or 0)}:"
                    f"{signal['engine']}"
                ),
                "ema9": float(row.get("ema9") or 0.0),
                "ema21": float(row.get("ema21") or 0.0),
                "ema50": float(row.get("ema50") or 0.0),
                "close": float(row.get("close") or 0.0),
                "score": float(row.get("score") or 0.0),
                "regime": str(row.get("regime") or ""),
                "direction": str(signal.get("direction", "")),
                "signal_bar_time": int(signal.get("signal_bar_time") or 0),
                "entry_price": float(signal.get("entry_price") or 0.0),
                "stop_loss": float(signal.get("stop_loss") or 0.0),
                "trigger_price": float(signal.get("trigger_price") or 0.0),
                "atr": float(row.get("atr") or 0.0),
            })
        with execution_lock:
            execution_report = execution_engine.process(engine_candidates)
        report["execution_mode"] = "DEMO_AUTO"
        report["execution"] = execution_report
        submitted_symbols = {
            str(order.get("symbol", ""))
            for order in execution_report.get("orders", [])
        }
        blocked_by_symbol = {
            str(item.get("symbol", "")): item
            for item in execution_report.get("blocked", [])
        }
        for row in report["ranked"]:
            symbol = str(row.get("symbol", ""))
            selected = selected_signal_by_symbol.get(symbol)
            row["execution_status"] = "NO_READY_SIGNAL"
            row["execution_reason"] = row.get("reason")
            if selected is None:
                continue
            if symbol in submitted_symbols:
                selected["execution_status"] = "SUBMITTED"
                selected["execution_reason"] = None
                row["execution_status"] = "SUBMITTED"
                row["execution_reason"] = None
            elif symbol in blocked_by_symbol:
                selected["execution_status"] = "BLOCKED"
                selected["execution_reason"] = blocked_by_symbol[symbol].get("reason")
                row["execution_status"] = "BLOCKED"
                row["execution_reason"] = selected["execution_reason"]
    else:
        report["execution_mode"] = "READ_ONLY"
        report["execution"] = {"mode": "READ_ONLY", "submitted": 0, "blocked": []}
        for candidate in report["ranked"]:
            ready = any(
                signal.get("status") == "READY"
                for signal in candidate.get("entry_engines", [])
            )
            candidate["execution_status"] = (
                "READY_BUT_STOPPED" if ready else "WAITING_FOR_SETUP"
            )
            candidate["execution_reason"] = (
                "NEW_ENTRIES_STOPPED" if ready else candidate.get("reason")
            )
    _journal_scan_outcomes(report)
    update_state(
        connection="CONNECTED",
        account_mode="DEMO",
        broker_balance=account.get("balance"),
        server=account.get("server"),
        company=account.get("company"),
        currency=account.get("currency"),
        universe_count=report["universe_count"],
        assessed_count=report["assessed_count"],
        eligible_count=report["eligible_count"],
        execution_mode=report["execution_mode"],
        execution_report=report["execution"],
        ranked=report["ranked"],
        errors=report["errors"],
        last_scan=report["generated_at"],
        last_error=None,
    )
    return report


def _manage_baskets() -> dict[str, Any]:
    if basket_harvester is None or scanner is None:
        return {
            "target_usd": 2.0,
            "global_portfolio": {"target_usd": 5.0, "harvest_status": "IDLE"},
            "symbols": [],
        }
    symbols = [str(item.get("symbol", "")) for item in snapshot().get("ranked", [])]
    with execution_lock:
        report = basket_harvester.manage(
            symbols,
            on_status=lambda value: update_state(basket_report=value),
        )
    update_state(journal_summary=journal.summary())
    return report


async def basket_loop() -> None:
    while True:
        try:
            report = await asyncio.to_thread(_manage_baskets)
            update_state(basket_report=report)
        except Exception:
            logger.exception("Independent DEMO basket-management cycle failed")
        await asyncio.sleep(settings.basket_poll_interval_seconds)


async def scan_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(scan_once)
        except Exception as exc:  # API remains available so the dashboard can show diagnostics.
            logger.exception("M2 scan cycle failed")
            update_state(connection="ERROR", last_error=str(exc))
        await asyncio.sleep(settings.scan_interval_seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global adapter, scanner, execution_engine, basket_harvester, poll_task, basket_task
    try:
        assert_read_only_demo(settings)
        adapter = MT5Adapter(terminal_path=settings.mt5_path or None)
        await asyncio.to_thread(adapter.connect)
        account = await asyncio.to_thread(adapter.account_snapshot)
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Connected account is not DEMO. M2 refuses to scan this account.")
        scanner = MarketScanner(
            adapter,
            bars=settings.m1_bars,
            max_spread_atr_fraction=settings.max_spread_atr_fraction,
            min_tick_age_seconds=settings.min_tick_age_seconds,
        )
        if settings.execution_armed:
            basket_harvester = IndependentBasketHarvester(
                adapter, target_usd=2.0, global_target_usd=5.0, journal=journal
            )
            execution_engine = DemoExecutionEngine(
                adapter,
                risk_per_trade=settings.risk_per_trade,
                max_total_open_risk=settings.effective_max_total_open_risk,
                max_positions_per_asset=settings.effective_max_positions_per_asset,
                max_total_open_positions=settings.effective_max_total_open_positions,
                max_spread_atr_fraction=settings.max_spread_atr_fraction,
                journal=journal,
                requested_volume=settings.default_lot_size,
            )
        update_state(
            connection="CONNECTED",
            account_mode="DEMO",
            broker_balance=account.get("balance"),
            server=account.get("server"),
            company=account.get("company"),
            currency=account.get("currency"),
            last_error=None,
        )
        poll_task = asyncio.create_task(scan_loop())
        if settings.execution_armed:
            basket_task = asyncio.create_task(basket_loop())
    except Exception as exc:
        logger.exception("M2 startup connection failed")
        update_state(connection="ERROR", last_error=str(exc))
    try:
        yield
    finally:
        if poll_task:
            poll_task.cancel()
            with suppress(asyncio.CancelledError):
                await poll_task
        if basket_task:
            basket_task.cancel()
            with suppress(asyncio.CancelledError):
                await basket_task
        if adapter:
            await asyncio.to_thread(adapter.shutdown)


app = FastAPI(
    title="KVR RAPID FIRE M2 API",
    version="0.2.0",
    description=(
        "DEMO-only full Market Watch M1 scanner with optional "
        "risk-capped automatic execution."
    ),
    lifespan=lifespan,
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "service": "KVR RAPID FIRE M2",
        "execution_mode": (
            "DEMO_AUTO"
            if bool(snapshot().get("trading_enabled"))
            else "READ_ONLY"
        ),
        "trading_enabled": bool(snapshot().get("trading_enabled")),
    }


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    return snapshot()


@app.post("/api/scan")
async def refresh_scan() -> dict[str, Any]:
    current = snapshot()
    if current["connection"] != "CONNECTED":
        detail = current["last_error"] or "MT5 is not connected."
        raise HTTPException(status_code=503, detail=detail)
    try:
        return await asyncio.to_thread(scan_once)
    except Exception as exc:
        update_state(last_error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/execution/start")
async def start_demo_execution(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    """Arm new DEMO entries with a user-selected broker-valid lot size."""
    requested = payload.get("lot_size")
    if requested is None:
        raise HTTPException(status_code=422, detail="A numeric lot_size is required.")
    try:
        lot_size = float(requested)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="A numeric lot_size is required.") from exc
    if lot_size <= 0:
        raise HTTPException(status_code=422, detail="lot_size must be greater than zero.")
    if not settings.execution_armed:
        raise HTTPException(
            status_code=403,
            detail="Execution is not armed in the DEMO configuration.",
        )
    if adapter is None or snapshot().get("connection") != "CONNECTED":
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(status_code=403, detail="KVR refuses execution outside a DEMO account.")
    symbols = [
        symbol for symbol in await asyncio.to_thread(adapter.market_watch_symbols)
        if classify_approved_symbol(symbol) is not None
    ]
    tradable_specs = []
    for symbol in symbols:
        info = await asyncio.to_thread(adapter.symbol_info, symbol)
        if info and info.get("visible") and info.get("trade_allowed"):
            tradable_specs.append((symbol, info))
    if not tradable_specs:
        raise HTTPException(
            status_code=409,
            detail="No tradable Market Watch instruments are available.",
        )
    if execution_engine is None or basket_harvester is None:
        raise HTTPException(status_code=503, detail="DEMO execution services were not initialized.")
    execution_engine.requested_volume = lot_size
    update_state(
        trading_enabled=True,
        selected_lot_size=lot_size,
        execution_mode="DEMO_AUTO",
        last_error=None,
    )
    return {
        "success": True,
        "mode": "DEMO_AUTO",
        "lot_size": lot_size,
        "note": (
            "Automatic READY-signal execution is active on DEMO for engines A, B and C. "
            "Priority is A, then B, then C; Engine B uses the proposed First Red Point rule."
            " This is a testable interpretation, not a user-specified formula."
        ),
    }


@app.post("/api/execution/stop")
def stop_demo_entries() -> dict[str, Any]:
    """Stop new entries; leave basket protection active for existing positions."""
    update_state(trading_enabled=False, execution_mode="READ_ONLY")
    return {
        "success": True,
        "mode": "READ_ONLY",
        "basket_management": "CONTINUES_FOR_EXISTING_POSITIONS",
    }


@app.post("/api/execution/close")
async def close_kvr_positions() -> dict[str, Any]:
    """Stop new entries and close only positions submitted by this KVR engine."""
    if not settings.execution_armed:
        raise HTTPException(
            status_code=403,
            detail="Position closing is not armed in the DEMO configuration.",
        )
    if adapter is None or snapshot().get("connection") != "CONNECTED":
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(status_code=403, detail="KVR refuses position closing outside DEMO.")
    update_state(trading_enabled=False, execution_mode="READ_ONLY")
    closed: list[int] = []
    failed: list[dict[str, Any]] = []
    with execution_lock:
        positions = await asyncio.to_thread(adapter.positions)
        for position in positions:
            if int(position.get("magic") or 0) != 26112901:
                continue
            ticket = int(position["ticket"])
            try:
                result = await asyncio.to_thread(adapter.close_position, ticket)
                if result.get("success"):
                    closed.append(ticket)
                    journal.record(
                        "MANUAL_CLOSE",
                        symbol=position.get("symbol"),
                        ticket=ticket,
                        close_deal_ticket=result.get("deal"),
                        volume=position.get("volume"),
                        reason="USER_REQUESTED_CLOSE_KVR_POSITIONS",
                    )
                else:
                    failed.append({
                        "ticket": ticket,
                        "symbol": position.get("symbol"),
                        "error": result.get("error", "BROKER_CLOSE_REJECTED"),
                    })
            except Exception as exc:
                failed.append({
                    "ticket": ticket,
                    "symbol": position.get("symbol"),
                    "error": str(exc),
                })
    update_state(journal_summary=journal.summary())
    return {
        "success": not failed,
        "new_entries": "STOPPED",
        "closed_tickets": closed,
        "failed": failed,
        "note": (
            "Only KVR-tagged DEMO positions were targeted; "
            "manual/non-KVR positions were left untouched."
        ),
    }


@app.get("/api/safety")
def safety() -> dict[str, Any]:
    return {
        "account_mode_required": "DEMO",
        "execution_mode": (
            "DEMO_AUTO"
            if bool(snapshot().get("trading_enabled"))
            else "READ_ONLY"
        ),
        "trading_enabled": bool(snapshot().get("trading_enabled")),
        "execution_armed": settings.execution_armed,
        "order_submission_available": (
            bool(snapshot().get("trading_enabled")) and settings.execution_armed
        ),
        "order_modification_available": False,
        "position_closing_available": (
            bool(snapshot().get("trading_enabled")) and settings.execution_armed
        ),
        "independent_symbol_basket_harvesting": (
            bool(snapshot().get("trading_enabled")) and settings.execution_armed
        ),
        "basket_target_usd": 2.0,
        "global_portfolio_harvest_target_usd": 5.0,
        "risk_per_trade": settings.risk_per_trade,
        "max_total_open_risk": settings.effective_max_total_open_risk,
        "max_positions_per_asset": settings.effective_max_positions_per_asset,
        "entry_timeframe": "M1",
        "virtual_capital_usd": settings.virtual_capital_usd,
    }



@app.get("/api/journal/summary")
def get_journal_summary() -> dict[str, Any]:
    return journal.summary()


@app.get("/api/journal/export")
def export_execution_journal() -> Response:
    return Response(
        content=journal.export_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="KVR_execution_journal.csv"'},
    )


@app.post("/api/research/backtest/{symbol}")
async def research_backtest(
    symbol: str,
    fast_period: int = Query(default=9, ge=2, le=200),
    medium_period: int = Query(default=21, ge=2, le=300),
    slow_period: int = Query(default=50, ge=2, le=500),
    holding_bars: int = Query(default=5, ge=1, le=500),
    bars_count: int = Query(default=50000, ge=100, le=100000),
    spread_bps_round_trip: float = Query(..., ge=0),
    commission_bps_round_trip: float = Query(..., ge=0),
    slippage_bps_per_side: float = Query(..., ge=0),
    test_start_fraction: float = Query(default=0.70, gt=0, lt=1),
) -> dict[str, Any]:
    """Run a read-only historical research backtest on closed M1 bars from DEMO MT5."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    try:
        account = await asyncio.to_thread(adapter.account_snapshot)
        if account.get("trade_mode") != "DEMO":
            raise HTTPException(
                status_code=403,
                detail="M2 safety block: research backtests require a DEMO account.",
            )
        visible_symbols = [
            item for item in await asyncio.to_thread(adapter.market_watch_symbols)
            if classify_approved_symbol(item) is not None
        ]
        if symbol not in visible_symbols:
            raise HTTPException(
                status_code=404,
                detail="Symbol is outside KVR approved assets (XAUUSD, EURUSD, GBPUSD).",
            )
        history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
        report = await asyncio.to_thread(
            run_ema_backtest,
            history,
            fast_period=fast_period,
            medium_period=medium_period,
            slow_period=slow_period,
            holding_bars=holding_bars,
            spread_bps_round_trip=spread_bps_round_trip,
            commission_bps_round_trip=commission_bps_round_trip,
            slippage_bps_per_side=slippage_bps_per_side,
            test_start_fraction=test_start_fraction,
        )
        return {
            "symbol": symbol,
            "account_mode": "DEMO",
            "execution_mode": "READ_ONLY",
            "generated_at": datetime.now(UTC).isoformat(),
            **report,
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Historical research backtest failed for %s", symbol)
        raise HTTPException(status_code=503, detail=str(exc)) from exc




@app.post("/api/research/market-data/{symbol}")
async def research_market_data_export(
    symbol: str,
    bars_count: int = Query(default=50000, ge=100, le=100000),
) -> dict[str, Any]:
    """Export closed DEMO M1 OHLC and broker-reported bar spread for external audit."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    try:
        account = await asyncio.to_thread(adapter.account_snapshot)
        if account.get("trade_mode") != "DEMO":
            raise HTTPException(
                status_code=403,
                detail="M2 safety block: market-data export requires a DEMO account.",
            )
        visible_symbols = await asyncio.to_thread(adapter.market_watch_symbols)
        if symbol not in visible_symbols:
            raise HTTPException(
                status_code=404,
                detail="Symbol is not present in the visible Market Watch universe.",
            )
        history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
        history_quality = await asyncio.to_thread(audit_ohlc_history, history)
        symbol_info = await asyncio.to_thread(adapter.symbol_info, symbol)
        timestamps = [int(row["time"]) for row in history if "time" in row]
        return {
            "symbol": symbol,
            "timeframe": "M1",
            "account_mode": "DEMO",
            "execution_mode": "READ_ONLY",
            "server": account.get("server"),
            "company": account.get("company"),
            "currency": account.get("currency"),
            "generated_at": datetime.now(UTC).isoformat(),
            "requested_bars": bars_count,
            "received_bars": len(history),
            "history_window": {
                "first_bar_time": timestamps[0] if timestamps else None,
                "last_bar_time": timestamps[-1] if timestamps else None,
                "span_days": (
                    (timestamps[-1] - timestamps[0]) / 86400.0
                    if len(timestamps) >= 2
                    else 0.0
                ),
            },
            "history_quality": history_quality,
            "symbol_contract": (
                {
                    key: symbol_info.get(key)
                    for key in (
                        "digits",
                        "point",
                        "tick_size",
                        "tick_value",
                        "volume_min",
                        "volume_step",
                        "contract_size",
                        "currency_base",
                        "currency_profit",
                        "currency_margin",
                    )
                }
                if symbol_info
                else None
            ),
            "cost_capture": {
                "bar_spread_field": "spread in broker points per M1 bar",
                "commission_bps_round_trip": None,
                "slippage_bps_per_side": None,
                "note": (
                    "Commission and slippage are not present in OHLC history and "
                    "must be supplied explicitly for net-return evaluation."
                ),
            },
            "bars": history,
            "interpretation": (
                "The export contains closed M1 bars only; the current forming candle "
                "is excluded by the MT5 adapter. Broker-reported spread is retained "
                "in points when available. It is not a tick-by-tick executable spread "
                "series. Commission and slippage are not inferred. Gaps are elapsed-time "
                "observations and are not automatically classified as missing sessions. "
                "This endpoint is DEMO-only and READ-ONLY."
            ),
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("DEMO M1 market-data export failed for %s", symbol)
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/research/features/{symbol}")
async def research_feature_dataset(
    symbol: str,
    bars_count: int = Query(default=50000, ge=100, le=100000),
    horizon_bars: int = Query(default=5, ge=1, le=500),
    min_history_bars: int = Query(default=50, ge=50, le=1000),
) -> dict[str, Any]:
    """Export causal M1 predictors with explicitly future-dependent research targets."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    try:
        account = await asyncio.to_thread(adapter.account_snapshot)
        if account.get("trade_mode") != "DEMO":
            raise HTTPException(
                status_code=403,
                detail="M2 safety block: feature research requires a DEMO account.",
            )
        visible_symbols = await asyncio.to_thread(adapter.market_watch_symbols)
        if symbol not in visible_symbols:
            raise HTTPException(
                status_code=404,
                detail="Symbol is not present in the visible Market Watch universe.",
            )
        history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
        records = await asyncio.to_thread(
            build_causal_feature_dataset,
            history,
            horizon_bars=horizon_bars,
            min_history_bars=min_history_bars,
        )
        return {
            "symbol": symbol,
            "account_mode": "DEMO",
            "execution_mode": "READ_ONLY",
            "generated_at": datetime.now(UTC).isoformat(),
            "requested_bars": bars_count,
            "received_bars": len(history),
            "dataset_count": len(records),
            "feature_names": list(records[0]["features"]) if records else [],
            "parameters": {
                "horizon_bars": horizon_bars,
                "min_history_bars": min_history_bars,
                "target": "close_to_close_forward_return",
            },
            "rows": records,
            "interpretation": (
                "Predictor features use completed OHLC bars at or before each row timestamp. "
                "The forward_return target uses a future close and label_end_time records "
                "the exact future boundary. Targets are raw long-direction returns and "
                "exclude spread, commission, slippage, financing, and position sizing. "
                "Do not use target fields as live predictors. Apply chronological splits "
                "and an embargo that respects each label_end_time before model evaluation."
            ),
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("M1 feature dataset export failed for %s", symbol)
        raise HTTPException(status_code=503, detail=str(exc)) from exc




@app.post("/api/research/model/{symbol}")
async def research_predictive_model(
    symbol: str,
    costs: Annotated[dict[str, float], Body()],
    bars_count: int = Query(default=50000, ge=500, le=100000),
    horizon_bars: int = Query(default=5, ge=1, le=500),
    embargo_bars: int = Query(default=5, ge=0, le=1000),
    min_validation_trades: int = Query(default=10, ge=1, le=1000),
    min_test_trades: int = Query(default=30, ge=1, le=5000),
) -> dict[str, Any]:
    """Train and evaluate a causal logistic baseline on one visible DEMO instrument."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    required_costs = (
        "spread_bps_round_trip",
        "commission_bps_round_trip",
        "slippage_bps_per_side",
    )
    missing = [key for key in required_costs if key not in costs]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Missing explicit transaction-cost assumptions: {', '.join(missing)}",
        )
    if embargo_bars < horizon_bars:
        raise HTTPException(
            status_code=422,
            detail="embargo_bars must be at least horizon_bars to prevent label overlap.",
        )
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(
            status_code=403,
            detail="M2 safety block: predictive research requires a DEMO account.",
        )
    visible_symbols = await asyncio.to_thread(adapter.market_watch_symbols)
    if symbol not in visible_symbols:
        raise HTTPException(
            status_code=404,
            detail="Symbol is not present in the visible Market Watch universe.",
        )
    try:
        history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
        quality = audit_ohlc_history(history)
        records = await asyncio.to_thread(
            build_causal_feature_dataset,
            history,
            horizon_bars=horizon_bars,
            min_history_bars=50,
        )
        report = await asyncio.to_thread(
            evaluate_predictive_model,
            records,
            spread_bps_round_trip=costs["spread_bps_round_trip"],
            commission_bps_round_trip=costs["commission_bps_round_trip"],
            slippage_bps_per_side=costs["slippage_bps_per_side"],
            embargo_bars=embargo_bars,
            min_validation_trades=min_validation_trades,
            min_test_trades=min_test_trades,
        )
        first_time = int(history[0]["time"]) if history else None
        last_time = int(history[-1]["time"]) if history else None
        return {
            "symbol": symbol,
            "account_mode": "DEMO",
            "execution_mode": "READ_ONLY",
            "generated_at": datetime.now(UTC).isoformat(),
            "history": {
                "requested_bars": bars_count,
                "received_bars": len(history),
                "feature_rows": len(records),
                "first_bar_time": first_time,
                "last_bar_time": last_time,
                "request_fulfilled": len(history) >= bars_count,
                "quality": quality,
            },
            "parameters": {
                "horizon_bars": horizon_bars,
                "embargo_bars": embargo_bars,
                "minimum_validation_trades": min_validation_trades,
                "minimum_test_trades": min_test_trades,
            },
            "report": report,
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Predictive model research failed for %s", symbol)
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/research/model-all")
async def research_predictive_model_all(
    costs_by_symbol: Annotated[dict[str, dict[str, float]], Body()],
    bars_count: int = Query(default=50000, ge=500, le=100000),
    horizon_bars: int = Query(default=5, ge=1, le=500),
    embargo_bars: int = Query(default=5, ge=0, le=1000),
    min_validation_trades: int = Query(default=10, ge=1, le=1000),
    min_test_trades: int = Query(default=30, ge=1, le=5000),
) -> dict[str, Any]:
    """Evaluate the predictive baseline independently across visible DEMO Market Watch."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    if embargo_bars < horizon_bars:
        raise HTTPException(
            status_code=422,
            detail="embargo_bars must be at least horizon_bars to prevent label overlap.",
        )
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(
            status_code=403,
            detail="M2 safety block: predictive research requires a DEMO account.",
        )

    symbols = await asyncio.to_thread(adapter.market_watch_symbols)
    required_costs = (
        "spread_bps_round_trip",
        "commission_bps_round_trip",
        "slippage_bps_per_side",
    )
    results: list[dict[str, Any]] = []
    for symbol in symbols:
        assumptions = costs_by_symbol.get(symbol)
        if assumptions is None:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": "No instrument-specific transaction-cost assumptions supplied.",
            })
            continue
        missing = [key for key in required_costs if key not in assumptions]
        if missing:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": f"Missing cost assumptions: {', '.join(missing)}",
            })
            continue
        try:
            history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
            quality = audit_ohlc_history(history)
            records = await asyncio.to_thread(
                build_causal_feature_dataset,
                history,
                horizon_bars=horizon_bars,
                min_history_bars=50,
            )
            report = await asyncio.to_thread(
                evaluate_predictive_model,
                records,
                spread_bps_round_trip=assumptions["spread_bps_round_trip"],
                commission_bps_round_trip=assumptions["commission_bps_round_trip"],
                slippage_bps_per_side=assumptions["slippage_bps_per_side"],
                embargo_bars=embargo_bars,
                min_validation_trades=min_validation_trades,
                min_test_trades=min_test_trades,
            )
            results.append({
                "symbol": symbol,
                "status": "COMPLETED",
                "history": {
                    "requested_bars": bars_count,
                    "received_bars": len(history),
                    "feature_rows": len(records),
                    "first_bar_time": int(history[0]["time"]) if history else None,
                    "last_bar_time": int(history[-1]["time"]) if history else None,
                    "request_fulfilled": len(history) >= bars_count,
                    "quality": quality,
                },
                "cost_assumptions_bps": assumptions,
                "report": report,
            })
        except Exception as exc:
            logger.exception("Predictive batch research failed for %s", symbol)
            results.append({
                "symbol": symbol,
                "status": "FAILED",
                "error": str(exc),
            })

    completed = [item for item in results if item["status"] == "COMPLETED"]
    candidates = [
        item for item in completed
        if item["report"]["status"] == "RESEARCH_CANDIDATE"
    ]
    cross_asset = build_cross_asset_intelligence(
        results,
        universe_count=len(symbols),
        virtual_capital=100.0,
    )
    return {
        "account_mode": "DEMO",
        "execution_mode": "READ_ONLY",
        "generated_at": datetime.now(UTC).isoformat(),
        "universe_count": len(symbols),
        "completed_count": len(completed),
        "candidate_count": len(candidates),
        "cross_asset_intelligence": cross_asset,
        "skipped_count": sum(item["status"] == "SKIPPED" for item in results),
        "failed_count": sum(item["status"] == "FAILED" for item in results),
        "parameters": {
            "bars_count": bars_count,
            "horizon_bars": horizon_bars,
            "embargo_bars": embargo_bars,
            "minimum_validation_trades": min_validation_trades,
            "minimum_test_trades": min_test_trades,
            "model": "STANDARDIZED_LOGISTIC_REGRESSION",
        },
        "results": results,
        "interpretation": (
            "Each visible Market Watch instrument is fitted and evaluated independently. "
            "Feature scaling/model fitting use each instrument's training partition; "
            "threshold selection uses its validation partition; test data remains "
            "untouched until final evaluation. Per-symbol cost assumptions are mandatory. "
            "A candidate label is a research gate, not proof of durable edge and never "
            "authorizes order execution. This endpoint is DEMO-only and READ-ONLY."
        ),
    }


@app.post("/api/research/model-walk-forward-all")
async def research_predictive_walk_forward_all(
    costs_by_symbol: Annotated[dict[str, dict[str, float]], Body()],
    bars_count: int = Query(default=50000, ge=500, le=100000),
    horizon_bars: int = Query(default=5, ge=1, le=500),
    embargo_bars: int = Query(default=5, ge=0, le=1000),
    min_validation_trades: int = Query(default=10, ge=1, le=1000),
    min_test_trades: int = Query(default=10, ge=1, le=1000),
    model_epochs: int = Query(default=60, ge=10, le=200),
) -> dict[str, Any]:
    """Run expanding-window predictive walk-forward tests across visible DEMO symbols."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    if embargo_bars < horizon_bars:
        raise HTTPException(
            status_code=422,
            detail="embargo_bars must be at least horizon_bars to prevent label overlap.",
        )
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(
            status_code=403,
            detail="M2 safety block: predictive walk-forward research requires a DEMO account.",
        )

    symbols = await asyncio.to_thread(adapter.market_watch_symbols)
    required_costs = (
        "spread_bps_round_trip",
        "commission_bps_round_trip",
        "slippage_bps_per_side",
    )
    results: list[dict[str, Any]] = []
    for symbol in symbols:
        assumptions = costs_by_symbol.get(symbol)
        if assumptions is None:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": "No instrument-specific transaction-cost assumptions supplied.",
            })
            continue
        missing = [key for key in required_costs if key not in assumptions]
        if missing:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": f"Missing cost assumptions: {', '.join(missing)}",
            })
            continue
        try:
            history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
            quality = audit_ohlc_history(history)
            records = await asyncio.to_thread(
                build_causal_feature_dataset,
                history,
                horizon_bars=horizon_bars,
                min_history_bars=50,
            )
            report = await asyncio.to_thread(
                evaluate_predictive_walk_forward,
                records,
                spread_bps_round_trip=assumptions["spread_bps_round_trip"],
                commission_bps_round_trip=assumptions["commission_bps_round_trip"],
                slippage_bps_per_side=assumptions["slippage_bps_per_side"],
                embargo_bars=embargo_bars,
                min_validation_trades=min_validation_trades,
                min_test_trades=min_test_trades,
                model_epochs=model_epochs,
            )
            results.append({
                "symbol": symbol,
                "status": "COMPLETED",
                "history": {
                    "requested_bars": bars_count,
                    "received_bars": len(history),
                    "feature_rows": len(records),
                    "first_bar_time": int(history[0]["time"]) if history else None,
                    "last_bar_time": int(history[-1]["time"]) if history else None,
                    "request_fulfilled": len(history) >= bars_count,
                    "quality": quality,
                },
                "cost_assumptions_bps": assumptions,
                "report": report,
            })
        except Exception as exc:
            logger.exception("Predictive walk-forward research failed for %s", symbol)
            results.append({
                "symbol": symbol,
                "status": "FAILED",
                "error": str(exc),
            })

    completed = [item for item in results if item["status"] == "COMPLETED"]
    cross_asset_robustness = build_walk_forward_robustness(results)
    walk_forward_portfolio = build_walk_forward_portfolio_replay(
        results,
        universe_count=len(symbols),
        virtual_capital=100.0,
    )
    return {
        "account_mode": "DEMO",
        "execution_mode": "READ_ONLY",
        "generated_at": datetime.now(UTC).isoformat(),
        "universe_count": len(symbols),
        "completed_count": len(completed),
        "skipped_count": sum(item["status"] == "SKIPPED" for item in results),
        "failed_count": sum(item["status"] == "FAILED" for item in results),
        "cross_asset_robustness": cross_asset_robustness,
        "walk_forward_portfolio": walk_forward_portfolio,
        "parameters": {
            "bars_count": bars_count,
            "horizon_bars": horizon_bars,
            "embargo_bars": embargo_bars,
            "minimum_validation_trades": min_validation_trades,
            "minimum_test_trades_per_fold": min_test_trades,
            "model_epochs": model_epochs,
            "initial_train_fraction": 0.45,
            "validation_fraction": 0.10,
            "test_fraction": 0.10,
            "step_fraction": 0.10,
            "model": "STANDARDIZED_LOGISTIC_REGRESSION",
        },
        "results": results,
        "interpretation": (
            "Each visible DEMO Market Watch instrument is evaluated with an expanding "
            "training window, a validation-only threshold choice, and successive "
            "non-overlapping held-out test folds. Scaling and model weights are refit "
            "inside each fold. Per-symbol costs are mandatory. This endpoint is "
            "DEMO-only and READ-ONLY; no execution is available or authorized."
        ),
    }


@app.post("/api/research/backtest-all")
async def research_backtest_all(
    costs_by_symbol: Annotated[dict[str, dict[str, float]], Body()],
    fast_period: int = Query(default=9, ge=2, le=200),
    medium_period: int = Query(default=21, ge=2, le=300),
    slow_period: int = Query(default=50, ge=2, le=500),
    holding_bars: int = Query(default=5, ge=1, le=500),
    bars_count: int = Query(default=50000, ge=100, le=100000),
    test_start_fraction: float = Query(default=0.70, gt=0, lt=1),
) -> dict[str, Any]:
    """Run isolated historical backtests for every visible Market Watch symbol.

    Transaction-cost assumptions are mandatory per symbol. A failure or missing
    cost configuration for one instrument is reported without aborting the batch.
    """
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(
            status_code=403,
            detail="M2 safety block: research backtests require a DEMO account.",
        )

    symbols = await asyncio.to_thread(adapter.market_watch_symbols)
    results: list[dict[str, Any]] = []
    for symbol in symbols:
        assumptions = costs_by_symbol.get(symbol)
        if assumptions is None:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": "No instrument-specific transaction-cost assumptions supplied.",
            })
            continue
        required_costs = (
            "spread_bps_round_trip",
            "commission_bps_round_trip",
            "slippage_bps_per_side",
        )
        missing = [key for key in required_costs if key not in assumptions]
        if missing:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": f"Missing cost assumptions: {', '.join(missing)}",
            })
            continue
        try:
            history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
            report = await asyncio.to_thread(
                run_ema_backtest,
                history,
                fast_period=fast_period,
                medium_period=medium_period,
                slow_period=slow_period,
                holding_bars=holding_bars,
                spread_bps_round_trip=assumptions["spread_bps_round_trip"],
                commission_bps_round_trip=assumptions["commission_bps_round_trip"],
                slippage_bps_per_side=assumptions["slippage_bps_per_side"],
                test_start_fraction=test_start_fraction,
            )
            results.append({"symbol": symbol, "status": "COMPLETED", **report})
        except Exception as exc:
            logger.exception("Multi-asset historical research failed for %s", symbol)
            results.append({
                "symbol": symbol,
                "status": "FAILED",
                "error": str(exc),
            })

    completed = [item for item in results if item["status"] == "COMPLETED"]
    return {
        "account_mode": "DEMO",
        "execution_mode": "READ_ONLY",
        "generated_at": datetime.now(UTC).isoformat(),
        "universe_count": len(symbols),
        "completed_count": len(completed),
        "skipped_count": sum(item["status"] == "SKIPPED" for item in results),
        "failed_count": sum(item["status"] == "FAILED" for item in results),
        "parameters": {
            "fast_period": fast_period,
            "medium_period": medium_period,
            "slow_period": slow_period,
            "holding_bars": holding_bars,
            "bars_count": bars_count,
            "test_start_fraction": test_start_fraction,
        },
        "results": results,
        "interpretation": (
            "Each visible Market Watch instrument is evaluated independently with "
            "its own explicitly supplied transaction-cost assumptions. Missing cost "
            "assumptions are skipped; an instrument-level data or backtest failure "
            "does not stop the remaining universe. Results are simplified OHLC "
            "research, not broker fill simulation or evidence of future profitability."
        ),
    }


@app.post("/api/research/validate-all")
async def research_validate_all(
    costs_by_symbol: Annotated[dict[str, dict[str, float]], Body()],
    bars_count: int = Query(default=50000, ge=500, le=100000),
    holding_bars: int = Query(default=5, ge=1, le=500),
    test_start_fraction: float = Query(default=0.70, gt=0, lt=1),
) -> dict[str, Any]:
    """Run a per-instrument empirical validation suite on the visible DEMO universe."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(
            status_code=403,
            detail="M2 safety block: empirical validation requires a DEMO account.",
        )

    symbols = await asyncio.to_thread(adapter.market_watch_symbols)
    parameter_sets = [
        {"fast_period": 5, "medium_period": 13, "slow_period": 34},
        {"fast_period": 8, "medium_period": 21, "slow_period": 55},
        {"fast_period": 9, "medium_period": 21, "slow_period": 50},
        {"fast_period": 10, "medium_period": 30, "slow_period": 60},
        {"fast_period": 12, "medium_period": 26, "slow_period": 55},
    ]
    results: list[dict[str, Any]] = []
    for symbol in symbols:
        quality: dict[str, Any] | None = None
        history_window: dict[str, Any] | None = None
        assumptions = costs_by_symbol.get(symbol)
        if assumptions is None:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": "No instrument-specific transaction-cost assumptions supplied.",
            })
            continue
        required = (
            "spread_bps_round_trip",
            "commission_bps_round_trip",
            "slippage_bps_per_side",
        )
        missing = [key for key in required if key not in assumptions]
        if missing:
            results.append({
                "symbol": symbol,
                "status": "SKIPPED",
                "error": f"Missing cost assumptions: {', '.join(missing)}",
            })
            continue
        try:
            history = await asyncio.to_thread(adapter.m1_rates, symbol, bars_count)
            quality = audit_ohlc_history(history)
            first_time = int(history[0]["time"]) if history else None
            last_time = int(history[-1]["time"]) if history else None
            history_window = {
                "requested_bars": bars_count,
                "received_bars": len(history),
                "first_bar_time": first_time,
                "last_bar_time": last_time,
                "span_days": (
                    round((last_time - first_time) / 86400.0, 2)
                    if first_time is not None and last_time is not None
                    else 0.0
                ),
                "request_fulfilled": len(history) >= bars_count,
            }
            baseline = await asyncio.to_thread(
                run_ema_backtest,
                history,
                fast_period=9,
                medium_period=21,
                slow_period=50,
                holding_bars=holding_bars,
                spread_bps_round_trip=assumptions["spread_bps_round_trip"],
                commission_bps_round_trip=assumptions["commission_bps_round_trip"],
                slippage_bps_per_side=assumptions["slippage_bps_per_side"],
                test_start_fraction=test_start_fraction,
            )
            baseline["directional_metrics"] = summarize_directional_trade_metrics(
                baseline["trades"]
            )

            validation: dict[str, Any] = {
                "parameter_stability": None,
                "walk_forward_gross": None,
                "walk_forward_net": None,
                "warnings": [],
            }
            if not history_window["request_fulfilled"]:
                validation["warnings"].append(
                    "MT5 returned fewer M1 bars than requested; increase terminal Max bars "
                    "in chart or load more history."
                )
            try:
                validation["parameter_stability"] = await asyncio.to_thread(
                    evaluate_ema_parameter_stability,
                    history,
                    parameter_sets,
                    horizon_bars=holding_bars,
                    spread_bps_round_trip=assumptions["spread_bps_round_trip"],
                    commission_bps_round_trip=assumptions["commission_bps_round_trip"],
                    slippage_bps_per_side=assumptions["slippage_bps_per_side"],
                    min_test_samples=10,
                )
            except ValueError as exc:
                validation["warnings"].append(
                    f"EMA parameter stability unavailable: {exc}"
                )

            trades = baseline["trades"]
            if len(trades) >= 10:
                gross_records = [
                    {"time": trade["signal_time"], "forward_return": trade["gross_forward_return"]}
                    for trade in trades
                ]
                net_records = [
                    {"time": trade["signal_time"], "forward_return": trade["net_forward_return"]}
                    for trade in trades
                ]
                try:
                    validation["walk_forward_gross"] = evaluate_walk_forward(
                        gross_records, embargo_bars=0
                    )
                    validation["walk_forward_net"] = evaluate_walk_forward(
                        net_records, embargo_bars=0
                    )
                except ValueError as exc:
                    validation["warnings"].append(
                        f"Walk-forward evaluation unavailable: {exc}"
                    )
            else:
                validation["warnings"].append(
                    "Walk-forward evaluation requires at least 10 baseline trades."
                )

            results.append({
                "symbol": symbol,
                "status": "COMPLETED",
                "history_quality": quality,
                "history_window": history_window,
                "baseline": baseline,
                "validation": validation,
            })
        except Exception as exc:
            logger.exception("Empirical validation failed for %s", symbol)
            results.append({
                "symbol": symbol,
                "status": "FAILED",
                "error": str(exc),
                "history_quality": quality,
                "history_window": history_window,
            })

    completed = [item for item in results if item["status"] == "COMPLETED"]
    return {
        "account_mode": "DEMO",
        "execution_mode": "READ_ONLY",
        "generated_at": datetime.now(UTC).isoformat(),
        "universe_count": len(symbols),
        "completed_count": len(completed),
        "skipped_count": sum(item["status"] == "SKIPPED" for item in results),
        "failed_count": sum(item["status"] == "FAILED" for item in results),
        "parameters": {
            "bars_count": bars_count,
            "holding_bars": holding_bars,
            "baseline_ema": {"fast_period": 9, "medium_period": 21, "slow_period": 50},
            "stability_parameter_sets": parameter_sets,
            "test_start_fraction": test_start_fraction,
        },
        "results": results,
        "interpretation": (
            "Every visible Market Watch symbol is processed independently. The baseline "
            "uses next-bar-open, fixed-horizon, non-overlapping trades; BUY and SELL "
            "metrics are separated and both gross and estimated net outcomes are shown. "
            "EMA stability uses a shared chronological test window; walk-forward folds "
            "are reported only when the baseline trade sample is sufficient. Data gaps "
            "are observations, not automatically classified as missing candles. Cost "
            "assumptions are estimates, not verified broker fills. This research does "
            "not establish future profitability and cannot place or manage orders."
        ),
    }
