from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import threading
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse

from kvr_rapid_fire.broker_archive import (
    BrokerDealArchive,
    account_scoped_archive_path,
)
from kvr_rapid_fire.broker_journal import (
    attach_campaign_metadata,
    reconcile_broker_deals,
    summarize_closed_positions,
)
from kvr_rapid_fire.config import get_settings
from kvr_rapid_fire.asset_universe import classify_tradable_symbol, direction_permitted
from kvr_rapid_fire.cross_asset import build_cross_asset_intelligence
from kvr_rapid_fire.ema_outcomes import evaluate_ema_reaction_outcomes
from kvr_rapid_fire.execution import DemoExecutionEngine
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
from kvr_rapid_fire.scenario_outcomes import evaluate_scenario_outcomes

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("kvr.api")

state: dict[str, Any] = {
    "service": "KVR RAPID FIRE M2",
    "bot_version_id": settings.bot_version_id,
    "magic_number": settings.magic_number,
    "version_trade_history_count": 0,
    "connection": "STARTING",
    "account_mode": "DEMO REQUIRED",
    "execution_mode": "READ_ONLY",
    "execution_report": None,
    "execution_active": False,
    "selected_lot_size": None,
    "entry_timeframe": "M1",
    "virtual_capital_usd": settings.virtual_capital_usd,
    "basket_profit_target_usd": settings.basket_profit_target_usd,
    "basket_loss_limit_usd": settings.max_basket_loss_usd,
    "broker_balance": None,
    "server": None,
    "company": None,
    "currency": None,
    "universe_count": 0,
    "assessed_count": 0,
    "eligible_count": 0,
    "ema_journal_errors": [],
    "timeframe_context_errors": [],
    "market_structure_errors": [],
    "scenario_journal_errors": [],
    "ranked": [],
    "errors": [],
    "last_scan": None,
    "last_error": None,
    "scan_interval_seconds": settings.scan_interval_seconds,
}
state_lock = threading.RLock()
scan_lock = threading.Lock()
adapter: MT5Adapter | None = None
scanner: MarketScanner | None = None
execution_engine: DemoExecutionEngine | None = None
poll_task: asyncio.Task[None] | None = None
manager_task: asyncio.Task[None] | None = None
archive_task: asyncio.Task[None] | None = None
broker_archive: BrokerDealArchive | None = None


def snapshot() -> dict[str, Any]:
    with state_lock:
        return dict(state)


def update_state(**values: Any) -> None:
    with state_lock:
        state.update(values)


def scan_once() -> dict[str, Any]:
    with scan_lock:
        return _scan_once_locked()


def _scan_once_locked() -> dict[str, Any]:
    if scanner is None:
        raise RuntimeError("MT5 scanner is not connected.")
    report = scanner.scan()
    account = adapter.account_snapshot() if adapter else {}
    if execution_engine is not None:
        active = bool(snapshot().get("execution_active"))
        execution_report = execution_engine.process(report["ranked"], allow_entries=active)
        report["execution_mode"] = "DEMO_AUTO" if active else "DEMO_MANAGEMENT_ONLY"
        report["execution"] = execution_report
    else:
        report["execution_mode"] = "READ_ONLY"
        report["execution"] = {"mode": "READ_ONLY", "submitted": 0, "blocked": []}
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
        ema_journal_errors=report.get("ema_journal_errors", []),
        timeframe_context_errors=report.get("timeframe_context_errors", []),
        market_structure_errors=report.get("market_structure_errors", []),
        scenario_journal_errors=report.get("scenario_journal_errors", []),
        ema_tick_history_errors=report.get("ema_tick_history_errors", []),
        execution_mode=report["execution_mode"],
        execution_report=report["execution"],
        ranked=report["ranked"],
        errors=report["errors"],
        last_scan=report["generated_at"],
        last_error=None,
    )
    return report


def _latch_account_identity_mismatch(exc: Exception) -> None:
    """Pause all automated activity if MT5 switches to another DEMO account."""
    if "account identity changed" in str(exc).lower():
        update_state(
            connection="ERROR",
            execution_active=False,
            execution_mode="READ_ONLY",
            basket_management=None,
            last_error=str(exc),
            basket_monitor_error=str(exc),
            broker_archive_last_error=str(exc),
        )


