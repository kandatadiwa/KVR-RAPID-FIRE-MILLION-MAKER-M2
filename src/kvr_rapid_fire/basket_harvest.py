from __future__ import annotations

import time
from collections import defaultdict
from typing import Any


class IndependentBasketHarvester:
    """Close and account for each symbol's DEMO basket independently."""

    def __init__(
        self, adapter: Any, *, target_usd: float = 2.0, journal: Any = None
    ) -> None:
        if target_usd <= 0:
            raise ValueError("Basket target must be positive.")
        self.adapter = adapter
        self.target_usd = float(target_usd)
        self.journal = journal
        self._baskets: dict[str, dict[str, Any]] = {}
        if journal is not None:
            try:
                for row in journal.rows():
                    if row.get("event") != "BASKET_HARVEST" or not row.get("symbol"):
                        continue
                    state = self._state(str(row["symbol"]))
                    state["realised_pnl"] += float(row.get("realised_pnl") or 0.0)
                    state["completed_baskets"] += 1
                    state["harvest_status"] = "HARVESTED"
            except Exception:
                # Journal read failures must not disable DEMO safety controls or the API.
                pass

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
                "basket_started_at": None, "target_reached_at": None,
                "time_to_target_seconds": None, "max_favorable_excursion": 0.0,
                "max_adverse_excursion": 0.0, "max_spread_price": 0.0,
                "floating_net_at_trigger": None,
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

    def _complete(self, symbol: str, state: dict[str, Any], realised: float) -> None:
        state["realised_pnl"] += realised
        state["completed_baskets"] += 1
        state["harvest_status"] = "HARVESTED"
        if self.journal is not None:
            try:
                started = float(state.get("basket_started_at") or time.time())
                self.journal.record(
                    "BASKET_HARVEST",
                    symbol=symbol,
                    direction=state["direction"],
                    position_count=len(state["position_ids"]),
                    target_usd=self.target_usd,
                    floating_net_at_trigger=state.get("floating_net_at_trigger"),
                    realised_pnl=realised,
                    max_favorable_excursion=state["max_favorable_excursion"],
                    max_adverse_excursion=state["max_adverse_excursion"],
                    max_spread_price=state["max_spread_price"],
                    time_to_target_seconds=state.get("time_to_target_seconds"),
                    basket_hold_seconds=max(0.0, time.time() - started),
                    completed_baskets=state["completed_baskets"],
                )
            except Exception as exc:
                state["journal_error"] = str(exc)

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
                    self._complete(symbol, state, realised)
                    state["floating_net_pnl"] = 0.0
                    state["open_positions"] = 0
                else:
                    state["harvest_status"] = "CLOSED_PENDING_RECONCILIATION"

        for symbol, basket_positions in grouped.items():
            state = self._state(symbol)
            if state["harvest_status"] == "HARVESTED":
                state["harvest_status"] = "ACTIVE"
                state["position_ids"] = []
                state["basket_started_at"] = None
                state["target_reached_at"] = None
                state["time_to_target_seconds"] = None
                state["max_favorable_excursion"] = 0.0
                state["max_adverse_excursion"] = 0.0
                state["max_spread_price"] = 0.0
                state["floating_net_at_trigger"] = None
            directions = {str(item.get("type", "UNKNOWN")) for item in basket_positions}
            state["direction"] = next(iter(directions)) if len(directions) == 1 else "MIXED"
            state["open_positions"] = len(basket_positions)
            state["floating_net_pnl"] = round(sum(self._net(p) for p in basket_positions), 2)
            now = time.time()
            new_basket_observation = state["basket_started_at"] is None
            if new_basket_observation:
                open_times = [float(p.get("time") or now) for p in basket_positions]
                state["basket_started_at"] = min(open_times) if open_times else now
                state["max_favorable_excursion"] = state["floating_net_pnl"]
                state["max_adverse_excursion"] = state["floating_net_pnl"]
            else:
                state["max_favorable_excursion"] = max(
                    float(state["max_favorable_excursion"]), state["floating_net_pnl"]
                )
                state["max_adverse_excursion"] = min(
                    float(state["max_adverse_excursion"]), state["floating_net_pnl"]
                )
            try:
                live_tick = self.adapter.tick(symbol)
                if live_tick:
                    state["max_spread_price"] = max(
                        float(state["max_spread_price"]),
                        float(live_tick["ask"]) - float(live_tick["bid"]),
                    )
            except Exception:
                pass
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

            if state["target_reached_at"] is None:
                state["target_reached_at"] = now
                state["time_to_target_seconds"] = max(
                    0.0, now - float(state["basket_started_at"] or now)
                )
                state["floating_net_at_trigger"] = state["floating_net_pnl"]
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
                self._complete(symbol, state, realised)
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
