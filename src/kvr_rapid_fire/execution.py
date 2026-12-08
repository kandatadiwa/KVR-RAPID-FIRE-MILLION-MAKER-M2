from __future__ import annotations

import json
import time
from contextlib import nullcontext
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
from threading import Lock, RLock
from typing import Any, cast

from kvr_rapid_fire.asset_universe import classify_tradable_symbol, direction_permitted


class DemoExecutionEngine:
    """DEMO-only market execution; requested strategy gates are disabled."""

    def __init__(
        self, adapter: Any, *, risk_per_trade: float = 4.0,
        positions_per_setup: int = 3,
        max_total_open_risk: float = 15.0, max_positions_per_asset: int = 0,
        max_spread_atr_fraction: float = 0.15,
        trailing_enabled: bool = False, trailing_activation_r: float = 1.0,
        trailing_atr_multiple: float = 1.5, basket_harvest_enabled: bool = True,
        basket_profit_target_usd: float = 10.0, max_basket_loss_usd: float = 20.0,
        magic: int = 26112901,
        journal_path: str = "data/execution_journal.jsonl",
    ) -> None:
        if (
            risk_per_trade <= 0
            or positions_per_setup < 1
            or positions_per_setup > 3
            or max_total_open_risk <= 0
        ):
            raise ValueError("Invalid execution risk or position limits.")
        if trailing_activation_r <= 0 or trailing_atr_multiple <= 0:
            raise ValueError("Trailing parameters must be positive.")
        if basket_profit_target_usd <= 0:
            raise ValueError("Basket profit target must be positive.")
        if max_basket_loss_usd <= 0:
            raise ValueError("Basket loss limit must be positive.")
        self.adapter = adapter
        self._execution_lock = RLock()
        self.risk_per_trade = risk_per_trade
        self.positions_per_setup = positions_per_setup
        self.max_total_open_risk = max_total_open_risk
        self.max_positions_per_asset = max_positions_per_asset
        self.max_spread_atr_fraction = max_spread_atr_fraction
        self.selected_lot_size: float | None = None
        if not isinstance(magic, int) or isinstance(magic, bool) or magic <= 0:
            raise ValueError("magic must be a positive integer")
        self.magic = magic
        self.trailing_enabled = trailing_enabled
        self.trailing_activation_r = trailing_activation_r
        self.trailing_atr_multiple = trailing_atr_multiple
        self.basket_harvest_enabled = basket_harvest_enabled
        self.basket_profit_target_usd = basket_profit_target_usd
        self.max_basket_loss_usd = max_basket_loss_usd
        self._last_signal_bar: dict[str, int] = {}
        self._harvest_bar_floor: dict[str, int] = {}
        self.journal_path = Path(journal_path)
        self._journal_lock = Lock()
        self._journal_error: str | None = None
        self._harvest_pending = self._restore_harvest_pending()

    def _restore_harvest_pending(self) -> bool:
        """Restore an interrupted close latch from the persistent execution journal."""
        if not self.journal_path.exists():
            return False
        pending = False
        try:
            with self.journal_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    event = item.get("event")
                    if event == "BASKET_HARVEST_TRIGGERED":
                        pending = True
                    elif event == "BASKET_HARVEST_COMPLETE":
                        pending = False
                    elif event == "MANUAL_CLOSE":
                        pending = not bool(item.get("complete"))
        except OSError:
            return True
        if pending:
            try:
                return bool(self._owned_positions(self.adapter.positions()))
            except Exception:
                return True
        return False

    def _journal(self, event: str, **fields: Any) -> None:
        record = {"timestamp": datetime.now(UTC).isoformat(), "event": event, **fields}
        try:
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            with self._journal_lock, self.journal_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, default=str) + "\n")
        except OSError:
            self._journal_error = "JOURNAL_WRITE_FAILED"

    def close_all_owned(self, candidates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        with self._execution_lock:
            return self._close_all_owned_locked(candidates)

    def _close_all_owned_locked(
        self, candidates: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        if self.adapter.account_snapshot().get("trade_mode") != "DEMO":
            raise RuntimeError("Manual basket close blocked: MT5 account is not DEMO.")
        positions = self.adapter.positions()
        if not self._owned_positions(positions):
            result = {"triggered": True, "complete": True, "reason": "NO_KVR_POSITIONS",
                      "close_requests": [], "remaining_tickets": [], "entries_blocked": False}
            self._journal("MANUAL_CLOSE", **result)
            return result
        result = self._harvest_basket(positions, candidates or [], "MANUAL_CLOSE_REQUEST")
        self._journal("MANUAL_CLOSE", **result)
        return result

    def _owned_positions(self, positions: list[dict[str, Any]]):
        return [p for p in positions if int(p.get("magic") or 0) == self.magic]

    def _basket_float(self, positions: list[dict[str, Any]]) -> float:
        # MT5 position profit + swap; commissions/fees may be booked separately.
        return sum(float(p.get("profit") or 0.0) + float(p.get("swap") or 0.0)
                   for p in self._owned_positions(positions))

    def _close_demo_position(self, position: dict[str, Any]) -> dict[str, Any]:
        """Serialize direct MT5 close calls against scanner and adapter I/O."""
        with getattr(self.adapter, "_io_lock", nullcontext()):
            return self._close_demo_position_locked(position)

    def _close_demo_position_locked(self, position: dict[str, Any]) -> dict[str, Any]:
        """Submit a ticket-specific close request. Caller must reconcile afterwards."""
        self.adapter._require_connection()
        # Account mode and identity are verified once at the start of the
        # management cycle. Re-querying account_info and the full position list
        # for every ticket needlessly serializes broker I/O during a basket close.
        mt5 = self.adapter._mt5
        ticket = int(position["ticket"])
        rows = mt5.positions_get(ticket=ticket)
        if rows is None:
            return {"accepted": False, "ticket": ticket,
                    "error": f"POSITION_LOOKUP_FAILED: {mt5.last_error()}"}
        if len(rows) == 0:
            return {"accepted": True, "ticket": ticket, "already_closed": True}
        live = cast(Any, rows[0])
        position_type = int(live.type)
        live_magic: int = int(live.magic)
        live_volume: float = float(live.volume)
        live_direction = (
            "BUY" if position_type == int(mt5.POSITION_TYPE_BUY)
            else "SELL" if position_type == int(mt5.POSITION_TYPE_SELL)
            else "UNKNOWN"
        )
        current = {
            "ticket": int(live.ticket), "magic": int(live.magic),
            "symbol": str(live.symbol), "type": live_direction,
            "volume": float(live.volume),
        }
        if live_magic != self.magic:
            return {"accepted": False, "ticket": ticket, "error": "POSITION_OWNERSHIP_MISMATCH"}
        if current["type"] == "UNKNOWN":
            return {"accepted": False, "ticket": ticket, "error": "POSITION_TYPE_UNSUPPORTED"}
        symbol = str(current["symbol"])
        direction = str(current["type"])
        info = mt5.symbol_info(symbol)
        tick = mt5.symbol_info_tick(symbol)
        if info is None or tick is None or not info.visible:
            return {"accepted": False, "ticket": ticket, "error": "SYMBOL_OR_TICK_UNAVAILABLE"}
        tick_time_msc = int(getattr(tick, "time_msc", 0))
        tick_age = time.time() - tick_time_msc / 1000.0 if tick_time_msc else float("inf")
        if tick_age > 120 or tick_age < -5:
            return {"accepted": False, "ticket": ticket, "error": "STALE_CLOSE_QUOTE"}
        volume = live_volume
        if volume <= 0:
            return {"accepted": False, "ticket": ticket, "error": "INVALID_POSITION_VOLUME"}
        close_type = mt5.ORDER_TYPE_SELL if direction == "BUY" else mt5.ORDER_TYPE_BUY
        raw_price = float(tick.bid if direction == "BUY" else tick.ask)
        tick_size = float(info.trade_tick_size or info.point)
        price = round(round(raw_price / tick_size) * tick_size, int(info.digits))
        flags = int(getattr(info, "filling_mode", 0))
        if flags & int(getattr(mt5, "SYMBOL_FILLING_IOC", 2)):
            filling = mt5.ORDER_FILLING_IOC
        elif flags & int(getattr(mt5, "SYMBOL_FILLING_FOK", 1)):
            filling = mt5.ORDER_FILLING_FOK
        else:
            filling = mt5.ORDER_FILLING_RETURN
        request = {
            "action": mt5.TRADE_ACTION_DEAL, "position": ticket, "symbol": symbol,
            "volume": volume, "type": close_type, "price": price, "deviation": 20,
            "magic": self.magic, "comment": "KVR-M2-BASKET-HARVEST",
            "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling,
        }
        check = mt5.order_check(request)
        if check is None or int(check.retcode) != 0:
            detail = (
                mt5.last_error()
                if check is None
                else getattr(check, "comment", str(check.retcode))
            )
            return {"accepted": False, "ticket": ticket, "error": f"CLOSE_CHECK_FAILED: {detail}"}
        result = mt5.order_send(request)
        if result is None:
            return {
                "accepted": False,
                "ticket": ticket,
                "error": f"CLOSE_SEND_FAILED: {mt5.last_error()}",
            }
        accepted_codes = {
            int(getattr(mt5, "TRADE_RETCODE_DONE", 10009)),
            int(getattr(mt5, "TRADE_RETCODE_DONE_PARTIAL", 10010)),
            int(getattr(mt5, "TRADE_RETCODE_PLACED", 10008)),
        }
        if int(result.retcode) not in accepted_codes:
            return {"accepted": False, "ticket": ticket,
                    "error": f"CLOSE_REJECTED: {result.retcode} {result.comment}"}
        return {"accepted": True, "ticket": ticket, "retcode": int(result.retcode)}

    def _harvest_basket(self, positions: list[dict[str, Any]],
                        candidates: list[dict[str, Any]], reason: str) -> dict[str, Any]:
        owned = self._owned_positions(positions)
        # Latch before any broker calls. Any exception or uncertain broker response
        # must keep new entries blocked until a fresh position snapshot proves flat.
        self._harvest_pending = True
        self._journal(
            "BASKET_HARVEST_TRIGGERED",
            reason=reason,
            floating_pnl=self._basket_float(positions),
            tickets=[int(p["ticket"]) for p in owned],
        )
        results: list[dict[str, Any]] = []
        for position in owned:
            ticket = int(position["ticket"])
            try:
                results.append(self._close_demo_position(position))
            except Exception as exc:
                results.append({
                    "accepted": False, "ticket": ticket,
                    "error": f"CLOSE_EXCEPTION: {type(exc).__name__}: {exc}",
                })
        # Never infer closure from order_send; reconcile actual broker positions.
        try:
            remaining = self._owned_positions(self.adapter.positions())
        except Exception as exc:
            remaining_tickets = [int(p["ticket"]) for p in owned]
            self._journal(
                "BASKET_HARVEST_PENDING",
                reason=reason,
                close_requests=results,
                remaining_tickets=remaining_tickets,
                reconciliation_error=f"{type(exc).__name__}: {exc}",
            )
            return {
                "triggered": True, "complete": False, "reason": reason,
                "target": self.basket_profit_target_usd,
                "floating_at_trigger": round(self._basket_float(positions), 2),
                "close_requests": results,
                "remaining_tickets": remaining_tickets,
                "reconciliation_error": f"{type(exc).__name__}: {exc}",
                "entries_blocked": True,
            }
        if remaining:
            remaining_tickets = [int(p["ticket"]) for p in remaining]
            self._journal(
                "BASKET_HARVEST_PENDING",
                reason=reason,
                close_requests=results,
                remaining_tickets=remaining_tickets,
            )
            return {
                "triggered": True, "complete": False, "reason": reason,
                "target": self.basket_profit_target_usd,
                "floating_at_trigger": round(self._basket_float(positions), 2),
                "close_requests": results,
                "remaining_tickets": remaining_tickets,
                "entries_blocked": True,
            }
        self._harvest_pending = False
        self._journal("BASKET_HARVEST_COMPLETE", reason=reason, close_requests=results)
        for item in candidates:
            symbol = str(item.get("symbol") or "")
            if symbol:
                self._harvest_bar_floor[symbol] = max(
                    self._harvest_bar_floor.get(symbol, 0),
                    int(item.get("signal_bar_time") or 0),
                )
        return {
            "triggered": True, "complete": True, "reason": reason,
            "target": self.basket_profit_target_usd,
            "floating_at_trigger": round(self._basket_float(positions), 2),
            "close_requests": results, "remaining_tickets": [], "entries_blocked": False,
            "reentry_rule": "Require a newer completed M1 signal bar after harvest.",
        }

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

    def _manage_trailing_stops(self, positions: list[dict[str, Any]],
                               candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not self.trailing_enabled:
            return []
        atr_by_symbol = {
            str(item.get("symbol")): float(item.get("atr") or 0.0)
            for item in candidates if item.get("symbol") and float(item.get("atr") or 0.0) > 0
        }
        changes: list[dict[str, Any]] = []
        for position in positions:
            if int(position.get("magic") or 0) != self.magic:
                continue
            symbol = str(position["symbol"])
            atr = atr_by_symbol.get(symbol, 0.0)
            old_stop = float(position.get("sl") or 0.0)
            entry = float(position.get("price_open") or 0.0)
            current = float(position.get("price_current") or 0.0)
            if atr <= 0 or old_stop <= 0 or entry <= 0 or current <= 0:
                continue
            direction = str(position["type"])
            initial_risk = entry - old_stop if direction == "BUY" else old_stop - entry
            favorable_move = current - entry if direction == "BUY" else entry - current
            if initial_risk <= 0 or favorable_move < initial_risk * self.trailing_activation_r:
                continue
            trail_distance = atr * self.trailing_atr_multiple
            minimum_lock = atr * 0.05
            if direction == "BUY":
                proposed = max(entry + minimum_lock, current - trail_distance)
                improves = proposed >= old_stop + atr * 0.10
            else:
                proposed = min(entry - minimum_lock, current + trail_distance)
                improves = proposed <= old_stop - atr * 0.10
            if not improves:
                continue
            result = self.adapter.modify_position_stop(
                ticket=int(position["ticket"]), symbol=symbol, direction=direction,
                stop_loss=proposed, take_profit=float(position.get("tp") or 0.0),
                current_stop=old_stop, magic=self.magic,
            )
            changes.append({
                "ticket": int(position["ticket"]), "symbol": symbol,
                "direction": direction, "old_stop": old_stop, "proposed_stop": proposed,
                "success": bool(result.get("success")), "error": result.get("error"),
            })
        return changes

    def manage_positions(self, candidates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Independently monitor KVR basket P/L and protective trailing stops; never enter."""
        candidates = candidates or []
        with self._execution_lock:
            account = self.adapter.account_snapshot()
            if account.get("trade_mode") != "DEMO":
                raise RuntimeError("Position management blocked: account is not DEMO.")
            positions = self.adapter.positions()
            owned = self._owned_positions(positions)
            if self.basket_harvest_enabled and self._harvest_pending:
                harvest = self._harvest_basket(
                    positions, candidates, "MONITOR_RETRY_PENDING_HARVEST"
                )
                return {"mode": "DEMO_MANAGEMENT_ONLY", "basket_harvest": harvest,
                        "basket_floating_pnl": round(self._basket_float(positions), 2),
                        "entries_blocked": not harvest["complete"], "trailing_changes": []}
            floating = self._basket_float(positions)
            if self.basket_harvest_enabled and owned and floating <= -self.max_basket_loss_usd:
                harvest = self._harvest_basket(
                    positions, candidates, "GLOBAL_FLOAT_LOSS_LIMIT_REACHED"
                )
                return {"mode": "DEMO_MANAGEMENT_ONLY", "basket_harvest": harvest,
                        "basket_floating_pnl": round(floating, 2),
                        "loss_limit_usd": self.max_basket_loss_usd,
                        "entries_blocked": not harvest["complete"], "trailing_changes": []}
            if self.basket_harvest_enabled and owned and floating >= self.basket_profit_target_usd:
                harvest = self._harvest_basket(
                    positions, candidates, "INDEPENDENT_GLOBAL_FLOAT_TARGET_REACHED"
                )
                return {"mode": "DEMO_MANAGEMENT_ONLY", "basket_harvest": harvest,
                        "basket_floating_pnl": round(floating, 2),
                        "entries_blocked": not harvest["complete"], "trailing_changes": []}
            trailing_changes = self._manage_trailing_stops(positions, candidates)
            return {"mode": "DEMO_MANAGEMENT_ONLY", "basket_floating_pnl": round(floating, 2),
                    "owned_positions": len(owned), "entries_blocked": False,
                    "trailing_changes": trailing_changes}

    def process(
        self, candidates: list[dict[str, Any]], *, allow_entries: bool = True
    ) -> dict[str, Any]:
        with self._execution_lock:
            return self._process_locked(candidates, allow_entries=allow_entries)

    def _process_locked(
        self, candidates: list[dict[str, Any]], *, allow_entries: bool = True
    ) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Execution blocked: account is not DEMO.")
        positions = self.adapter.positions()
        owned = self._owned_positions(positions)
        if self.basket_harvest_enabled and self._harvest_pending:
            harvest = self._harvest_basket(positions, candidates, "RETRY_PENDING_HARVEST")
            if not harvest["complete"]:
                return {"mode": "DEMO_AUTO", "submitted": 0, "orders": [],
                        "blocked": [{"symbol": "ACCOUNT", "reason": "BASKET_HARVEST_PENDING"}],
                        "open_positions": len(positions), "basket_harvest": harvest}
            positions = self.adapter.positions()
            # A recovered harvest ends this cycle; do not resume entries immediately.
            return {
                "mode": "DEMO_AUTO",
                "submitted": 0,
                "orders": [],
                "blocked": [],
                "open_positions": len(positions),
                "basket_harvest": harvest,
                "basket_floating_pnl": round(self._basket_float(positions), 2),
                "entries_blocked": False,
            }
        elif (
            self.basket_harvest_enabled
            and owned
            and self._basket_float(positions) <= -self.max_basket_loss_usd
        ):
            harvest = self._harvest_basket(
                positions, candidates, "GLOBAL_FLOAT_LOSS_LIMIT_REACHED"
            )
            return {"mode": "DEMO_AUTO", "submitted": 0, "orders": [],
                    "blocked": [] if harvest["complete"] else [
                        {"symbol": "ACCOUNT", "reason": "BASKET_HARVEST_PENDING"}],
                    "open_positions": len(self.adapter.positions()), "basket_harvest": harvest,
                    "basket_floating_pnl": round(self._basket_float(positions), 2),
                    "loss_limit_usd": self.max_basket_loss_usd}
        elif (
            self.basket_harvest_enabled
            and owned
            and self._basket_float(positions) >= self.basket_profit_target_usd
        ):
            harvest = self._harvest_basket(positions, candidates, "GLOBAL_FLOAT_TARGET_REACHED")
            return {"mode": "DEMO_AUTO", "submitted": 0, "orders": [],
                    "blocked": [] if harvest["complete"] else [
                        {"symbol": "ACCOUNT", "reason": "BASKET_HARVEST_PENDING"}],
                    "open_positions": len(self.adapter.positions()), "basket_harvest": harvest}

        trailing_changes = self._manage_trailing_stops(positions, candidates)
        if any(item["success"] for item in trailing_changes):
            positions = self.adapter.positions()
        if not allow_entries:
            return {"mode": "DEMO_AUTO", "submitted": 0, "orders": [],
                    "blocked": [{"symbol": "ACCOUNT", "reason": "ENTRIES_PAUSED"}],
                    "open_positions": len(positions), "trailing_enabled": self.trailing_enabled,
                    "trailing_changes": trailing_changes,
                    "basket_floating_pnl": round(self._basket_float(positions), 2)}
        pending_orders = self.adapter.pending_orders()
        if pending_orders:
            return {"mode": "DEMO_AUTO", "submitted": 0,
                    "blocked": [{
                        "symbol": "ACCOUNT",
                        "reason": "PENDING_ORDERS_PRESENT_UNASSESSED",
                    }],
                    "open_positions": len(positions), "pending_orders": len(pending_orders),
                    "open_risk": None}
        total_open_risk = 0.0
        unverified_risk_tickets: list[int] = []
        for position in positions:
            try:
                position_risk = self._position_risk(position)
            except Exception:
                position_risk = None
            if position_risk is None or not isfinite(position_risk):
                unverified_risk_tickets.append(int(position.get("ticket") or 0))
            else:
                total_open_risk += position_risk
        report: dict[str, Any] = {
            "mode": "DEMO_AUTO", "submitted": 0, "blocked": [], "orders": [],
            "open_positions": len(positions),
            "open_risk": None if unverified_risk_tickets else round(total_open_risk, 2),
            "max_total_open_risk": self.max_total_open_risk,
            "trailing_enabled": self.trailing_enabled, "trailing_changes": trailing_changes,
            "basket_harvest_enabled": self.basket_harvest_enabled,
            "basket_profit_target": self.basket_profit_target_usd,
            "basket_floating_pnl": round(self._basket_float(positions), 2),
        }
        if unverified_risk_tickets:
            report["blocked"].append({
                "symbol": "ACCOUNT",
                "reason": "OPEN_POSITION_STOP_RISK_UNVERIFIABLE",
                "tickets": unverified_risk_tickets,
            })
            report["open_risk_after_cycle"] = None
            return report
        if total_open_risk > self.max_total_open_risk:
            report["blocked"].append({
                "symbol": "ACCOUNT",
                "reason": "MAX_TOTAL_OPEN_RISK_EXCEEDED",
                "open_risk": round(total_open_risk, 2),
                "max_total_open_risk": self.max_total_open_risk,
            })
            report["open_risk_after_cycle"] = round(total_open_risk, 2)
            return report
        for candidate in candidates:
            symbol = str(candidate.get("symbol", ""))
            if not candidate.get("setup"):
                continue
            signal_time = int(candidate.get("signal_bar_time") or 0)
            if not symbol or signal_time <= 0:
                report["blocked"].append({"symbol": symbol, "reason": "INVALID_SIGNAL"})
                continue
            if signal_time <= self._harvest_bar_floor.get(symbol, 0):
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "POST_HARVEST_REQUIRES_FRESH_M1_BAR",
                })
                continue
            if self._last_signal_bar.get(symbol) == signal_time:
                continue
            # Preserve quote/trigger evidence whenever a candidate is blocked.
            # These diagnostics do not relax any execution guard.
            diagnostics: dict[str, Any] = {
                "signal_bar_time": signal_time,
                "direction": candidate.get("direction"),
                "trigger_price": candidate.get("trigger_price"),
                "signal_reference_price": candidate.get("entry_price"),
            }
            try:
                direction = str(candidate["direction"]).strip().upper()
                if direction not in {"BUY", "SELL"}:
                    raise ValueError("INVALID_DIRECTION")
                info = self.adapter.symbol_info(symbol)
                asset_class = classify_tradable_symbol(symbol, info)
                if asset_class is None:
                    raise ValueError("ASSET_NOT_IN_APPROVED_UNIVERSE")
                if not direction_permitted(asset_class, direction):
                    raise ValueError("DIRECTION_NOT_PERMITTED_FOR_ASSET")
                opposing_positions = [
                    position for position in owned
                    if str(position.get("symbol")) == symbol
                    and str(position.get("type") or "").upper() != direction
                ]
                if opposing_positions:
                    raise ValueError("OPPOSITE_DIRECTION_POSITION_EXISTS")
                # Each completed M1 signal bar is a distinct setup. Count only
                # KVR positions tagged with this exact setup identifier.
                setup_comment = f"KVR1-{signal_time}"
                setup_positions = [
                    position for position in owned
                    if str(position.get("symbol")) == symbol
                    and str(position.get("comment") or "") == setup_comment
                ]
                remaining_setup_slots = self.positions_per_setup - len(setup_positions)
                if remaining_setup_slots <= 0:
                    raise ValueError("SETUP_POSITION_LIMIT_REACHED")
                if setup_positions:
                    # Resume an interrupted initial batch for this exact M1 bar.
                    batch_size = remaining_setup_slots
                else:
                    symbol_positions = [
                        position for position in owned
                        if str(position.get("symbol")) == symbol
                    ]
                    # Initial entry is a three-position batch. Every later
                    # same-direction M1 pyramid signal adds exactly one position.
                    batch_size = 1 if symbol_positions else remaining_setup_slots
                trigger = float(candidate.get("trigger_price") or 0.0)
                live_tick = self.adapter.tick(symbol)
                if not live_tick:
                    raise ValueError("LIVE_TICK_UNAVAILABLE")
                tick_time_msc = int(live_tick.get("time_msc", 0))
                local_now_msc = int(time.time() * 1000)
                tick_age = (
                    (local_now_msc - tick_time_msc) / 1000.0
                    if tick_time_msc else float("inf")
                )
                diagnostics.update({
                    "quote_time_msc": tick_time_msc or None,
                    "local_check_time_msc": local_now_msc,
                    "tick_age_seconds": (
                        round(tick_age, 3) if tick_time_msc else None
                    ),
                    "quote_bid": live_tick.get("bid"),
                    "quote_ask": live_tick.get("ask"),
                    "quote_last": live_tick.get("last"),
                    "quote_age_limit_seconds": 120,
                })
                if tick_age > 120 or tick_age < -5:
                    raise ValueError("STALE_LIVE_TICK")
                ask, bid = float(live_tick["ask"]), float(live_tick["bid"])
                atr_value = float(candidate.get("atr") or 0.0)
                diagnostics.update({
                    "quote_spread": round(ask - bid, 10),
                    "atr": atr_value,
                })
                if bid <= 0 or ask <= bid or atr_value <= 0:
                    raise ValueError("INVALID_LIVE_QUOTE_OR_ATR")
                entry = ask if direction == "BUY" else bid
                trigger_distance = (
                    entry - trigger if direction == "BUY" else trigger - entry
                )
                diagnostics.update({
                    "execution_entry_quote": entry,
                    "breakout_trigger_distance": round(trigger_distance, 10),
                    "breakout_trigger_active": trigger_distance > 0,
                })
                # A positive trigger is retained for legacy breakout candidates.
                # EMA-touch candidates intentionally have no breakout trigger.
                if trigger > 0 and (
                    (direction == "BUY" and entry <= trigger)
                    or (direction == "SELL" and entry >= trigger)
                ):
                    raise ValueError("BREAKOUT_NO_LONGER_ACTIVE")
                # Structural SL/TP are calculated from confirmed closed M1 swings.
                # Fail closed if the levels are missing or invalid at the live quote.
                stop = float(candidate.get("stop_loss") or 0.0)
                target = float(candidate.get("take_profit") or 0.0)
                if direction == "BUY" and not (0 < stop < entry < target):
                    raise ValueError("INVALID_BUY_MARKET_STRUCTURE_SL_TP")
                if direction == "SELL" and not (0 < target < entry < stop):
                    raise ValueError("INVALID_SELL_MARKET_STRUCTURE_SL_TP")
                if not info or not info.get("visible") or not info.get("trade_allowed"):
                    raise ValueError("SYMBOL_NOT_TRADABLE")
                volume = float(info["volume_min"])
                step = float(info["volume_step"])
                maximum = float(info["volume_max"])
                if step <= 0 or volume <= 0 or maximum < volume:
                    raise ValueError("INVALID_BROKER_VOLUME_SPECIFICATION")
                # Apply the dashboard-selected lot size when supplied; otherwise
                # retain broker minimum. Enforce this symbol's volume grid.
                chosen = volume if self.selected_lot_size is None else self.selected_lot_size
                if not isfinite(chosen) or chosen < volume - 1e-9 or chosen > maximum + 1e-9:
                    raise ValueError(
                        f"SELECTED_LOT_OUTSIDE_BROKER_RANGE: selected={chosen:g}, "
                        f"minimum={volume:g}, maximum={maximum:g}"
                    )
                step_units = (chosen - volume) / step
                if abs(step_units - round(step_units)) > 1e-7:
                    raise ValueError(
                        f"SELECTED_LOT_NOT_ON_BROKER_STEP: selected={chosen:g}, "
                        f"minimum={volume:g}, step={step:g}"
                    )
                stop_pnl = self.adapter.calculate_profit(
                    direction, symbol, chosen, entry, stop,
                )
                if stop_pnl is None:
                    raise ValueError("NEW_POSITION_STOP_RISK_UNVERIFIABLE")
                stop_pnl_value = float(stop_pnl)
                if not isfinite(stop_pnl_value) or stop_pnl_value >= 0:
                    raise ValueError("NEW_POSITION_STOP_RISK_UNVERIFIABLE")
                per_position_risk = -stop_pnl_value
                if per_position_risk > self.risk_per_trade + 1e-9:
                    raise ValueError("RISK_PER_TRADE_EXCEEDED")
                batch_risk = per_position_risk * batch_size
                diagnostics.update({
                    "estimated_stop_risk_per_position": round(per_position_risk, 4),
                    "estimated_batch_stop_risk": round(batch_risk, 4),
                    "open_stop_risk_before": round(total_open_risk, 4),
                    "max_total_open_risk": self.max_total_open_risk,
                })
                if total_open_risk + batch_risk > self.max_total_open_risk + 1e-9:
                    raise ValueError("MAX_TOTAL_OPEN_RISK_EXCEEDED")

                # Preflight the entire batch before submitting its first order.
                # A broker-side quote can still change between submissions; if that
                # happens after order one is accepted, retain and report that
                # protected position and latch this signal against duplicate retry.
                batch_submitted = 0
                for batch_index in range(batch_size):
                    result = self.adapter.submit_market_order(
                        symbol=symbol, direction=direction, volume=chosen, stop_loss=stop,
                        take_profit=target, magic=self.magic,
                        max_risk=0.0,
                        comment=setup_comment,
                    )
                    if not result.get("success"):
                        reason = str(result.get("error", "ORDER_REJECTED"))
                        if batch_submitted:
                            partial = {
                                "symbol": symbol,
                                "reason": "PARTIAL_SETUP_BATCH",
                                "accepted_orders": batch_submitted,
                                "required_orders": batch_size,
                                "failed_order": batch_index + 1,
                                "broker_error": reason,
                                "signal_bar_time": signal_time,
                            }
                            report["blocked"].append(partial)
                            self._journal("PARTIAL_SETUP_BATCH", **partial)
                            # Do not retry this same signal on the next scan.
                            self._last_signal_bar[symbol] = signal_time
                            break
                        raise ValueError(reason)

                    batch_submitted += 1
                    self._last_signal_bar[symbol] = signal_time
                    report["submitted"] += 1
                    filled_volume = float(result.get("filled_volume") or chosen)
                    if not isfinite(filled_volume) or filled_volume <= 0:
                        filled_volume = chosen
                    filled_volume = min(chosen, filled_volume)
                    filled_risk = per_position_risk * (filled_volume / chosen)
                    total_open_risk += filled_risk
                    campaign_id = f"KVR-{symbol}-{direction}-{signal_time}"
                    order_record = {
                        "campaign_id": campaign_id,
                        "signal_bar_time": signal_time,
                        "symbol": symbol,
                        "direction": direction,
                        "requested_volume": chosen,
                        "volume": chosen,
                        "signal_reference_price": float(candidate.get("entry_price") or entry),
                        "signal_stop_loss": stop,
                        "signal_take_profit": target,
                        "signal_trigger_price": float(candidate.get("trigger_price") or 0.0),
                        "signal_atr": float(candidate.get("atr") or 0.0),
                        "signal_score": float(candidate.get("score") or 0.0),
                        "signal_regime": str(candidate.get("regime") or ""),
                        "signal_spread": float(candidate.get("spread") or 0.0),
                        "signal_spread_atr_fraction": float(
                            candidate.get("spread_atr_fraction") or 0.0
                        ),
                        "estimated_stop_risk": round(filled_risk, 4),
                        "ticket": result.get("ticket"),
                        "partial_fill": bool(result.get("partial_fill")),
                        "filled_volume": result.get("filled_volume"),
                        "fill_price": result.get("fill_price"),
                        "broker_retcode": result.get("retcode"),
                        "broker_comment": result.get("comment"),
                        "setup_batch_position": batch_index + 1,
                        "setup_batch_size": batch_size,
                    }
                    report["orders"].append(order_record)
                    self._journal("ORDER_SUBMITTED", **order_record)
            except Exception as exc:
                blocked = {"symbol": symbol, "reason": str(exc), **diagnostics}
                report["blocked"].append(blocked)
                self._journal("ORDER_BLOCKED", **blocked)
        report["open_risk_after_cycle"] = round(total_open_risk, 2)
        return report
