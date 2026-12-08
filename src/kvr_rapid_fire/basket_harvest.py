from __future__ import annotations

from collections import defaultdict
from typing import Any


class IndependentBasketHarvester:
    """Close and account for each symbol's DEMO basket independently."""

    def __init__(self, adapter: Any, *, target_usd: float = 2.0) -> None:
        if target_usd <= 0:
            raise ValueError("Basket target must be positive.")
        self.adapter = adapter
        self.target_usd = float(target_usd)
        self._baskets: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _net(position: dict[str, Any]) -> float:
        return (
            float(position.get("profit") or 0.0)
            + float(position.get("swap") or 0.0)
            + float(position.get("commission") or 0.0)
        )

    def _state(self, symbol: str) -> dict[str, Any]:
        return self._baskets.setdefault(
            symbol,
            {
                "symbol": symbol, "direction": "FLAT", "open_positions": 0,
                "floating_net_pnl": 0.0, "target_usd": self.target_usd,
                "harvest_status": "IDLE", "realised_pnl": 0.0,
                "completed_baskets": 0, "position_ids": [],
            },
        )

    def _reconcile(self, position_ids: list[int]) -> tuple[bool, float]:
        if not hasattr(self.adapter, "position_deals"):
            return False, 0.0
        total = 0.0
        for position_id in position_ids:
            deals = self.adapter.position_deals(position_id)
            if not deals:
                return False, 0.0
            total += sum(
                float(deal.get("profit") or 0.0)
                + float(deal.get("commission") or 0.0)
                + float(deal.get("swap") or 0.0)
                for deal in deals
            )
        return True, round(total, 2)

    def manage(self, symbols: list[str] | None = None, on_status: Any = None) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Basket harvesting blocked: account is not DEMO.")

        for symbol in symbols or []:
            self._state(str(symbol))

        positions = self.adapter.positions()
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for position in positions:
            grouped[str(position["symbol"])].append(position)

        for symbol, state in self._baskets.items():
            if symbol not in grouped and state["harvest_status"] in {
                "HARVESTING", "CLOSE_PARTIAL_FAILURE", "CLOSED_PENDING_RECONCILIATION"
            }:
                reconciled, realised = self._reconcile(state["position_ids"])
                if reconciled:
                    state["realised_pnl"] += realised
                    state["completed_baskets"] += 1
                    state["harvest_status"] = "HARVESTED"
                    state["floating_net_pnl"] = 0.0
                    state["open_positions"] = 0
                else:
                    state["harvest_status"] = "CLOSED_PENDING_RECONCILIATION"

        for symbol, basket_positions in grouped.items():
            state = self._state(symbol)
            if state["harvest_status"] == "HARVESTED":
                state["harvest_status"] = "ACTIVE"
                state["position_ids"] = []
            directions = {str(item.get("type", "UNKNOWN")) for item in basket_positions}
            state["direction"] = next(iter(directions)) if len(directions) == 1 else "MIXED"
            state["open_positions"] = len(basket_positions)
            state["floating_net_pnl"] = round(sum(self._net(p) for p in basket_positions), 2)
            current_ids = [
                int(p.get("identifier") or p.get("ticket") or 0)
                for p in basket_positions
            ]
            state["position_ids"] = sorted(set(state["position_ids"]) | set(current_ids))

            if state["harvest_status"] == "CLOSED_PENDING_RECONCILIATION":
                continue
            if (
                state["harvest_status"] not in {"HARVESTING", "CLOSE_PARTIAL_FAILURE"}
                and state["floating_net_pnl"] < self.target_usd
            ):
                state["harvest_status"] = "ACTIVE"
                continue

            state["harvest_status"] = "HARVESTING"
            if on_status is not None:
                on_status(self._report())
            close_errors: list[dict[str, Any]] = []
            for position in basket_positions:
                try:
                    result = self.adapter.close_position(int(position["ticket"]))
                    if not result or not result.get("success"):
                        close_errors.append({
                            "ticket": int(position["ticket"]),
                            "error": (result or {}).get("error", "CLOSE_FAILED"),
                        })
                except Exception as exc:
                    close_errors.append({
                        "ticket": int(position["ticket"]),
                        "error": str(exc),
                    })

            try:
                remaining = [
                    p for p in self.adapter.positions() if str(p["symbol"]) == symbol
                ]
            except Exception as exc:
                state["harvest_status"] = "CLOSE_PARTIAL_FAILURE"
                close_errors.append({"ticket": 0, "error": f"POSITION_VERIFY_FAILED: {exc}"})
                state["close_errors"] = close_errors
                continue
            state["open_positions"] = len(remaining)
            if remaining:
                state["harvest_status"] = "CLOSE_PARTIAL_FAILURE"
                state["close_errors"] = close_errors
                continue

            reconciled, realised = self._reconcile(state["position_ids"])
            if reconciled:
                state["realised_pnl"] += realised
                state["completed_baskets"] += 1
                state["harvest_status"] = "HARVESTED"
                state["floating_net_pnl"] = 0.0
                state["close_errors"] = []
            else:
                state["harvest_status"] = "CLOSED_PENDING_RECONCILIATION"
                state["close_errors"] = close_errors

        return self._report()

    def _report(self) -> dict[str, Any]:
        return {
            "target_usd": self.target_usd,
            "symbols": [dict(value) for value in sorted(
                self._baskets.values(), key=lambda item: item["symbol"]
            )],
        }
