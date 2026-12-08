from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def summarize_basket_journal(
    journal_path: str | Path,
    *,
    research_sample_target: int = 500,
) -> dict[str, Any]:
    path = Path(journal_path)
    records = []
    if path.is_file():
        with path.open(encoding="utf-8") as journal:
            records = [json.loads(line) for line in journal if line.strip()]
    pnl = [float(row["realised_net_pnl"]) for row in records]
    wins = [value for value in pnl if value > 0]
    losses = [value for value in pnl if value < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    equity = peak = 0.0
    max_drawdown = 0.0
    for value in pnl:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)

    def average(field: str) -> float | None:
        values = [
            float(row[field])
            for row in records
            if row.get(field) is not None
        ]
        return round(sum(values) / len(values), 4) if values else None

    timestamps = [
        datetime.fromisoformat(str(row["completed_at"]))
        for row in records
        if row.get("completed_at")
    ]
    elapsed_hours = (
        max(1.0 / 60.0, (max(timestamps) - min(timestamps)).total_seconds() / 3600.0)
        if len(timestamps) > 1
        else None
    )
    count = len(records)
    return {
        "completed_baskets": count,
        "research_sample_target": research_sample_target,
        "remaining_to_target": max(0, research_sample_target - count),
        "research_status": (
            "READY_FOR_500_BASKET_ANALYSIS"
            if count >= research_sample_target
            else "COLLECTING_DEMO_BASKETS"
        ),
        "win_rate": round(len(wins) / count, 4) if count else None,
        "average_profit_usd": round(sum(wins) / len(wins), 4) if wins else None,
        "average_loss_usd": round(sum(losses) / len(losses), 4) if losses else None,
        "expectancy_usd": round(sum(pnl) / count, 4) if count else None,
        "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else None,
        "net_realised_pnl_usd": round(sum(pnl), 2),
        "max_drawdown_usd": round(max_drawdown, 2),
        "average_time_to_target_seconds": average("time_to_target_seconds"),
        "average_mfe_net_pnl_usd": average("mfe_net_pnl"),
        "average_mae_net_pnl_usd": average("mae_net_pnl"),
        "average_spread_cost_estimate_usd": average("spread_cost_estimate_usd"),
        "average_close_slippage_points": average("close_slippage_points"),
        "average_realised_minus_trigger_usd": average("realised_minus_trigger_pnl"),
        "baskets_per_hour": round(count / elapsed_hours, 4) if elapsed_hours else None,
    }


