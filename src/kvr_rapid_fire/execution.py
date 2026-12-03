from __future__ import annotations

import time
from typing import Any


class DemoExecutionEngine:
    """DEMO-only, account-risk-capped market execution for qualified M1 setups."""

    def __init__(
        self,
        adapter: Any,
        *,
        risk_per_trade: float = 4.0,
        max_total_open_risk: float = 15.0,
        max_positions_per_asset: int = 3,
        max_spread_atr_fraction: float = 0.15,
        magic: int = 26112901,
        trailing_enabled: bool = False,
        trailing_activation_r: float = 1.0,
        trailing_atr_multiple: float = 1.5,
    ) -> None:
        if risk_per_trade <= 0 or max_total_open_risk <= 0 or max_positions_per_asset < 1:
            raise ValueError("Execution risk limits must be positive.")
        self.adapter = adapter
        self.risk_per_trade = risk_per_trade
        self.max_total_open_risk = max_total_open_risk
        self.max_positions_per_asset = max_positions_per_asset
        self.max_spread_atr_fraction = max_spread_atr_fraction
        if trailing_activation_r <= 0 or trailing_atr_multiple <= 0:
            raise ValueError("Trailing parameters must be positive.")
        self.magic = magic
        self.trailing_enabled = trailing_enabled
        self.trailing_activation_r = trailing_activation_r
        self.trailing_atr_multiple = trailing_atr_multiple
        self._last_signal_bar: dict[str, int] = {}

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


    def _manage_trailing_stops(
        self, positions: list[dict[str, Any]], candidates: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not self.trailing_enabled:
            return []
        atr_by_symbol = {
            str(item.get("symbol")): float(item.get("atr") or 0.0)
            for item in candidates
            if item.get("symbol") and float(item.get("atr") or 0.0) > 0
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
                "direction": direction, "old_stop": old_stop,
                "proposed_stop": proposed, "success": bool(result.get("success")),
                "error": result.get("error"),
            })
        return changes

    def process(self, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Execution blocked: account is not DEMO.")
        positions = self.adapter.positions()
        trailing_changes = self._manage_trailing_stops(positions, candidates)
        if any(item["success"] for item in trailing_changes):
            positions = self.adapter.positions()
        pending_orders = self.adapter.pending_orders()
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
        report: dict[str, Any] = {
            "mode": "DEMO_AUTO",
            "submitted": 0,
            "blocked": [],
            "orders": [],
            "open_positions": len(positions),
            "open_risk": round(total_open_risk, 2),
            "trailing_enabled": self.trailing_enabled,
            "trailing_changes": trailing_changes,
        }
        positions_by_symbol: dict[str, int] = {}
        for position in positions:
            symbol = str(position["symbol"])
            positions_by_symbol[symbol] = positions_by_symbol.get(symbol, 0) + 1
        for candidate in candidates:
            symbol = str(candidate.get("symbol", ""))
            if not candidate.get("setup"):
                continue
            signal_time = int(candidate.get("signal_bar_time") or 0)
            if not symbol or signal_time <= 0:
                report["blocked"].append({"symbol": symbol, "reason": "INVALID_SIGNAL"})
                continue
            if self._last_signal_bar.get(symbol) == signal_time:
                continue
            if positions_by_symbol.get(symbol, 0) >= self.max_positions_per_asset:
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "MAX_POSITIONS_PER_ASSET_REACHED",
                })
                continue

            try:
                direction = str(candidate["direction"])
                if direction not in {"BUY", "SELL"}:
                    raise ValueError("INVALID_DIRECTION")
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
                if total_open_risk + new_risk > self.max_total_open_risk:
                    raise ValueError("ACCOUNT_RISK_CAP_REACHED")

                result = self.adapter.submit_market_order(
                    symbol=symbol,
                    direction=direction,
                    volume=chosen,
                    stop_loss=stop,
                    take_profit=target,
                    magic=self.magic,
                    max_risk=min(
                        self.risk_per_trade,
                        self.max_total_open_risk - total_open_risk,
                    ),
                )
                self._last_signal_bar[symbol] = signal_time
                if not result.get("success"):
                    raise ValueError(result.get("error", "ORDER_REJECTED"))
                report["submitted"] += 1
                positions_by_symbol[symbol] = positions_by_symbol.get(symbol, 0) + 1
                total_open_risk += new_risk
                report["orders"].append({
                    "symbol": symbol,
                    "direction": direction,
                    "volume": chosen,
                    "estimated_stop_risk": round(new_risk, 2),
                    "ticket": result.get("ticket"),
                })
            except Exception as exc:
                report["blocked"].append({"symbol": symbol, "reason": str(exc)})

        report["open_risk_after_cycle"] = round(total_open_risk, 2)
        return report
