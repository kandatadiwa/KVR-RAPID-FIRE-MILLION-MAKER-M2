from __future__ import annotations

import time
from typing import Any

from kvr_rapid_fire.instruments import classify_approved_symbol, permitted_direction


class DemoExecutionEngine:
    """DEMO-only, account-risk-capped market execution for qualified M1 setups."""

    def __init__(
        self,
        adapter: Any,
        *,
        risk_per_trade: float = 4.0,
        max_total_open_risk: float = 15.0,
        max_positions_per_asset: int = 2,
        max_total_open_positions: int = 6,
        max_spread_atr_fraction: float = 0.15,
        magic: int = 26112901,
        journal: Any = None,
        requested_volume: float | None = None,
    ) -> None:
        if (
            risk_per_trade <= 0
            or max_total_open_risk <= 0
            or not 1 <= max_positions_per_asset <= 2
            or not 1 <= max_total_open_positions <= 6
        ):
            raise ValueError(
                "Execution limits must be positive and respect the 2-per-symbol / 6-total caps."
            )
        self.adapter = adapter
        self.risk_per_trade = risk_per_trade
        self.max_total_open_risk = max_total_open_risk
        self.max_positions_per_asset = max_positions_per_asset
        self.max_total_open_positions = max_total_open_positions
        self.max_spread_atr_fraction = max_spread_atr_fraction
        self.magic = magic
        self.journal = journal
        self.requested_volume = requested_volume
        self._last_signal_bar: dict[str, int] = {}
        # Reserve the symbol before submitting either leg and keep it across
        # scanner cycles until broker positions have been observed and
        # subsequently confirmed flat by a fresh account snapshot.
        self._reserved_symbols: set[str] = set()
        self._reservation_seen_open: set[str] = set()
        self._reserved_deal_tickets: dict[str, set[int]] = {}

    def _position_risk(self, position: dict[str, Any]) -> float | None:
        stop = float(position.get("sl") or 0.0)
        if stop <= 0:
            return None
        side = "BUY" if position["type"] == "BUY" else "SELL"
        pnl = self.adapter.calculate_profit(
            side, position["symbol"], float(position["volume"]),
            float(position["price_open"]), stop,
        )
        if pnl is None:
            return None
        return max(0.0, -float(pnl))

    def process(
        self,
        candidates: list[dict[str, Any]],
        *,
        blocked_symbols: set[str] | None = None,
    ) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Execution blocked: account is not DEMO.")
        positions = self.adapter.positions()
        pending_orders = self.adapter.pending_orders()
        blocked_symbols = {str(item) for item in (blocked_symbols or set())}
        open_symbols = {str(position["symbol"]) for position in positions}
        for reserved_symbol in tuple(self._reserved_symbols):
            if reserved_symbol in open_symbols:
                self._reservation_seen_open.add(reserved_symbol)
                continue
            if reserved_symbol in blocked_symbols or pending_orders:
                continue

            deal_tickets = self._reserved_deal_tickets.get(reserved_symbol, set())
            history_reconciled = False
            if deal_tickets and hasattr(self.adapter, "position_id_for_deal") and hasattr(
                self.adapter, "position_is_fully_closed"
            ):
                closure_states: list[bool] = []
                for deal_ticket in deal_tickets:
                    try:
                        position_id = self.adapter.position_id_for_deal(deal_ticket)
                        if position_id is None:
                            closure_states = []
                            break
                        closed = self.adapter.position_is_fully_closed(position_id)
                    except Exception:
                        # History can lag a just-filled/just-closed deal. Keep
                        # the reservation and let the next scan retry; do not
                        # fail the entire multi-symbol execution cycle.
                        closure_states = []
                        break
                    if closed is None:
                        closure_states = []
                        break
                    closure_states.append(closed)
                history_reconciled = bool(closure_states) and all(closure_states)

            # Deal history catches fast open/close cycles between snapshots.
            # If history cannot yet resolve a deal ticket, an observed-open then
            # confirmed-flat broker snapshot is also sufficient to release the
            # reservation; never use this fallback before an open was observed.
            snapshot_reconciled = reserved_symbol in self._reservation_seen_open
            if history_reconciled or snapshot_reconciled:
                self._reserved_symbols.discard(reserved_symbol)
                self._reservation_seen_open.discard(reserved_symbol)
                self._reserved_deal_tickets.pop(reserved_symbol, None)
        if pending_orders:
            return {
                "mode": "DEMO_AUTO",
                "submitted": 0,
                "blocked": [{
                    "symbol": "ACCOUNT",
                    "reason": "PENDING_ORDERS_PRESENT_UNASSESSED",
                }],
                "open_positions": len(positions),
                "pending_orders": len(pending_orders),
                "open_risk": None,
            }
        open_risks: list[float] = []
        for position in positions:
            risk = self._position_risk(position)
            if risk is None:
                return {
                    "mode": "DEMO_AUTO",
                    "submitted": 0,
                    "blocked": [{
                        "symbol": position["symbol"],
                        "reason": "OPEN_POSITION_HAS_NO_VERIFIABLE_STOP",
                    }],
                    "open_positions": len(positions),
                    "open_risk": None,
                }
            open_risks.append(risk)

        total_open_risk = sum(open_risks)
        current_open_positions = len(positions)
        report: dict[str, Any] = {
            "mode": "DEMO_AUTO",
            "submitted": 0,
            "blocked": [],
            "orders": [],
            "open_positions": len(positions),
            "open_risk": round(total_open_risk, 2),
        }
        blocked_symbols = blocked_symbols or set()
        positions_by_symbol: dict[str, int] = {}
        directions_by_symbol: dict[str, set[str]] = {}
        for position in positions:
            symbol = str(position["symbol"])
            positions_by_symbol[symbol] = positions_by_symbol.get(symbol, 0) + 1
            directions_by_symbol.setdefault(symbol, set()).add(str(position["type"]))

        for candidate in candidates:
            symbol = str(candidate.get("symbol", ""))
            if not candidate.get("setup"):
                continue
            if symbol in blocked_symbols:
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "PREVIOUS_BASKET_AWAITING_BROKER_RECONCILIATION",
                })
                continue
            if symbol in self._reserved_symbols:
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "SYMBOL_BASKET_RESERVED_PENDING_BROKER_RECONCILIATION",
                })
                continue
            signal_time = int(candidate.get("signal_bar_time") or 0)
            if not symbol or signal_time <= 0:
                report["blocked"].append({"symbol": symbol, "reason": "INVALID_SIGNAL"})
                continue
            if self._last_signal_bar.get(symbol) == signal_time:
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "SIGNAL_ALREADY_PROCESSED_THIS_M1_BAR",
                })
                continue
            try:
                direction = str(candidate["direction"])
                if direction not in {"BUY", "SELL"}:
                    raise ValueError("INVALID_DIRECTION")
                symbol_info = self.adapter.symbol_info(symbol)
                if classify_approved_symbol(symbol, symbol_info) is None:
                    raise ValueError("SYMBOL_NOT_IN_APPROVED_TRADING_UNIVERSE")
                if not permitted_direction(symbol, direction):
                    raise ValueError("SYMBOL_OR_DIRECTION_NOT_PERMITTED")
                existing_directions = directions_by_symbol.get(symbol, set())
                if len(existing_directions) > 1:
                    raise ValueError("MIXED_DIRECTION_BASKET_BLOCKS_NEW_ENTRIES")
                if existing_directions and direction not in existing_directions:
                    raise ValueError("OPPOSITE_DIRECTION_POSITION_ALREADY_OPEN")
                if current_open_positions + 2 > self.max_total_open_positions:
                    raise ValueError("INSUFFICIENT_ACCOUNT_SLOTS_FOR_TWO_POSITION_SETUP")
                if positions_by_symbol.get(symbol, 0) + 2 > self.max_positions_per_asset:
                    raise ValueError("MAX_POSITIONS_PER_ASSET_REACHED")
                stop = float(candidate["stop_loss"])
                trigger = float(candidate.get("trigger_price") or 0.0)
                live_tick = self.adapter.tick(symbol)
                if not live_tick:
                    raise ValueError("LIVE_TICK_UNAVAILABLE")
                tick_time_msc = int(live_tick.get("time_msc", 0))
                tick_age = (
                    time.time() - tick_time_msc / 1000.0
                    if tick_time_msc
                    else float("inf")
                )
                if tick_age > 120 or tick_age < -5:
                    raise ValueError("STALE_LIVE_TICK")
                ask = float(live_tick["ask"])
                bid = float(live_tick["bid"])
                atr_value = float(candidate.get("atr") or 0.0)
                if bid <= 0 or ask <= bid or atr_value <= 0:
                    raise ValueError("INVALID_LIVE_QUOTE_OR_ATR")
                if (ask - bid) / atr_value > self.max_spread_atr_fraction:
                    raise ValueError("LIVE_SPREAD_TOO_HIGH_RELATIVE_TO_ATR")
                entry = ask if direction == "BUY" else bid
                if (direction == "BUY" and entry <= trigger) or (
                    direction == "SELL" and entry >= trigger
                ):
                    raise ValueError("BREAKOUT_NO_LONGER_ACTIVE")
                risk_distance = entry - stop if direction == "BUY" else stop - entry
                if risk_distance <= 0:
                    raise ValueError("PRICE_ALREADY_INVALIDATED_STOP")
                target = (
                    entry + 2.0 * risk_distance
                    if direction == "BUY"
                    else entry - 2.0 * risk_distance
                )
                if (
                    direction == "BUY" and not (0 < stop < entry < target)
                ) or (
                    direction == "SELL" and not (0 < target < entry < stop)
                ):
                    raise ValueError("INVALID_ORDER_GEOMETRY")

                info = self.adapter.symbol_info(symbol)
                if not info or not info.get("visible") or not info.get("trade_allowed"):
                    raise ValueError("SYMBOL_NOT_TRADABLE")
                volume = float(info["volume_min"])
                step = float(info["volume_step"])
                maximum = float(info["volume_max"])
                if step <= 0 or volume <= 0 or maximum < volume:
                    raise ValueError("INVALID_BROKER_VOLUME_SPECIFICATION")

                chosen: float | None = None
                fallback_used = False
                requested = (
                    float(self.requested_volume)
                    if self.requested_volume is not None else None
                )
                if requested is not None:
                    steps = (requested - float(info["volume_min"])) / step
                    requested_is_valid = (
                        requested >= float(info["volume_min"]) - 1e-9
                        and requested <= maximum + 1e-9
                        and abs(steps - round(steps)) <= 1e-7
                    )
                    if not requested_is_valid:
                        raise ValueError("SELECTED_LOT_INVALID_FOR_BROKER_VOLUME_SPEC")
                    loss = self.adapter.calculate_profit(
                        direction, symbol, requested, entry, stop
                    )
                    if loss is None:
                        raise ValueError("STOP_RISK_CALCULATION_UNAVAILABLE")
                    risk = max(0.0, -float(loss))
                    if risk > self.risk_per_trade:
                        raise ValueError("SELECTED_LOT_EXCEEDS_PER_POSITION_RISK_CAP")
                    chosen = requested
                else:
                    while volume <= maximum + step * 1e-8:
                        loss = self.adapter.calculate_profit(
                            direction, symbol, volume, entry, stop
                        )
                        if loss is None:
                            raise ValueError("STOP_RISK_CALCULATION_UNAVAILABLE")
                        risk = max(0.0, -float(loss))
                        if risk > self.risk_per_trade:
                            break
                        chosen = volume
                        volume = round(volume + step, 8)
                    if chosen is None:
                        raise ValueError("BROKER_MINIMUM_VOLUME_EXCEEDS_PER_TRADE_RISK")

                estimated = self.adapter.calculate_profit(
                    direction, symbol, chosen, entry, stop
                )
                if estimated is None:
                    raise ValueError("STOP_RISK_CALCULATION_UNAVAILABLE")
                new_risk = max(0.0, -float(estimated))
                setup_slots = 2
                setup_risk = new_risk * setup_slots
                if total_open_risk + setup_risk > self.max_total_open_risk:
                    raise ValueError("ACCOUNT_RISK_CAP_REACHED_FOR_TWO_POSITION_SETUP")

                # Acquire the symbol reservation before the first broker call.
                # This also protects the interval between the two setup legs.
                self._reserved_symbols.add(symbol)
                submitted_results: list[dict[str, Any]] = []
                try:
                    for leg in range(setup_slots):
                        result = self.adapter.submit_market_order(
                            symbol=symbol, direction=direction, volume=chosen,
                            stop_loss=stop, take_profit=target, magic=self.magic,
                            max_risk=min(
                                self.risk_per_trade,
                                self.max_total_open_risk - total_open_risk,
                            ),
                        )
                        if not result.get("success"):
                            raise ValueError(result.get("error", "ORDER_REJECTED"))
                        if result.get("deal_ticket") and hasattr(
                            self.adapter, "position_id_for_deal"
                        ):
                            try:
                                result["position_id"] = self.adapter.position_id_for_deal(
                                    int(result["deal_ticket"])
                                )
                            except Exception:
                                # Fill history may lag; retain deal ticket and engine identity.
                                result["position_id"] = None
                        submitted_results.append(result)
                        if self.journal is not None:
                            try:
                                self.journal.record(
                                    "ORDER_ACCEPTED",
                                    symbol=symbol,
                                    direction=direction,
                                    ticket=result.get("ticket"),
                                    order_ticket=result.get("order_ticket"),
                                    deal_ticket=result.get("deal_ticket"),
                                    position_id=result.get("position_id"),
                                    broker_retcode=result.get("retcode"),
                                    broker_comment=result.get("broker_comment"),
                                    fill_confirmed=result.get("fill_confirmed", False),
                                    volume=chosen,
                                    signal_bar_time=signal_time,
                                    engine=candidate.get("engine"),
                                    engine_variant=candidate.get("variant"),
                                    engine_reason=candidate.get("signal_reason"),
                                    setup_id=str(
                                        candidate.get("setup_id") or f"{symbol}:{signal_time}"
                                    ),
                                    setup_leg=leg + 1,
                                    setup_size=setup_slots,
                                )
                            except Exception as journal_error:
                                report.setdefault("journal_errors", []).append(
                                    str(journal_error)
                                )
                        total_open_risk += new_risk
                        positions_by_symbol[symbol] = positions_by_symbol.get(symbol, 0) + 1
                        current_open_positions += 1
                        report["orders"].append({
                            "symbol": symbol, "direction": direction, "volume": chosen,
                            "requested_volume": requested,
                            "engine": candidate.get("engine"),
                            "engine_variant": candidate.get("variant"),
                            "setup_id": str(candidate.get("setup_id") or f"{symbol}:{signal_time}"),
                            "lot_fallback_used": fallback_used,
                            "estimated_stop_risk": round(new_risk, 2),
                            "ticket": result.get("ticket"), "setup_leg": leg + 1,
                            "setup_size": setup_slots,
                        })
                except Exception as submit_error:
                    rollback_errors: list[str] = []
                    for partial in submitted_results:
                        try:
                            closed = self.adapter.close_position(int(partial["ticket"]))
                            if not closed or not closed.get("success"):
                                rollback_error = str(
                                    (closed or {}).get("error", "ROLLBACK_CLOSE_FAILED")
                                )
                                rollback_errors.append(rollback_error)
                                if self.journal is not None:
                                    try:
                                        self.journal.record(
                                            "ROLLBACK_CLOSE_FAILED",
                                            symbol=symbol,
                                            ticket=partial.get("ticket"),
                                            reason=rollback_error,
                                        )
                                    except Exception as journal_error:
                                        report.setdefault("journal_errors", []).append(
                                            str(journal_error)
                                        )
                            elif self.journal is not None:
                                try:
                                    self.journal.record(
                                        "ROLLBACK_CLOSE_ACCEPTED",
                                        symbol=symbol,
                                        ticket=partial.get("ticket"),
                                        close_deal_ticket=closed.get("deal"),
                                        reason="TWO_POSITION_SETUP_ROLLBACK",
                                    )
                                except Exception as journal_error:
                                    report.setdefault("journal_errors", []).append(
                                        str(journal_error)
                                    )
                        except Exception as rollback_exc:
                            rollback_errors.append(str(rollback_exc))
                    partial_tickets = {
                        int(item["ticket"])
                        for item in submitted_results
                        if item.get("ticket") is not None
                    }
                    report["orders"] = [
                        order for order in report["orders"]
                        if order.get("ticket") not in partial_tickets
                    ]
                    rollback_flat_confirmed = False
                    try:
                        live_positions = self.adapter.positions()
                        current_open_positions = len(live_positions)
                        positions_by_symbol = {}
                        directions_by_symbol = {}
                        total_open_risk = 0.0
                        for live_position in live_positions:
                            live_symbol = str(live_position["symbol"])
                            positions_by_symbol[live_symbol] = (
                                positions_by_symbol.get(live_symbol, 0) + 1
                            )
                            directions_by_symbol.setdefault(
                                live_symbol, set()
                            ).add(str(live_position["type"]))
                            live_risk = self._position_risk(live_position)
                            if live_risk is None:
                                raise ValueError("ROLLBACK_POSITION_RISK_UNVERIFIABLE")
                            total_open_risk += live_risk
                        report["open_positions"] = current_open_positions
                        rollback_flat_confirmed = not any(
                            str(item["symbol"]) == symbol for item in live_positions
                        )
                    except Exception as refresh_error:
                        rollback_errors.append(
                            "POST_ROLLBACK_STATE_REFRESH_FAILED: " + str(refresh_error)
                        )
                    if rollback_flat_confirmed and not rollback_errors:
                        self._reserved_symbols.discard(symbol)
                        self._reservation_seen_open.discard(symbol)
                    if rollback_errors:
                        report.setdefault("partial_setup_failures", []).append({
                            "symbol": symbol,
                            "tickets": sorted(partial_tickets),
                            "rollback_errors": rollback_errors,
                        })
                    raise ValueError(
                        "TWO_POSITION_SETUP_NOT_COMPLETED: " + str(submit_error)
                    ) from submit_error

                # Retain broker deal tickets so a fast open-and-harvest cycle
                # can release its reservation from deal history even if no
                # position snapshot ever observed the short-lived basket.
                deal_tickets = {
                    int(result.get("deal_ticket") or 0)
                    for result in submitted_results
                    if int(result.get("deal_ticket") or 0) > 0
                }
                if deal_tickets:
                    self._reserved_deal_tickets[symbol] = deal_tickets

                # Keep the reservation after success; broker position snapshots
                # can lag the order acknowledgements across scanner cycles.
                self._last_signal_bar[symbol] = signal_time
                report["submitted"] += setup_slots
                report["setups_completed"] = report.get("setups_completed", 0) + 1
                if self.journal is not None:
                    for result in submitted_results:
                        try:
                            fill_price = float(result.get("fill_price") or entry)
                            opposite_quote = bid if direction == "BUY" else ask
                            spread_pnl = self.adapter.calculate_profit(
                                direction, symbol, chosen, entry, opposite_quote
                            )
                            slippage_pnl = self.adapter.calculate_profit(
                                direction, symbol, chosen, entry, fill_price
                            )
                            ema9 = float(candidate.get("ema9") or 0.0)
                            ema21 = float(candidate.get("ema21") or 0.0)
                            self.journal.record(
                                "ENTRY",
                                symbol=symbol,
                                direction=direction,
                                ticket=result.get("ticket"),
                                order_ticket=result.get("order_ticket"),
                                deal_ticket=result.get("deal_ticket"),
                                position_id=result.get("position_id"),
                                broker_retcode=result.get("retcode"),
                                broker_comment=result.get("broker_comment"),
                                fill_confirmed=result.get("fill_confirmed", False),
                                volume=chosen, signal_bar_time=signal_time,
                                engine=candidate.get("engine"),
                                engine_variant=candidate.get("variant"),
                                engine_reason=candidate.get("signal_reason"),
                                setup_id=str(
                                    candidate.get("setup_id") or f"{symbol}:{signal_time}"
                                ),
                                signal_age_seconds=max(0.0, time.time() - signal_time),
                                expected_entry_price=entry,
                                fill_price=fill_price,
                                spread_price=ask - bid,
                                spread_cost_usd=(
                                    max(0.0, -float(spread_pnl))
                                    if spread_pnl is not None else None
                                ),
                                slippage_cost_usd=(
                                    max(0.0, -float(slippage_pnl))
                                    if slippage_pnl is not None else None
                                ),
                                atr=atr_value, ema9=ema9 or None, ema21=ema21 or None,
                                ema50=candidate.get("ema50"),
                                ema9_touch_distance_atr=(
                                    abs(entry - ema9) / atr_value if ema9 else None
                                ),
                                ema21_touch_distance_atr=(
                                    abs(entry - ema21) / atr_value if ema21 else None
                                ),
                                signal_close=candidate.get("close"),
                                score=candidate.get("score"),
                                regime=candidate.get("regime"), trigger_price=trigger,
                                stop_loss=stop, take_profit=target, setup_size=setup_slots,
                            )
                        except Exception as journal_error:
                            report.setdefault("journal_errors", []).append(
                                {"symbol": symbol, "error": str(journal_error)}
                            )
                report["open_positions"] = current_open_positions
                directions_by_symbol.setdefault(symbol, set()).add(direction)
            except Exception as exc:
                report["blocked"].append({"symbol": symbol, "reason": str(exc)})

        report["open_positions_after_cycle"] = current_open_positions
        report["open_risk_after_cycle"] = round(total_open_risk, 2)
        return report