class PerSymbolBasketHarvester:
    """Independent net-P&L basket lifecycle; one symbol can never trigger another."""

    def __init__(
        self,
        target_usd: float = 2.0,
        journal_path: str | Path = "data/basket_harvest_journal.jsonl",
    ) -> None:
        if target_usd <= 0:
            raise ValueError("Basket target must be positive.")
        self.target_usd = float(target_usd)
        self.journal_path = Path(journal_path)
        self._harvesting: set[str] = set()
        self._realised_by_symbol: dict[str, float] = defaultdict(float)
        self._completed_by_symbol: dict[str, int] = defaultdict(int)
        self._last_realised_by_symbol: dict[str, float] = defaultdict(float)
        self._trigger_net_by_symbol: dict[str, float] = {}
        self._trigger_positions_by_symbol: dict[str, int] = {}
        self._pending_journal: dict[str, float] = {}
        self.status_callback: Callable[[dict[str, Any]], None] | None = None
        self._opened_at_by_symbol: dict[str, float] = {}
        self._triggered_at_by_symbol: dict[str, float] = {}
        self._mfe_net_by_symbol: dict[str, float] = defaultdict(float)
        self._mae_net_by_symbol: dict[str, float] = defaultdict(float)
        self._spread_points_by_symbol: dict[str, float] = {}
        self._spread_cost_by_symbol: dict[str, float] = {}
        self._slippage_points_by_symbol: dict[str, float] = defaultdict(float)
        self._entry_context_by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._load_journal()

    def record_entry_context(self, symbol: str, context: dict[str, Any]) -> None:
        self._entry_context_by_symbol[symbol].append(dict(context))

    def _load_journal(self) -> None:
        if not self.journal_path.exists():
            return
        with self.journal_path.open(encoding="utf-8") as journal:
            for line_number, line in enumerate(journal, start=1):
                try:
                    record = json.loads(line)
                    symbol = str(record["symbol"])
                    realised = float(record["realised_net_pnl"])
                except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                    raise RuntimeError(
                        f"Basket journal is invalid at line {line_number}: {exc}"
                    ) from exc
                self._realised_by_symbol[symbol] += realised
                self._completed_by_symbol[symbol] += 1
                self._last_realised_by_symbol[symbol] = realised

    def _persist_completion(
        self, symbol: str, realised: float, *, status_context: str
    ) -> None:
        record = {
            "completed_at": datetime.now(UTC).isoformat(),
            "symbol": symbol,
            "target_usd": self.target_usd,
            "floating_net_at_trigger": self._trigger_net_by_symbol.get(symbol, 0.0),
            "positions_at_trigger": self._trigger_positions_by_symbol.get(symbol, 0),
            "entry_contexts": self._entry_context_by_symbol.get(symbol, []),
            "time_to_target_seconds": round(
                max(
                    0.0,
                    self._triggered_at_by_symbol.get(symbol, 0.0)
                    - self._opened_at_by_symbol.get(symbol, 0.0),
                ),
                2,
            ),
            "mfe_net_pnl": round(self._mfe_net_by_symbol[symbol], 2),
            "mae_net_pnl": round(self._mae_net_by_symbol[symbol], 2),
            "spread_points_at_trigger": self._spread_points_by_symbol.get(symbol),
            "spread_cost_estimate_usd": self._spread_cost_by_symbol.get(symbol),
            "close_slippage_points": round(
                self._slippage_points_by_symbol[symbol], 2
            ),
            "realised_net_pnl": round(realised, 2),
            "realised_minus_trigger_pnl": round(
                realised - self._trigger_net_by_symbol.get(symbol, 0.0), 2
            ),
            "status_context": status_context,
        }
        self.journal_path.parent.mkdir(parents=True, exist_ok=True)
        with self.journal_path.open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(record, separators=(",", ":")) + "\n")
            journal.flush()
        self._last_realised_by_symbol[symbol] = realised
        self._realised_by_symbol[symbol] += realised
        self._completed_by_symbol[symbol] += 1
        self._pending_journal.pop(symbol, None)
        self._trigger_net_by_symbol.pop(symbol, None)
        self._trigger_positions_by_symbol.pop(symbol, None)
        self._opened_at_by_symbol.pop(symbol, None)
        self._triggered_at_by_symbol.pop(symbol, None)
        self._mfe_net_by_symbol.pop(symbol, None)
        self._mae_net_by_symbol.pop(symbol, None)
        self._spread_points_by_symbol.pop(symbol, None)
        self._spread_cost_by_symbol.pop(symbol, None)
        self._slippage_points_by_symbol.pop(symbol, None)
        self._entry_context_by_symbol.pop(symbol, None)
        self._harvesting.discard(symbol)

    def process(self, adapter: Any) -> dict[str, Any]:
        account = adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Basket harvesting blocked: account is not DEMO.")
        if account.get("currency") != "USD":
            raise RuntimeError("Basket harvesting requires a USD-denominated DEMO account.")

        positions = adapter.positions()
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for position in positions:
            grouped[str(position["symbol"])].append(position)
        market_watch = getattr(adapter, "market_watch_symbols", None)
        if callable(market_watch):
            for symbol in market_watch():
                grouped.setdefault(str(symbol), [])

        # Continue closing symbols already in HARVESTING even if partial closure
        # reduced their remaining floating P&L below the target.
        for symbol in list(self._harvesting):
            grouped.setdefault(symbol, [])

        baskets: list[dict[str, Any]] = []
        for symbol in sorted(grouped):
            rows = grouped[symbol]
            net = sum(
                float(row.get("profit", 0.0))
                + float(row.get("swap", 0.0))
                + float(row.get("commission", 0.0))
                for row in rows
            )
            status = "IDLE" if not rows else "ACTIVE"
            if rows:
                opened_at = min(
                    (float(row.get("time_open") or 0.0) for row in rows),
                    default=0.0,
                )
                if symbol not in self._opened_at_by_symbol:
                    self._opened_at_by_symbol[symbol] = (
                        opened_at if opened_at > 0 else datetime.now(UTC).timestamp()
                    )
                self._mfe_net_by_symbol[symbol] = max(
                    self._mfe_net_by_symbol[symbol], net
                )
                self._mae_net_by_symbol[symbol] = min(
                    self._mae_net_by_symbol[symbol], net
                )
            close_errors: list[str] = []
            if symbol in self._harvesting or (rows and net >= self.target_usd):
                if symbol not in self._harvesting:
                    self._trigger_net_by_symbol[symbol] = net
                    self._trigger_positions_by_symbol[symbol] = len(rows)
                    self._triggered_at_by_symbol[symbol] = datetime.now(UTC).timestamp()
                    try:
                        tick = adapter.tick(symbol)
                        info = adapter.symbol_info(symbol)
                        if tick and info and float(info.get("point") or 0.0) > 0:
                            point = float(info["point"])
                            bid, ask = float(tick["bid"]), float(tick["ask"])
                            self._spread_points_by_symbol[symbol] = (
                                ask - bid
                            ) / point
                            midpoint = (ask + bid) / 2.0
                            spread_cost = 0.0
                            for position in rows:
                                direction = str(position["type"])
                                liquidation = bid if direction == "BUY" else ask
                                estimate = adapter.calculate_profit(
                                    direction,
                                    symbol,
                                    float(position["volume"]),
                                    midpoint,
                                    liquidation,
                                )
                                if estimate is not None:
                                    spread_cost += max(0.0, -float(estimate))
                            self._spread_cost_by_symbol[symbol] = spread_cost
                    except Exception:
                        pass
                self._harvesting.add(symbol)
                status = "HARVESTING"
                if self.status_callback is not None:
                    try:
                        self.status_callback({
                            "target_usd": self.target_usd,
                            "baskets": [{
                                "symbol": symbol,
                                "direction": (
                                    rows[0].get("type")
                                    if rows and len({p.get("type") for p in rows}) == 1
                                    else "MIXED"
                                ),
                                "open_positions": len(rows),
                                "floating_net_pnl": round(net, 2),
                                "target_usd": self.target_usd,
                                "harvest_status": "HARVESTING",
                                "realised_pnl": round(self._realised_by_symbol[symbol], 2),
                                "last_basket_realised_pnl": round(
                                    self._last_realised_by_symbol[symbol], 2
                                ),
                                "completed_baskets": self._completed_by_symbol[symbol],
                                "harvest_errors": [],
                            }],
                            "harvesting_symbols": sorted(self._harvesting),
                        })
                    except Exception:
                        pass
                for row in rows:
                    try:
                        result = adapter.close_position(row)
                        if result.get("success"):
                            self._slippage_points_by_symbol[symbol] += float(
                                result.get("slippage_points", 0.0)
                            )
                        else:
                            close_errors.append(
                                f"ticket {row.get('ticket')}: {result.get('error', 'CLOSE_FAILED')}"
                            )
                    except Exception as exc:
                        close_errors.append(f"ticket {row.get('ticket')}: {exc}")

                # Re-read broker state; a success response alone is not proof
                # that every ticket was fully closed.
                remaining = [
                    p for p in adapter.positions() if str(p["symbol"]) == symbol
                ]
                if remaining:
                    status = "CLOSE_PARTIAL_FAILURE" if close_errors else "CLOSING"
                    rows = remaining
                    net = sum(
                        float(row.get("profit", 0.0))
                        + float(row.get("swap", 0.0))
                        + float(row.get("commission", 0.0))
                        for row in rows
                    )
                else:
                    rows = []
                    net = 0.0
                    realised: float | None = None
                    try:
                        realised = self._pending_journal.get(symbol)
                        if realised is None:
                            realised = float(adapter.realised_net_for_symbol(symbol))
                        self._persist_completion(
                            symbol, realised, status_context="BROKER_CLOSED"
                        )
                    except Exception as exc:
                        if realised is not None:
                            self._pending_journal[symbol] = float(realised)
                        close_errors.append(f"realised/journal reconciliation: {exc}")
                        status = (
                            "JOURNAL_WRITE_FAILED"
                            if symbol in self._pending_journal
                            else "RECONCILIATION_FAILED"
                        )
                    else:
                        rows = []
                        net = 0.0
                        status = (
                            "HARVESTED"
                            if realised >= self.target_usd
                            else "HARVESTED_BELOW_TARGET"
                        )
            baskets.append({
                "symbol": symbol,
                "direction": (
                    rows[0].get("type")
                    if rows and len({p.get("type") for p in rows}) == 1
                    else "MIXED" if rows else "FLAT"
                ),
                "open_positions": len(rows),
                "floating_net_pnl": round(net, 2),
                "target_usd": self.target_usd,
                "harvest_status": status,
                "realised_pnl": round(self._realised_by_symbol[symbol], 2),
                "last_basket_realised_pnl": round(self._last_realised_by_symbol[symbol], 2),
                "completed_baskets": self._completed_by_symbol[symbol],
                "harvest_errors": close_errors,
            })
        return {
            "target_usd": self.target_usd,
            "baskets": baskets,
            "harvesting_symbols": sorted(self._harvesting),
            "research": summarize_basket_journal(self.journal_path),
        }