async def scan_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(scan_once)
        except Exception as exc:  # API remains available so the dashboard can show diagnostics.
            logger.exception("M2 scan cycle failed")
            update_state(connection="ERROR", last_error=str(exc))
            _latch_account_identity_mismatch(exc)
        await asyncio.sleep(settings.scan_interval_seconds)


async def basket_monitor_loop() -> None:
    """High-frequency DEMO basket monitor; it never opens trades."""
    monitor_interval = 0.20
    while True:
        cycle_started = asyncio.get_running_loop().time()
        try:
            engine = execution_engine
            if engine is not None and adapter is not None:
                candidates = snapshot().get("ranked", [])
                report = await asyncio.to_thread(engine.manage_positions, candidates)
                update_state(
                    basket_management=report,
                    basket_monitor_error=None,
                    basket_monitor_interval_ms=monitor_interval * 1000,
                    basket_monitor_duration_ms=round(
                        (asyncio.get_running_loop().time() - cycle_started) * 1000, 2
                    ),
                )
        except Exception as exc:
            logger.exception("Independent basket monitor cycle failed")
            update_state(basket_monitor_error=str(exc))
            _latch_account_identity_mismatch(exc)
        elapsed = asyncio.get_running_loop().time() - cycle_started
        await asyncio.sleep(max(0.0, monitor_interval - elapsed))


async def broker_archive_loop() -> None:
    """Backfill DEMO broker history, then poll a rolling window for late deals."""
    bootstrapped = False
    while True:
        try:
            current_adapter = adapter
            archive = broker_archive
            engine = execution_engine
            if current_adapter is not None and archive is not None and engine is not None:
                account = await asyncio.to_thread(current_adapter.account_snapshot)
                if account.get("trade_mode") != "DEMO":
                    raise RuntimeError("Broker deal archival stopped: account is not DEMO.")
                deals = await asyncio.to_thread(
                    current_adapter.deal_history, 365 if not bootstrapped else 7
                )
                captured = await asyncio.to_thread(archive.append, deals)
                archived_positions = await asyncio.to_thread(
                    reconcile_broker_deals, archive.read_deals()
                )
                bootstrapped = True
                update_state(
                    broker_archive_count=archive.archived_ticket_count,
                    version_trade_history_count=len(archived_positions),
                    broker_archive_last_sync=datetime.now(UTC).isoformat(),
                    broker_archive_last_error=None,
                )
                if captured:
                    logger.info("Archived %s new KVR broker deals", captured)
        except Exception as exc:
            # A failed sync invalidates the rolling-window assumption. The next
            # successful cycle must backfill the full recovery window again.
            bootstrapped = False
            logger.exception("Broker deal archive sync failed")
            update_state(broker_archive_last_error=str(exc))
            _latch_account_identity_mismatch(exc)
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global adapter, scanner, execution_engine, poll_task, manager_task, archive_task, broker_archive
    try:
        assert_read_only_demo(settings)
        adapter = MT5Adapter(terminal_path=settings.mt5_path or None)
        await asyncio.to_thread(adapter.connect)
        account = await asyncio.to_thread(adapter.account_snapshot)
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Connected account is not DEMO. M2 refuses to scan this account.")
        version_data_dir = Path("data") / settings.bot_version_id
        scanner = MarketScanner(
            adapter,
            bars=settings.m1_bars,
            max_spread_atr_fraction=settings.max_spread_atr_fraction,
            min_tick_age_seconds=settings.min_tick_age_seconds,
            ema_journal_path=str(version_data_dir / "ema_interactions.jsonl"),
            scenario_journal_path=str(version_data_dir / "scenario_hypotheses.jsonl"),
        )
        execution_engine = DemoExecutionEngine(
            adapter,
            risk_per_trade=settings.risk_per_trade,
            positions_per_setup=settings.positions_per_setup,
            max_total_open_risk=settings.max_total_open_risk,
            max_positions_per_asset=settings.max_positions_per_asset,
            max_spread_atr_fraction=settings.max_spread_atr_fraction,
            trailing_enabled=settings.trailing_enabled,
            trailing_activation_r=settings.trailing_activation_r,
            trailing_atr_multiple=settings.trailing_atr_multiple,
            basket_profit_target_usd=settings.basket_profit_target_usd,
            max_basket_loss_usd=settings.max_basket_loss_usd,
            magic=settings.magic_number,
            journal_path=str(version_data_dir / "execution_journal.jsonl"),
        )
        broker_archive = BrokerDealArchive(
            account_scoped_archive_path(execution_engine.journal_path, account),
            magic=execution_engine.magic,
        )
        initial_version_positions = reconcile_broker_deals(broker_archive.read_deals())
        update_state(
            bot_version_id=settings.bot_version_id,
            magic_number=execution_engine.magic,
            version_trade_history_count=len(initial_version_positions),
            broker_archive_count=broker_archive.archived_ticket_count,
        )
        # Always wait for an explicit dashboard START and lot-size selection.
        # EXECUTION_ARMED permits DEMO execution but never starts it automatically.
        execution_engine.selected_lot_size = None
        update_state(execution_active=False, selected_lot_size=None)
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
        manager_task = asyncio.create_task(basket_monitor_loop())
        archive_task = asyncio.create_task(broker_archive_loop())
    except Exception as exc:
        logger.exception("M2 startup connection failed")
        update_state(connection="ERROR", last_error=str(exc))
    try:
        yield
    finally:
        for task in (poll_task, manager_task, archive_task):
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        if adapter:
            await asyncio.to_thread(adapter.shutdown)


