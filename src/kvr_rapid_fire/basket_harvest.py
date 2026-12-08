from __future__ import annotations

from collections import defaultdict
from typing import Any


class PerSymbolBasketHarvester:
    """Independent net-P&L basket lifecycle; one symbol can never trigger another."""

    def __init__(self, target_usd: float = 2.0) -> None:
        if target_usd <= 0:
            raise ValueError("Basket target must be positive.")
        self.target_usd = float(target_usd)
        self._harvesting: set[str] = set()
        self._realised_by_symbol: dict[str, float] = defaultdict(float)
        self._completed_by_symbol: dict[str, int] = defaultdict(int)
        self._last_realised_by_symbol: dict[str, float] = defaultdict(float)

    def process(self, adapter: Any) -> dict[str, Any]:
        account = adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Basket harvesting blocked: account is not DEMO.")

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
            close_errors: list[str] = []
            if symbol in self._harvesting or (rows and net >= self.target_usd):
                self._harvesting.add(symbol)
                status = "HARVESTING"
                for row in rows:
                    try:
                        result = adapter.close_position(row)
                        if not result.get("success"):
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
                    try:
                        realised = float(adapter.realised_net_for_symbol(symbol))
                    except Exception as exc:
                        close_errors.append(f"realised P&L reconciliation: {exc}")
                        status = "RECONCILIATION_FAILED"
                    else:
                        self._last_realised_by_symbol[symbol] = realised
                        self._realised_by_symbol[symbol] += realised
                        self._completed_by_symbol[symbol] += 1
                        self._harvesting.discard(symbol)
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
        }
