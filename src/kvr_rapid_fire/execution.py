from __future__ import annotations

import time
from typing import Any


class DemoExecutionEngine:
    """DEMO-only, account-risk-capped market execution for qualified M1 setups."""

    def __init__(
        self,
        adapter: Any,
        *,
        risk_per_trade: float = 1.0,
        max_total_open_risk: float = 3.0,
        max_positions: int = 3,
        magic: int = 26112901,
    ) -> None:
        if risk_per_trade <= 0 or max_total_open_risk <= 0 or max_positions < 1:
            raise ValueError("Execution risk limits must be positive.")
        self.adapter = adapter
        self.risk_per_trade = risk_per_trade
        self.max_total_open_risk = max_total_open_risk
        self.max_positions = max_positions
        self.magic = magic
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

    def process(self, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Execution blocked: account is not DEMO.")
        positions = self.adapter.positions()
        open_risks: list[float] = []
        for position in positions:
            risk = self._position_risk(position)
            if risk is None:
                return {
                    "mode": "DEMO_AUTO",
                    "submitted": 0,
                    "blocked": [{"symbol": position["symbol"],
                                 "reason": "OPEN_POSITION_HAS_NO_VERIFIABLE_STOP"}],
                    "open_positions": len(positions),
                    "open_risk": None,
                }
            open_risks.append(risk)
        total_open_risk = sum(open_risks)
        report: dict[str, Any] = {
            "mode": "DEMO_AUTO", "submitted": 0, "blocked": [], "orders": [],
            "open_positions": len(positions), "open_risk": round(total_open_risk, 2),
        }
        occupied = {item["symbol"] for item in positions}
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
            if symbol in occupied:
                report["blocked"].append({"symbol": symbol, "reason": "POSITION_ALREADY_OPEN"})
                continue
            if len(positions) + report["submitted"] >= self.max_positions:
                report["blocked"].append({"symbol": symbol, "reason": "MAX_POSITIONS_REACHED"})
                continue
            direction = str(candidate["direction"])
            stop = float(candidate["stop_loss"])
            live_tick = self.adapter.tick(symbol)
            if not live_tick:
                report["blocked"].append({"symbol": symbol, "reason": "LIVE_TICK_UNAVAILABLE"})
                continue
            tick_time_msc = int(live_tick.get("time_msc", 0))
            tick_age = time.time() - tick_time_msc / 1000.0 if tick_time_msc else float("inf")
            if tick_age > 120 or tick_age < -5:
                report["blocked"].append({"symbol": symbol, "reason": "STALE_LIVE_TICK"})
                continue
            entry = float(live_tick["ask"] if direction == "BUY" else live_tick["bid"])
            trigger = float(candidate.get("trigger_price") or 0.0)
            if (direction == "BUY" and entry <= trigger) or (
                direction == "SELL" and entry >= trigger
            ):
                report["blocked"].append({"symbol": symbol, "reason": "BREAKOUT_NO_LONGER_ACTIVE"})
                continue
            risk_distance = entry - stop if direction == "BUY" else stop - entry
            if risk_distance <= 0:
                report["blocked"].append({
                    "symbol": symbol, "reason": "PRICE_ALREADY_INVALIDATED_STOP"
                })
                continue
            target = (
                entry + 2.0 * risk_distance
                if direction == "BUY"
                else entry - 2.0 * risk_distance
            )
            if direction not in {"BUY", "SELL"} or (
                direction == "BUY" and not (0 < stop < entry < target)
            ) or (direction == "SELL" and not (0 < target < entry < stop)):
                report["blocked"].append({"symbol": symbol, "reason": "INVALID_ORDER_GEOMETRY"})
                continue
            info = self.adapter.symbol_info(symbol)
            if not info or not info.get("visible") or not info.get("trade_allowed"):
                report["blocked"].append({"symbol": symbol, "reason": "SYMBOL_NOT_TRADABLE"})
                continue
            volume = float(info["volume_min"])
            step = float(info["volume_step"])
            maximum = float(info["volume_max"])
            chosen: float | None = None
            while volume <= maximum + step * 1e-8:
                loss = self.adapter.calculate_profit(direction, symbol, volume, entry, stop)
                if loss is None:
                    break
                risk = max(0.0, -float(loss))
                if risk > self.risk_per_trade:
                    break
                chosen = volume
                volume = round(volume + step, 8)
            if chosen is None:
                report["blocked"].append({
                    "symbol": symbol, "reason": "BROKER_MINIMUM_VOLUME_EXCEEDS_PER_TRADE_RISK",
                })
                continue
            estimated = self.adapter.calculate_profit(direction, symbol, chosen, entry, stop)
            new_risk = max(0.0, -float(estimated))
            if total_open_risk + new_risk > self.max_total_open_risk:
                report["blocked"].append({"symbol": symbol, "reason": "ACCOUNT_RISK_CAP_REACHED"})
                continue
            result = self.adapter.submit_market_order(
                symbol=symbol, direction=direction, volume=chosen,
                stop_loss=stop, take_profit=target, magic=self.magic,
            )
            self._last_signal_bar[symbol] = signal_time
            if result.get("success"):
                report["submitted"] += 1
                occupied.add(symbol)
                total_open_risk += new_risk
                report["orders"].append({
                    "symbol": symbol, "direction": direction, "volume": chosen,
                    "estimated_stop_risk": round(new_risk, 2),
                    "ticket": result.get("ticket"),
                })
            else:
                report["blocked"].append({
                    "symbol": symbol, "reason": result.get("error", "ORDER_REJECTED"),
                })
        report["open_risk_after_cycle"] = round(total_open_risk, 2)
        return report