app = FastAPI(
    title="KVR RAPID FIRE M2 API",
    version="0.2.0",
    description=(
        "DEMO-only full Market Watch M1 entry scanner with M5 EMA confirmation and "
        "M15 observational context with optional "
        "risk-capped automatic execution."
    ),
    lifespan=lifespan,
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    active = bool(snapshot().get("execution_active"))
    if active:
        mode = "DEMO_AUTO"
    elif snapshot().get("connection") == "CONNECTED" and execution_engine is not None:
        mode = "DEMO_MANAGEMENT_ONLY"
    else:
        mode = "READ_ONLY"
    return {
        "ok": True,
        "service": "KVR RAPID FIRE M2",
        "execution_mode": mode,
        "trading_enabled": active,
    }


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    return snapshot()



@app.get("/api/universe/diagnostics")
async def broker_universe_diagnostics() -> dict[str, Any]:
    """Read-only DEMO audit of visible broker symbols and their classification."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(status_code=403, detail="Universe diagnostics require a DEMO account.")
    symbols = await asyncio.to_thread(adapter.market_watch_symbols)
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for symbol in symbols:
        try:
            info = await asyncio.to_thread(adapter.symbol_info, symbol)
            asset_class = classify_tradable_symbol(symbol, info)
            if info is None:
                errors.append({"symbol": symbol, "error": "Broker returned no symbol metadata."})
                continue
            rows.append({
                "symbol": symbol,
                "asset_class": asset_class,
                "approved": asset_class is not None,
                "allowed_directions": (
                    [direction for direction in ("BUY", "SELL")
                     if direction_permitted(asset_class, direction)]
                    if asset_class is not None else []
                ),
                "name": info.get("name"),
                "path": info.get("path"),
                "description": info.get("description"),
                "trade_mode": info.get("trade_mode"),
                "trade_allowed": info.get("trade_allowed"),
                "volume_min": info.get("volume_min"),
                "volume_max": info.get("volume_max"),
                "volume_step": info.get("volume_step"),
                "contract_size": info.get("contract_size"),
                "digits": info.get("digits"),
                "tick_size": info.get("tick_size"),
                "tick_value": info.get("tick_value"),
            })
        except Exception as exc:
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {exc}"})
    order = {"GOLD": 0, "FOREX_MAJOR": 1, "BOOM_INDEX": 2, "CRASH_INDEX": 3, "DERIV_SYNTHETIC": 4}
    rows.sort(key=lambda item: (
        order.get(str(item.get("asset_class")), 99), str(item["symbol"])
    ))
    return {
        "account_mode": "DEMO",
        "server": account.get("server"),
        "currency": account.get("currency"),
        "generated_at": datetime.now(UTC).isoformat(),
        "visible_symbol_count": len(symbols),
        "approved_count": sum(bool(item["approved"]) for item in rows),
        "rejected_count": sum(not bool(item["approved"]) for item in rows),
        "symbols": rows,
        "errors": errors,
        "execution_mode": "READ_ONLY",
    }


@app.get("/api/positions")
async def get_broker_positions() -> dict[str, Any]:
    """Return a fresh broker-side position snapshot; does not modify positions."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO connection is not ready.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(status_code=403, detail="Position snapshots require a DEMO account.")
    positions = await asyncio.to_thread(adapter.positions)
    return {
        "account_mode": "DEMO", "server": account.get("server"),
        "currency": account.get("currency"), "balance": account.get("balance"),
        "equity": account.get("equity"), "positions_count": len(positions),
        "positions": positions, "generated_at": datetime.now(UTC).isoformat(),
    }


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


@app.post("/api/control/start")
def start_execution(payload: dict[str, Any]) -> dict[str, Any]:
    if snapshot()["connection"] != "CONNECTED" or execution_engine is None:
        raise HTTPException(status_code=503, detail="DEMO engine is not connected.")
    if not settings.trading_enabled or not settings.execution_armed:
        raise HTTPException(
            status_code=409,
            detail=(
                "Execution is not armed. Set TRADING_ENABLED=true and "
                "EXECUTION_ARMED=true in the local DEMO .env, restart, "
                "and verify /api/safety first."
            ),
        )
    account = adapter.account_snapshot() if adapter else {}
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(status_code=403, detail="START is DEMO-only.")
    try:
        lot_size = float(payload.get("lot_size", 0))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="A valid lot_size is required.") from exc
    if not (lot_size > 0 and lot_size < float("inf")):
        raise HTTPException(
            status_code=422,
            detail="Lot size must be a finite value greater than zero.",
        )
    execution_engine.selected_lot_size = lot_size
    update_state(execution_active=True, selected_lot_size=lot_size)
    execution_engine._journal("CONTROL_START", mode="DEMO", selected_lot_size=lot_size)
    return {
        "ok": True,
        "execution_active": True,
        "selected_lot_size": lot_size,
        "message": (
            f"DEMO entries enabled at {lot_size:g} lots per position, "
            "subject to broker and risk checks."
        ),
    }


