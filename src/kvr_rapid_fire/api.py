from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI, HTTPException

from kvr_rapid_fire.config import get_settings
from kvr_rapid_fire.logging_config import configure_logging
from kvr_rapid_fire.mt5.adapter import MT5Adapter
from kvr_rapid_fire.safety import assert_read_only_demo
from kvr_rapid_fire.scanner import MarketScanner

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("kvr.api")

state: dict[str, Any] = {
    "service": "KVR RAPID FIRE M2",
    "connection": "STARTING",
    "account_mode": "DEMO REQUIRED",
    "execution_mode": "READ_ONLY",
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
}
state_lock = threading.RLock()
scan_lock = threading.Lock()
adapter: MT5Adapter | None = None
scanner: MarketScanner | None = None
poll_task: asyncio.Task[None] | None = None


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
        ranked=report["ranked"],
        errors=report["errors"],
        last_scan=report["generated_at"],
        last_error=None,
    )
    return report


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
    global adapter, scanner, poll_task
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
        if adapter:
            await asyncio.to_thread(adapter.shutdown)


app = FastAPI(
    title="KVR RAPID FIRE M2 API",
    version="0.2.0",
    description="DEMO-only, read-only M1 market intelligence service.",
    lifespan=lifespan,
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "service": "KVR RAPID FIRE M2",
        "execution_mode": "READ_ONLY",
        "trading_enabled": False,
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


@app.get("/api/safety")
def safety() -> dict[str, Any]:
    return {
        "account_mode_required": "DEMO",
        "execution_mode": "READ_ONLY",
        "trading_enabled": False,
        "order_submission_available": False,
        "order_modification_available": False,
        "position_closing_available": False,
        "entry_timeframe": "M1",
        "virtual_capital_usd": settings.virtual_capital_usd,
    }
