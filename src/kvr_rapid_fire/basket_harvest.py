from __future__ import annotations

import time
from collections import defaultdict
from typing import Any


class IndependentBasketHarvester:
    """Close and account for each symbol's DEMO basket independently."""

    def __init__(
        self,
        adapter: Any,
        *,
        target_usd: float = 2.0,
        global_target_usd: float = 5.0,
        journal: Any = None,
    ) -> None:
        if target_usd <= 0 or global_target_usd <= 0:
            raise ValueError("Symbol and global harvest targets must be positive.")
        self.adapter = adapter
        self.target_usd = float(target_usd)
        self.global_target_usd = float(global_target_usd)
        self.journal = journal
        self._global: dict[str, Any] = {
            "target_usd": self.global_target_usd,
            "realised_pnl_since_last_harvest": 0.0,
            "floating_net_pnl": 0.0,
            "combined_net_pnl": 0.0,
            "harvest_status": "IDLE",
            "completed_global_harvests": 0,
            "position_ids": {},
            "close_errors": [],
            "triggered_at_net_pnl": None,
        }
        self._baskets: dict[str, dict[str, Any]] = {}
        if journal is not None:
            try:
                for row in journal.rows():
                    event = row.get("event")
                    if event == "BASKET_HARVEST" and row.get("symbol"):
                        state = self._state(str(row["symbol"]))
                        realised = float(row.get("realised_pnl") or 0.0)
                        state["realised_pnl"] += realised
                        state["completed_baskets"] += 1
                        state["harvest_status"] = "HARVESTED"
                        self._global["realised_pnl_since_last_harvest"] += realised
                    elif event == "GLOBAL_PORTFOLIO_HARVEST":
                        self._global["completed_global_harvests"] += 1
                        self._global["realised_pnl_since_last_harvest"] = 0.0
                        self._global["harvest_status"] = "HARVESTED"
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

    def _prune_broker_closed_positions(
        self, grouped: dict[str, list[dict[str, Any]]]
    ) -> None:
        """Remove positions that exited by broker SL/TP before a basket harvest.

        A symbol can open a fresh setup after an earlier position closes at its
        attached SL/TP. Those historical position IDs must not be carried into
        the next basket's realised-P&L reconciliation.
        """
        terminal_states = {
            "HARVESTING", "CLOSE_PARTIAL_FAILURE", "CLOSED_PENDING_RECONCILIATION",
            "GLOBAL_HARVESTING",
        }
        for symbol, state in self._baskets.items():
            if state["harvest_status"] in terminal_states:
                continue
            current_ids = {
                int(item.get("identifier") or item.get("ticket") or 0)
                for item in grouped.get(symbol, [])
            }
            tracked_ids = set(int(value) for value in state.get("position_ids", []))
            exited_ids = tracked_ids - current_ids
            if not exited_ids:
                continue
            if not hasattr(self.adapter, "position_is_fully_closed"):
                continue
            confirmed_closed: set[int] = set()
            for position_id in exited_ids:
                try:
                    fully_closed = self.adapter.position_is_fully_closed(position_id)
                    if fully_closed is not True:
                        continue
                    reconciled, realised = self._reconcile([position_id])
                    if not reconciled:
                        continue
                except Exception:
                    continue
                confirmed_closed.add(position_id)
                state["realised_pnl"] += realised
                if self.journal is not None:
                    try:
                        self.journal.record(
                            "POSITION_EXIT_RECONCILED",
                            symbol=symbol,
                            position_id=position_id,
                            realised_pnl=realised,
                            engine=self._entry_attribution(position_id)["engine"],
                            setup_id=self._entry_attribution(position_id)["setup_id"],
                            reason="BROKER_CLOSED_BEFORE_BASKET_HARVEST",
                        )
                    except Exception as exc:
                        state["journal_error"] = str(exc)
            if not confirmed_closed:
                continue
            state["position_ids"] = sorted(tracked_ids - confirmed_closed)
            global_ids = set(
                int(value)
                for value in self._global["position_ids"].get(symbol, [])
            )
            self._global["position_ids"][symbol] = sorted(
                global_ids - confirmed_closed
            )
            if not self._global["position_ids"][symbol]:
                self._global["position_ids"].pop(symbol, None)
            if not state["position_ids"]:
                # The old setup is flat. A subsequent entry starts a clean
                # basket and cannot inherit prior SL/TP deal history.
                state["harvest_status"] = "IDLE"
                state["basket_started_at"] = None
                state["target_reached_at"] = None
                state["time_to_target_seconds"] = None
                state["max_favorable_excursion"] = 0.0
                state["max_adverse_excursion"] = 0.0
                state["max_spread_price"] = 0.0
                state["floating_net_at_trigger"] = None
                state["floating_net_pnl"] = 0.0
                state["open_positions"] = 0

    def _entry_attribution(self, position_id: int) -> dict[str, Any]:
        """Recover the engine/setup identity recorded when this position opened."""
        if self.journal is None:
            return {"engine": "UNATTRIBUTED", "setup_id": None}
        for row in reversed(self.journal.rows()):
            if row.get("event") != "ENTRY":
                continue
            matched = False
            if row.get("position_id") is not None:
                try:
                    matched = int(row["position_id"]) == int(position_id)
                except (TypeError, ValueError):
                    matched = False
            # MT5 may acknowledge the deal before its position identifier is
            # queryable. Resolve the durable deal ticket again at close time.
            if (
                not matched
                and row.get("deal_ticket") is not None
                and hasattr(self.adapter, "position_id_for_deal")
            ):
                try:
                    resolved = self.adapter.position_id_for_deal(int(row["deal_ticket"]))
                    matched = resolved is not None and int(resolved) == int(position_id)
                except Exception:
                    matched = False
            if matched:
                engine = str(row.get("engine") or "UNATTRIBUTED")
                return {
                    "engine": engine if engine in {"A", "B", "C"} else "UNATTRIBUTED",
                    "setup_id": row.get("setup_id"),
                }
        return {"engine": "UNATTRIBUTED", "setup_id": None}

    def _engine_realised_breakdown(self, position_ids: list[int]) -> dict[str, float]:
        """Attribute broker-reconciled net P&L to the engine that opened each position."""
        if self.journal is None:
            return {}
        entries = {
            position_id: str(self._entry_attribution(position_id)["engine"])
            for position_id in position_ids
        }
        breakdown: dict[str, float] = {}
        for position_id in position_ids:
            engine = entries.get(int(position_id), "UNATTRIBUTED")
            reconciled, value = self._reconcile([int(position_id)])
            if reconciled:
                breakdown[engine] = round(breakdown.get(engine, 0.0) + value, 2)
        return breakdown

    def _complete(self, symbol: str, state: dict[str, Any], realised: float) -> None:
        state["realised_pnl"] += realised
        state["completed_baskets"] += 1
        self._global["realised_pnl_since_last_harvest"] += realised
        state["harvest_status"] = "HARVESTED"
        if self.journal is not None:
            try:
                # Persist one authoritative, broker-reconciled observation per
                # closed position. BASKET_HARVEST below remains aggregate-only.
                reconciled_ids = {
                    int(row["position_id"])
                    for row in self.journal.rows()
                    if row.get("event") == "POSITION_EXIT_RECONCILED"
                    and row.get("position_id") is not None
                }
                for raw_position_id in state.get("position_ids", []):
                    position_id = int(raw_position_id)
                    if position_id in reconciled_ids:
                        continue
                    reconciled, position_pnl = self._reconcile([position_id])
                    if not reconciled:
                        continue
                    attribution = self._entry_attribution(position_id)
                    self.journal.record(
                        "POSITION_EXIT_RECONCILED",
                        symbol=symbol,
                        position_id=position_id,
                        realised_pnl=position_pnl,
                        engine=attribution["engine"],
                        setup_id=attribution["setup_id"],
                        reason="KVR_BASKET_HARVEST",
                    )
                started = float(state.get("basket_started_at") or time.time())
                self.journal.record(
                    "BASKET_HARVEST",
                    symbol=symbol,
                    direction=state["direction"],
                    position_count=len(state["position_ids"]),
                    position_ids=sorted(int(value) for value in state.get("position_ids", [])),
                    target_usd=self.target_usd,
                    floating_net_at_trigger=state.get("floating_net_at_trigger"),
                    realised_pnl=realised,
                    engine_realised_pnl=self._engine_realised_breakdown(
                        [int(value) for value in state.get("position_ids", [])]
                    ),
                    engine_names=sorted(self._engine_realised_breakdown(
                        [int(value) for value in state.get("position_ids", [])]
                    )),
                    max_favorable_excursion=state["max_favorable_excursion"],
                    max_adverse_excursion=state["max_adverse_excursion"],
                    max_spread_price=state["max_spread_price"],
                    time_to_target_seconds=state.get("time_to_target_seconds"),
                    basket_hold_seconds=max(0.0, time.time() - started),
                    completed_baskets=state["completed_baskets"],
                )
            except Exception as exc:
                state["journal_error"] = str(exc)

    def _manage_global(
        self,
        grouped: dict[str, list[dict[str, Any]]],
        positions: list[dict[str, Any]],
        on_status: Any = None,
    ) -> bool:
        global_state = self._global
        if global_state["harvest_status"] == "HARVESTED":
            global_state["harvest_status"] = "ACTIVE"
            global_state["position_ids"] = {}
            global_state["close_errors"] = []
            global_state["triggered_at_net_pnl"] = None

        floating = round(sum(self._net(position) for position in positions), 2)
        # Portfolio harvest uses only currently open KVR positions.
        # Previously realised symbol harvests never contribute to this trigger.
        combined = floating
        global_state["floating_net_pnl"] = floating
        global_state["combined_net_pnl"] = combined
        must_retry = global_state["harvest_status"] in {
            "HARVESTING", "CLOSE_PARTIAL_FAILURE", "CLOSED_PENDING_RECONCILIATION"
        }
        if not must_retry and combined < self.global_target_usd:
            if global_state["harvest_status"] == "IDLE":
                global_state["harvest_status"] = "ACTIVE" if positions else "IDLE"
            return False

        if global_state["triggered_at_net_pnl"] is None:
            global_state["triggered_at_net_pnl"] = combined
        global_state["harvest_status"] = "HARVESTING"
        for symbol, symbol_positions in grouped.items():
            state = self._state(symbol)
            if state["harvest_status"] == "HARVESTED":
                state["position_ids"] = []
                state["basket_started_at"] = None
                state["target_reached_at"] = None
                state["time_to_target_seconds"] = None
                state["max_favorable_excursion"] = 0.0
                state["max_adverse_excursion"] = 0.0
                state["max_spread_price"] = 0.0
                state["floating_net_at_trigger"] = None
            directions = {
                str(item.get("type", "UNKNOWN")) for item in symbol_positions
            }
            state["direction"] = next(iter(directions)) if len(directions) == 1 else "MIXED"
            state["open_positions"] = len(symbol_positions)
            state["floating_net_pnl"] = round(
                sum(self._net(item) for item in symbol_positions), 2
            )
            ids = [
                int(item.get("identifier") or item.get("ticket") or 0)
                for item in symbol_positions
            ]
            state["position_ids"] = sorted(set(state["position_ids"]) | set(ids))
            global_state["position_ids"][symbol] = sorted(
                set(global_state["position_ids"].get(symbol, [])) | set(ids)
            )
            state["harvest_status"] = "GLOBAL_HARVESTING"

        if on_status is not None:
            on_status(self._report())

        close_errors: list[dict[str, Any]] = []
        for position in positions:
            try:
                result = self.adapter.close_position(int(position["ticket"]))
                if not result or not result.get("success"):
                    close_errors.append({
                        "symbol": str(position["symbol"]),
                        "ticket": int(position["ticket"]),
                        "error": (result or {}).get("error", "CLOSE_FAILED"),
                    })
                elif self.journal is not None:
                    self.journal.record(
                        "POSITION_CLOSE_ACCEPTED",
                        symbol=position.get("symbol"),
                        ticket=int(position["ticket"]),
                        close_deal_ticket=result.get("deal"),
                        reason="GLOBAL_PORTFOLIO_HARVEST",
                    )
            except Exception as exc:
                close_errors.append({
                    "symbol": str(position["symbol"]),
                    "ticket": int(position["ticket"]),
                    "error": str(exc),
                })
        try:
            remaining = [
                position for position in self.adapter.positions()
                if int(position.get("magic") or 0) == 26112901
            ]
        except Exception as exc:
            global_state["harvest_status"] = "CLOSE_PARTIAL_FAILURE"
            global_state["close_errors"] = [
                *close_errors, {"symbol": "ACCOUNT", "ticket": 0,
                                "error": f"POSITION_VERIFY_FAILED: {exc}"}
            ]
            return True
        for symbol, state in self._baskets.items():
            state["open_positions"] = sum(
                1 for item in remaining if str(item["symbol"]) == symbol
            )
        if remaining:
            global_state["harvest_status"] = "CLOSE_PARTIAL_FAILURE"
            global_state["close_errors"] = close_errors
            return True

        realised_by_symbol: dict[str, float] = {}
        for symbol, position_ids in global_state["position_ids"].items():
            reconciled, realised = self._reconcile(position_ids)
            if not reconciled:
                global_state["harvest_status"] = "CLOSED_PENDING_RECONCILIATION"
                global_state["close_errors"] = close_errors
                return True
            realised_by_symbol[symbol] = realised

        for symbol, realised in realised_by_symbol.items():
            state = self._state(symbol)
            self._complete(symbol, state, realised)
            state["floating_net_pnl"] = 0.0
            state["open_positions"] = 0
            state["close_errors"] = []

        global_realised = round(sum(realised_by_symbol.values()), 2)
        cycle_total = round(float(global_state["triggered_at_net_pnl"] or 0.0), 2)
        global_state["completed_global_harvests"] += 1
        global_state["harvest_status"] = "HARVESTED"
        global_state["last_realised_pnl"] = global_realised
        global_state["last_cycle_net_pnl"] = cycle_total
        global_state["realised_pnl_since_last_harvest"] = 0.0
        global_state["floating_net_pnl"] = 0.0
        global_state["combined_net_pnl"] = 0.0
        global_state["position_ids"] = {}
        global_state["close_errors"] = []
        if self.journal is not None:
            try:
                self.journal.record(
                    "GLOBAL_PORTFOLIO_HARVEST",
                    target_usd=self.global_target_usd,
                    realised_pnl=global_realised,
                    cycle_net_pnl=cycle_total,
                    triggered_at_net_pnl=global_state["triggered_at_net_pnl"],
                    symbols=sorted(realised_by_symbol),
                    completed_global_harvests=global_state["completed_global_harvests"],
                )
            except Exception as exc:
                global_state["journal_error"] = str(exc)
        return True

    def manage(self, symbols: list[str] | None = None, on_status: Any = None) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Basket harvesting blocked: account is not DEMO.")

        for symbol in symbols or []:
            self._state(str(symbol))

        # Basket harvesting must never touch manual or other-EA positions.
        # Unknown/missing magic values are excluded rather than assumed to be KVR.
        positions = [
            position for position in self.adapter.positions()
            if int(position.get("magic") or 0) == 26112901
        ]
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for position in positions:
            grouped[str(position["symbol"])].append(position)

        if self._manage_global(grouped, positions, on_status=on_status):
            return self._report()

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

        self._prune_broker_closed_positions(grouped)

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
                    elif self.journal is not None:
                        self.journal.record(
                            "POSITION_CLOSE_ACCEPTED",
                            symbol=symbol,
                            ticket=int(position["ticket"]),
                            close_deal_ticket=result.get("deal"),
                            reason="SYMBOL_BASKET_HARVEST",
                        )
                except Exception as exc:
                    close_errors.append({
                        "ticket": int(position["ticket"]),
                        "error": str(exc),
                    })

            try:
                remaining = [
                    p for p in self.adapter.positions()
                    if int(p.get("magic") or 0) == 26112901
                    and str(p["symbol"]) == symbol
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
            "global_portfolio": dict(self._global),
            "symbols": [dict(value) for value in sorted(
                self._baskets.values(), key=lambda item: item["symbol"]
            )],
        }