@app.post("/api/control/stop")
def stop_execution() -> dict[str, Any]:
    update_state(execution_active=False)
    if execution_engine is not None:
        execution_engine._journal("CONTROL_STOP", mode="DEMO_MANAGEMENT_ONLY")
    return {
        "ok": True,
        "execution_active": False,
        "message": (
            "New entries paused; basket harvesting and configured protective "
            "management remain active."
        ),
    }


@app.post("/api/control/close")
async def close_kvr_positions() -> dict[str, Any]:
    if snapshot()["connection"] != "CONNECTED" or adapter is None or execution_engine is None:
        raise HTTPException(status_code=503, detail="DEMO engine is not connected.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(status_code=403, detail="CLOSE is DEMO-only.")
    update_state(execution_active=False)
    try:
        candidates = snapshot().get("ranked", [])
        result = await asyncio.to_thread(execution_engine.close_all_owned, candidates)
        return {"ok": True, "execution_active": False, "close": result}
    except Exception as exc:
        update_state(last_error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/journal/reconciled.csv")
async def download_reconciled_trade_journal(
    days: int = Query(default=365, ge=1, le=3650),
) -> StreamingResponse:
    """Export KVR DEMO broker deals reconciled by position identifier."""
    current = snapshot()
    if current["connection"] != "CONNECTED" or adapter is None or execution_engine is None:
        raise HTTPException(status_code=503, detail="MT5 DEMO execution engine is not connected.")
    account = await asyncio.to_thread(adapter.account_snapshot)
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(status_code=403, detail="Broker journal export is DEMO-only.")
    try:
        deals = await asyncio.to_thread(adapter.deal_history, days)
        kvr_deals = [
            deal for deal in deals
            if int(deal.get("magic") or 0) == execution_engine.magic
        ]
        positions = reconcile_broker_deals(kvr_deals)
    except Exception as exc:
        logger.exception("Reconciled broker journal export failed")
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    output = io.StringIO()
    writer = csv.writer(output)
    columns = [
        "position_id", "symbol", "direction", "status", "entry_time", "close_time",
        "entry_volume", "closed_volume", "open_volume", "average_entry_price",
        "average_exit_price", "deal_count", "deal_tickets", "realized_profit",
        "commission", "swap", "fee", "realized_net_pnl", "requires_review",
    ]
    writer.writerow(columns)
    for position in positions:
        writer.writerow([
            position.get(column) if column != "deal_tickets"
            else json.dumps(position.get(column, []))
            for column in columns
        ])
    output.seek(0)
    filename = (
        "KVR_RAPID_FIRE_reconciled_positions_"
        f"{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}.csv"
    )
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/journal/archive.csv")
def download_archived_broker_journal() -> StreamingResponse:
    """Export the durable local archive of broker-confirmed KVR DEMO deals."""
    if broker_archive is None:
        raise HTTPException(status_code=503, detail="Broker deal archive is not initialized.")
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=[
        "ticket", "order", "position_id", "time", "time_msc", "symbol",
        "type_name", "entry_name", "volume", "price", "profit", "commission",
        "swap", "fee", "magic", "comment",
    ])
    writer.writeheader()
    for deal in broker_archive.read_deals():
        writer.writerow({key: deal.get(key) for key in writer.fieldnames})
    output.seek(0)
    filename = f"KVR_RAPID_FIRE_broker_archive_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _archived_campaign_positions() -> list[dict[str, Any]]:
    if broker_archive is None:
        raise HTTPException(status_code=503, detail="Broker deal archive is not initialized.")
    deals = broker_archive.read_deals()
    positions = reconcile_broker_deals(deals)
    events: list[dict[str, Any]] = []
    if execution_engine is not None and execution_engine.journal_path.exists():
        try:
            with execution_engine.journal_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict):
                        events.append(event)
        except OSError as exc:
            logger.warning("Could not read execution journal for campaign linking: %s", exc)
    return attach_campaign_metadata(positions, deals, events)


