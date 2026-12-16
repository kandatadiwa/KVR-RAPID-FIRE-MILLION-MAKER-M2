from __future__ import annotations

import csv
import json
import threading
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any


class ExecutionJournal:
    """Append-only local execution journal with realised basket research metrics."""

    def __init__(self, path: str = "data/execution_journal.jsonl") -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def record(self, event: str, **fields: Any) -> None:
        row = {
            "event": event,
            "recorded_at": datetime.now(UTC).isoformat(),
            **fields,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, separators=(",", ":"), default=str) + "\n")

    def rows(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        result: list[dict[str, Any]] = []
        with self._lock, self.path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    result.append(value)
        return result

    def export_csv(self) -> str:
        rows = self.rows()
        columns = sorted({key for row in rows for key in row})
        if not columns:
            columns = ["event", "recorded_at"]
        output = StringIO()
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, separators=(",", ":"))
                if isinstance(value, (dict, list)) else value
                for key, value in row.items()
            })
        return output.getvalue()

    def summary(self, *, completion_target: int = 500) -> dict[str, Any]:
        rows = self.rows()
        entries = [row for row in rows if row.get("event") == "ENTRY"]
        accepted_orders = [row for row in rows if row.get("event") == "ORDER_ACCEPTED"]
        baskets = [row for row in rows if row.get("event") == "BASKET_HARVEST"]
        signals = [row for row in rows if row.get("event") == "SIGNAL"]
        blocked_entries = [row for row in rows if row.get("event") == "ENTRY_BLOCKED"]
        close_events = [
            row for row in rows
            if row.get("event") in {
                "POSITION_CLOSE_ACCEPTED", "MANUAL_CLOSE", "ROLLBACK_CLOSE_ACCEPTED"
            }
        ]
        scan_errors = [row for row in rows if row.get("event") == "SCAN_ERROR"]
        # Prefer unique broker-reconciled position exits. Basket aggregates
        # are only a legacy fallback when the journal has no position exits.
        reconciled_by_position: dict[int, dict[str, Any]] = {}
        for row in rows:
            if row.get("event") != "POSITION_EXIT_RECONCILED":
                continue
            try:
                position_id = int(row["position_id"])
                if row.get("realised_pnl") is not None:
                    reconciled_by_position[position_id] = row
            except (KeyError, TypeError, ValueError):
                continue
        if reconciled_by_position:
            position_profit_rows = list(reconciled_by_position.values())
            completed_positions = len(reconciled_by_position)
            profits = [float(row.get("realised_pnl") or 0.0) for row in position_profit_rows]
        else:
            # Pre-position-journal files only recorded aggregate basket totals.
            completed_positions = sum(int(row.get("position_count") or 0) for row in baskets)
            profits = [float(row.get("realised_pnl") or 0.0) for row in baskets]
        wins = [value for value in profits if value > 0]
        losses = [value for value in profits if value < 0]
        equity = 0.0
        peak = 0.0
        max_drawdown = 0.0
        for value in profits:
            equity += value
            peak = max(peak, equity)
            max_drawdown = max(max_drawdown, peak - equity)
        spread_values = [
            float(row["spread_cost_usd"]) for row in entries
            if row.get("spread_cost_usd") is not None
        ]
        slippage_values = [
            float(row["slippage_cost_usd"]) for row in entries
            if row.get("slippage_cost_usd") is not None
        ]
        time_values = [
            float(row["time_to_target_seconds"]) for row in baskets
            if row.get("time_to_target_seconds") is not None
        ]
        gross_wins = sum(wins)
        gross_losses = abs(sum(losses))
        count = len(profits)
        basket_count = len(baskets)
        basket_times: list[datetime] = []
        for row in baskets:
            try:
                basket_times.append(datetime.fromisoformat(str(row["recorded_at"])))
            except (KeyError, TypeError, ValueError):
                continue
        harvest_frequency = None
        if len(basket_times) >= 2:
            elapsed_hours = (
                max(basket_times) - min(basket_times)
            ).total_seconds() / 3600.0
            if elapsed_hours > 0:
                harvest_frequency = basket_count / elapsed_hours
        # Position exits are the sole source of engine trade statistics.
        # Basket harvests are aggregate lifecycle events and must never be
        # added to position exits as a second copy of the same realised P&L.
        engine_exit_rows = [
            row for row in rows
            if row.get("event") == "POSITION_EXIT_RECONCILED"
            and row.get("engine") in {"A", "B", "C"}
            and row.get("realised_pnl") is not None
        ]
        engine_results: dict[str, dict[str, Any]] = {}
        for engine in ("A", "B", "C"):
            engine_trades = [
                float(row.get("realised_pnl") or 0.0)
                for row in engine_exit_rows if row.get("engine") == engine
            ]
            engine_wins = [value for value in engine_trades if value > 0]
            engine_losses = [value for value in engine_trades if value < 0]
            engine_equity = 0.0
            engine_peak = 0.0
            engine_max_drawdown = 0.0
            for value in engine_trades:
                engine_equity += value
                engine_peak = max(engine_peak, engine_equity)
                engine_max_drawdown = max(engine_max_drawdown, engine_peak - engine_equity)
            engine_baskets = [
                row for row in baskets
                if engine in (row.get("engine_realised_pnl") or {})
            ]
            engine_results[engine] = {
                "completed_trades": len(engine_trades),
                "completed_baskets": len(engine_baskets),
                "wins": len(engine_wins),
                "losses": len(engine_losses),
                "win_rate": len(engine_wins) / len(engine_trades) if engine_trades else None,
                "realised_net_pnl": round(sum(engine_trades), 2),
                "profit_factor": (
                    sum(engine_wins) / abs(sum(engine_losses))
                    if engine_losses else None
                ),
                "expectancy_per_trade": (
                    sum(engine_trades) / len(engine_trades) if engine_trades else None
                ),
                "max_realised_drawdown": round(engine_max_drawdown, 2),
                "minimum_ranking_sample": 30,
                "sample_status": (
                    "PROVISIONAL" if len(engine_trades) >= 30 else "INSUFFICIENT_SAMPLE"
                ),
            }
        return {
            "engine_performance": engine_results,
            "signal_count": len(signals),
            "entry_blocked_count": len(blocked_entries),
            "entry_count": len(entries),
            "order_accepted_count": len(accepted_orders),
            "confirmed_fill_count": sum(
                1 for row in accepted_orders if row.get("fill_confirmed") is True
            ),
            "position_close_event_count": len(close_events),
            "scan_error_count": len(scan_errors),
            "completed_baskets": basket_count,
            "completed_positions": completed_positions,
            "completion_target": completion_target,
            "remaining_to_target": max(0, completion_target - completed_positions),
            "win_rate": len(wins) / count if count else None,
            "average_profit": sum(wins) / len(wins) if wins else None,
            "average_loss": sum(losses) / len(losses) if losses else None,
            "expectancy": sum(profits) / count if count else None,
            "profit_factor": gross_wins / gross_losses if gross_losses else None,
            "realised_net_pnl": round(sum(profits), 2),
            "max_realised_drawdown": round(max_drawdown, 2),
            "average_spread_cost_usd": (
                sum(spread_values) / len(spread_values) if spread_values else None
            ),
            "average_slippage_cost_usd": (
                sum(slippage_values) / len(slippage_values) if slippage_values else None
            ),
            "average_time_to_target_seconds": (
                sum(time_values) / len(time_values) if time_values else None
            ),
            "harvest_frequency_per_hour": harvest_frequency,
        }
