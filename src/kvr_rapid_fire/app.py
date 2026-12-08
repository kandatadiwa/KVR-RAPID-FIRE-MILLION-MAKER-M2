from __future__ import annotations

import logging

from rich.console import Console
from rich.table import Table

from kvr_rapid_fire.config import get_settings
from kvr_rapid_fire.execution import DemoExecutionEngine
from kvr_rapid_fire.logging_config import configure_logging
from kvr_rapid_fire.mt5.adapter import MT5Adapter
from kvr_rapid_fire.safety import assert_read_only_demo
from kvr_rapid_fire.scanner import MarketScanner

console = Console()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger = logging.getLogger("kvr")
    try:
        assert_read_only_demo(settings)
    except RuntimeError as exc:
        console.print(f"[bold red]SAFETY BLOCK:[/bold red] {exc}")
        raise SystemExit(2) from exc

    adapter = MT5Adapter(terminal_path=settings.mt5_path or None)
    try:
        adapter.connect()
        report = MarketScanner(
            adapter,
            bars=settings.m1_bars,
            max_spread_atr_fraction=settings.max_spread_atr_fraction,
            min_tick_age_seconds=settings.min_tick_age_seconds,
        ).scan()
        if settings.trading_enabled:
            execution = DemoExecutionEngine(
                adapter,
                risk_per_trade=settings.risk_per_trade,
                positions_per_setup=settings.positions_per_setup,
                max_total_open_risk=settings.max_total_open_risk,
                max_positions_per_asset=settings.max_positions_per_asset,
                max_spread_atr_fraction=settings.max_spread_atr_fraction,
                basket_profit_target_usd=settings.basket_profit_target_usd,
            ).process(report["ranked"])
            console.print(
                f"[bold green]DEMO AUTO:[/bold green] {execution['submitted']} order(s) submitted"
            )
            console.print(execution)
        table = Table(title="KVR RAPID FIRE — M2 Full Market Watch M1 Scanner")
        columns = (
            "Rank", "Symbol", "Eligible", "Direction",
            "Regime", "Score", "Spread/ATR", "Reason",
        )
        for column in columns:
            table.add_column(column)
        for rank, item in enumerate(report["ranked"], 1):
            table.add_row(
                str(rank),
                item["symbol"],
                "YES" if item["eligible"] else "NO",
                item["direction"],
                item["regime"],
                f"{item['score']:.1f}",
                f"{item['spread_atr_fraction']:.3f}",
                item["reason"],
            )
        console.print(table)
        console.print(
            f"DEMO verified | discovered={report['universe_count']} "
            f"| assessed={report['assessed_count']} | eligible={report['eligible_count']} "
            f"| virtual allocation=${settings.virtual_capital_usd:.2f}"
        )
        if not settings.trading_enabled:
            console.print(
                "[yellow]READ-ONLY: set TRADING_ENABLED=true and EXECUTION_ARMED=true "
                "to enable guarded DEMO orders.[/yellow]"
            )
        else:
            console.print(
                "[yellow]DEMO execution only. Automated position modification/closing "
                "is not implemented.[/yellow]"
            )
        if report["errors"]:
            logger.warning("Symbol scan errors", extra={"errors": report["errors"]})
        logger.info("M2 scan complete", extra={"report": report})
    except Exception:
        logger.exception("M2 scan failed")
        console.print("[bold red]M2 failed. See logs for diagnostics.[/bold red]")
        raise SystemExit(1) from None
    finally:
        adapter.shutdown()