@app.get("/api/journal/campaigns.csv")
def download_campaign_reconciliation() -> StreamingResponse:
    """Export broker positions enriched with execution campaign context."""
    positions = _archived_campaign_positions()
    columns = [
        "position_id", "symbol", "direction", "status", "campaign_id",
        "campaign_link_status", "signal_context_status", "signal_bar_time",
        "campaign_order_count", "campaign_order_tickets", "requested_volume_total",
        "signal_reference_price", "signal_stop_loss", "signal_take_profit",
        "signal_trigger_price", "signal_atr", "signal_score", "signal_regime",
        "signal_spread", "signal_spread_atr_fraction",
        "entry_time", "close_time", "entry_volume", "closed_volume",
        "open_volume", "average_entry_price", "average_exit_price", "deal_count",
        "realized_profit", "commission", "swap", "fee", "realized_net_pnl",
        "requires_review",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for position in positions:
        row = dict(position)
        row["campaign_order_tickets"] = json.dumps(row.get("campaign_order_tickets", []))
        writer.writerow({key: row.get(key) for key in columns})
    output.seek(0)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"KVR_RAPID_FIRE_campaign_reconciliation_{timestamp}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/journal/ema-interactions.csv")
def download_ema_interaction_journal() -> StreamingResponse:
    """Export local quote-sampled EMA interaction/reaction telemetry."""
    scanner_instance = scanner
    if scanner_instance is None:
        raise HTTPException(status_code=503, detail="MT5 scanner is not initialized.")
    output = io.StringIO()
    columns = [
        "observed_at", "tick_time_msc", "m1_bar_time", "symbol", "ema", "event",
        "reaction_state", "reaction_phase", "reaction_direction", "origin_side",
        "touch_count", "confirmation_count", "price_mid", "ema_level",
        "distance", "distance_atr", "atr", "absorption_assessment", "source",
    ]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for record in scanner_instance.ema_journal.read_records():
        writer.writerow({key: record.get(key) for key in columns})
    output.seek(0)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"KVR_RAPID_FIRE_ema_interactions_{timestamp}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=" + filename},
    )



@app.post("/api/research/ema-reaction-outcomes")
def replay_ema_reaction_outcomes(
    round_trip_cost_bps: Annotated[dict[str, float], Body()],
) -> dict[str, Any]:
    """Replay confirmed EMA reactions against strictly future M1 bars on DEMO history."""
    current_adapter = adapter
    scanner_instance = scanner
    if current_adapter is None or scanner_instance is None:
        raise HTTPException(status_code=503, detail="DEMO MT5 scanner is not initialized.")
    account = current_adapter.account_snapshot()
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(
            status_code=403,
            detail="EMA reaction replay requires a verified DEMO account.",
        )
    snapshots = scanner_instance.scenario_journal.read_records()
    ema_journal = getattr(scanner_instance, "ema_journal", None)
    if ema_journal is not None:
        snapshots.extend(ema_journal.read_records())
    if not snapshots:
        result = evaluate_ema_reaction_outcomes([], {}, round_trip_cost_bps)
        result["history_errors"] = []
        result["account_mode"] = "DEMO"
        result["history_bars_requested_per_symbol"] = 100_000
        return result
    symbols = sorted({
        str(item.get("symbol")) for item in snapshots if item.get("symbol")
    })
    market_data: dict[str, list[dict[str, Any]]] = {}
    history_errors: list[dict[str, str]] = []
    for symbol in symbols:
        try:
            market_data[symbol] = current_adapter.m1_rates(symbol, 100_000)
        except Exception as exc:
            history_errors.append({
                "symbol": symbol,
                "error": f"{type(exc).__name__}: {exc}",
            })
    result = evaluate_ema_reaction_outcomes(
        snapshots, market_data, round_trip_cost_bps, horizons=(1, 2, 3, 5),
    )
    result["history_errors"] = history_errors
    result["account_mode"] = "DEMO"
    result["history_bars_requested_per_symbol"] = 100_000
    return result

@app.post("/api/research/scenario-outcomes")
def replay_scenario_outcomes(
    round_trip_cost_bps: Annotated[dict[str, float], Body()],
) -> dict[str, Any]:
    """Compare journaled scenarios with future closed M1 candles on DEMO history."""
    current_adapter = adapter
    scanner_instance = scanner
    if current_adapter is None or scanner_instance is None:
        raise HTTPException(status_code=503, detail="DEMO MT5 scanner is not initialized.")
    account = current_adapter.account_snapshot()
    if account.get("trade_mode") != "DEMO":
        raise HTTPException(
            status_code=403,
            detail="Scenario replay requires a verified DEMO account.",
        )
    snapshots = scanner_instance.scenario_journal.read_records()
    if not snapshots:
        result = evaluate_scenario_outcomes([], {}, round_trip_cost_bps)
        result["history_errors"] = []
        result["account_mode"] = "DEMO"
        result["history_bars_requested_per_symbol"] = 100_000
        return result
    symbols = sorted({
        str(item.get("symbol")) for item in snapshots if item.get("symbol")
    })
    market_data: dict[str, list[dict[str, Any]]] = {}
    history_errors: list[dict[str, str]] = []
    for symbol in symbols:
        try:
            market_data[symbol] = current_adapter.m1_rates(symbol, 100_000)
        except Exception as exc:
            history_errors.append({
                "symbol": symbol,
                "error": f"{type(exc).__name__}: {exc}",
            })
    result = evaluate_scenario_outcomes(
        snapshots, market_data, round_trip_cost_bps, horizons=(3, 5, 10),
    )
    result["history_errors"] = history_errors
    result["account_mode"] = "DEMO"
    result["history_bars_requested_per_symbol"] = 100_000
    return result

@app.get("/api/journal/scenarios.csv")
def download_scenario_hypothesis_journal() -> StreamingResponse:
    """Export deduplicated scenario snapshots, support/opposition evidence and invalidations."""
    scanner_instance = scanner
    if scanner_instance is None:
        raise HTTPException(status_code=503, detail="MT5 scanner is not initialized.")
    output = io.StringIO()
    columns = [
        "observed_at", "symbol", "m1_bar_time", "m5_bar_time", "m15_bar_time",
        "m1_close", "quote_mid", "mtf_alignment", "directional_bias", "m15_ema_bias",
        "m5_structure_bias", "m1_ema_bias", "m5_structure_event",
        "m5_liquidity_sweep", "favored_scenario", "calibration_status",
        "ranking_method", "scenario", "direction", "status", "support_points",
        "opposition_points", "net_evidence_points", "supporting_evidence",
        "opposing_evidence", "next_confirmation", "invalidation", "ema_interactions",
    ]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for record in scanner_instance.scenario_journal.read_records():
        context = record.get("multi_timeframe_context") or {}
        analysis = record.get("scenario_analysis") or {}
        interactions = record.get("ema_interactions") or []
        for scenario in analysis.get("scenarios", []):
            writer.writerow({
                "observed_at": record.get("observed_at"),
                "symbol": record.get("symbol"),
                "m1_bar_time": record.get("m1_bar_time"),
                "m5_bar_time": record.get("m5_bar_time"),
                "m15_bar_time": record.get("m15_bar_time"),
                "m1_close": record.get("m1_close"),
                "quote_mid": record.get("quote_mid"),
                "mtf_alignment": context.get("alignment"),
                "directional_bias": context.get("directional_bias"),
                "m15_ema_bias": context.get("m15_ema_bias"),
                "m5_structure_bias": context.get("m5_structure_bias"),
                "m1_ema_bias": context.get("m1_ema_bias"),
                "m5_structure_event": context.get("m5_structure_event"),
                "m5_liquidity_sweep": context.get("m5_liquidity_sweep"),
                "favored_scenario": analysis.get("favored_scenario"),
                "calibration_status": analysis.get("calibration_status"),
                "ranking_method": analysis.get("ranking_method"),
                "scenario": scenario.get("scenario"),
                "direction": scenario.get("direction"),
                "status": scenario.get("status"),
                "support_points": scenario.get("support_points"),
                "opposition_points": scenario.get("opposition_points"),
                "net_evidence_points": scenario.get("net_evidence_points"),
                "supporting_evidence": json.dumps(scenario.get("supporting_evidence", [])),
                "opposing_evidence": json.dumps(scenario.get("opposing_evidence", [])),
                "next_confirmation": scenario.get("next_confirmation"),
                "invalidation": scenario.get("invalidation"),
                "ema_interactions": json.dumps(interactions),
            })
    output.seek(0)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"KVR_RAPID_FIRE_scenario_hypotheses_{timestamp}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=" + filename},
    )

@app.get("/api/journal/progress")
def broker_journal_progress() -> dict[str, Any]:
    """Report broker-confirmed completed position count toward the 500-trade study."""
    archive = broker_archive
    if archive is None:
        raise HTTPException(status_code=503, detail="Broker deal archive is not initialized.")
    positions = _archived_campaign_positions()
    completed = [
        item for item in positions
        if item["status"] == "CLOSED" and not item["requires_review"]
    ]
    return {
        "source": "DURABLE_MT5_BROKER_DEAL_ARCHIVE",
        "bot_version_id": settings.bot_version_id,
        "magic_number": getattr(execution_engine, "magic", settings.magic_number),
        "account_mode_required": "DEMO",
        "archived_deal_count": archive.archived_ticket_count,
        "version_trade_history_count": len(positions),
        "position_count": len(positions),
        "completed_position_count": len(completed),
        "target_completed_positions": 500,
        "remaining_to_target": max(0, 500 - len(completed)),
        "campaign_linked_position_count": sum(
            item["campaign_link_status"] == "MATCHED" for item in positions
        ),
        "campaign_unmatched_position_count": sum(
            item["campaign_link_status"] == "UNMATCHED" for item in positions
        ),
        "campaign_partial_match_position_count": sum(
            item["campaign_link_status"] == "PARTIAL_MATCH" for item in positions
        ),
        "campaign_multiple_match_review_count": sum(
            item["campaign_link_status"] == "MULTIPLE_CAMPAIGNS_REVIEW"
            for item in positions
        ),
        "signal_context_complete_count": sum(
            item["signal_context_status"] == "COMPLETE" for item in positions
        ),
        "signal_context_partial_count": sum(
            item["signal_context_status"] == "PARTIAL" for item in positions
        ),
        "signal_context_conflict_count": sum(
            item["signal_context_status"] == "CONFLICT" for item in positions
        ),
        "completed_campaign_linked_count": sum(
            item["status"] == "CLOSED"
            and not item["requires_review"]
            and item["campaign_link_status"] == "MATCHED"
            for item in positions
        ),
        "open_position_count": sum(item["status"] == "OPEN" for item in positions),
        "partially_closed_position_count": sum(
            item["status"] == "PARTIALLY_CLOSED" for item in positions
        ),
        "review_required_position_count": sum(
            item["requires_review"] for item in positions
        ),
        # Realized broker P/L includes booked exit P/L and costs on every
        # KVR position, including partial exits; floating P/L is never included.
        "realized_total_net_pnl": round(
            sum(item["realized_net_pnl"] for item in positions), 8
        ),
        "realized_closed_net_pnl": round(
            sum(
                item["realized_net_pnl"] for item in positions
                if item["status"] == "CLOSED"
            ),
            8,
        ),
        "realized_verified_net_pnl": round(
            sum(item["realized_net_pnl"] for item in completed), 8
        ),
        # Retain the legacy field for existing consumers.
        "realized_net_pnl": round(
            sum(item["realized_net_pnl"] for item in completed), 8
        ),
        "descriptive_performance": summarize_closed_positions(positions),
        "last_sync": snapshot().get("broker_archive_last_sync"),
        "last_sync_error": snapshot().get("broker_archive_last_error"),
    }


@app.get("/api/journal.csv")
async def download_execution_journal() -> StreamingResponse:
    if execution_engine is None:
        raise HTTPException(
            status_code=503,
            detail="Execution journal is unavailable until DEMO engine startup.",
        )
    path = execution_engine.journal_path
    if not path.exists() and (adapter is None or snapshot()["connection"] != "CONNECTED"):
        raise HTTPException(
            status_code=404,
            detail="No execution journal or connected broker history is available yet.",
        )
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["timestamp", "event", "symbol", "direction", "volume", "ticket",
                     "campaign_id", "signal_bar_time", "requested_volume",
                     "signal_reference_price", "fill_price", "signal_stop_loss",
                     "signal_take_profit", "reason", "floating_pnl", "target", "complete",
                     "remaining_tickets", "deal_type", "deal_entry", "profit", "commission",
                     "swap", "fee", "position_id", "comment", "details"])
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                writer.writerow([
                    item.get("timestamp"), item.get("event"), item.get("symbol"),
                    item.get("direction"), item.get("volume"), item.get("ticket"),
                    item.get("campaign_id"), item.get("signal_bar_time"),
                    item.get("requested_volume"), item.get("signal_reference_price"),
                    item.get("fill_price"), item.get("signal_stop_loss"),
                    item.get("signal_take_profit"), item.get("reason"),
                    item.get("floating_pnl"), item.get("target"), item.get("complete"),
                    json.dumps(item.get("remaining_tickets", [])),
                    "", "", "", "", "", "", "", "", json.dumps(item, default=str),
                ])
    if adapter is not None and snapshot()["connection"] == "CONNECTED":
        try:
            deals = await asyncio.to_thread(adapter.deal_history, 365)
            magic = execution_engine.magic
            for deal in deals:
                if int(deal.get("magic") or 0) != magic:
                    continue
                writer.writerow([
                    datetime.fromtimestamp(int(deal["time"]), UTC).isoformat(), "BROKER_DEAL",
                    deal.get("symbol"), "", deal.get("volume"), deal.get("ticket"),
                    "", "", "", "", "", "", "", "", "", "", "", "",
                    deal.get("type"), deal.get("entry"), deal.get("profit"),
                    deal.get("commission"), deal.get("swap"), deal.get("fee"),
                    deal.get("position_id"), deal.get("comment"),
                    json.dumps(deal, default=str),
                ])
        except Exception as exc:
            writer.writerow([
                datetime.now(UTC).isoformat(), "BROKER_HISTORY_ERROR",
                "", "", "", "", str(exc), "", "", "", "", "", "", "", "", "", "", "", "", "",
            ])
    output.seek(0)
    filename = f"KVR_RAPID_FIRE_execution_journal_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/safety")
def safety() -> dict[str, Any]:
    return {
        "account_mode_required": "DEMO",
        "execution_mode": (
            "DEMO_AUTO" if snapshot().get("execution_active") else "DEMO_MANAGEMENT_ONLY"
        ),
        "trading_enabled": bool(snapshot().get("execution_active")),
        "execution_armed": settings.execution_armed,
        "order_submission_available": (
            bool(snapshot().get("execution_active"))
            and settings.trading_enabled
            and settings.execution_armed
        ),
        "order_modification_available": (
            execution_engine is not None and execution_engine.trailing_enabled
        ),
        "position_closing_available": execution_engine is not None,
        "execution_active": bool(snapshot().get("execution_active")),
        "execution_configured": settings.trading_enabled and settings.execution_armed,
        "basket_harvest_enabled": (
            execution_engine.basket_harvest_enabled if execution_engine else False
        ),
        "basket_profit_target_usd": (
            execution_engine.basket_profit_target_usd
            if execution_engine
            else settings.basket_profit_target_usd
        ),
        "trailing_enabled": settings.trailing_enabled,
        "trailing_activation_r": settings.trailing_activation_r,
        "trailing_atr_multiple": settings.trailing_atr_multiple,
        "risk_per_trade": settings.risk_per_trade,
        "max_total_open_risk": settings.max_total_open_risk,
        "max_positions_per_asset": settings.max_positions_per_asset,
        "entry_timeframe": "M1",
        "virtual_capital_usd": settings.virtual_capital_usd,
    }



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
        visible_symbols = await asyncio.to_thread(adapter.market_watch_symbols)
        if symbol not in visible_symbols:
            raise HTTPException(
                status_code=404,
                detail="Symbol is not present in the visible Market Watch universe.",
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
