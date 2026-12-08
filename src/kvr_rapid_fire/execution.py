from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from kvr_rapid_fire.basket_harvest import PerSymbolBasketHarvester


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
    ) -> None:
        if risk_per_trade <= 0 or max_total_open_risk <= 0 or max_positions_per_asset < 1:
            raise ValueError("Execution risk limits must be positive.")
        self.adapter = adapter
        self.risk_per_trade = risk_per_trade
        self.max_total_open_risk = max_total_open_risk
        self.max_positions_per_asset = max_positions_per_asset
        self.max_spread_atr_fraction = max_spread_atr_fraction
        self.magic = magic
        self._last_signal_bar: dict[str, int] = {}
        self.basket_harvester = PerSymbolBasketHarvester(target_usd=2.0)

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
        basket_report = self.basket_harvester.process(self.adapter)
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
                "basket_harvesting": basket_report,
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
                    "basket_harvesting": basket_report,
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
            "basket_harvesting": basket_report,
        }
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
            signal_time = int(candidate.get("signal_bar_time") or 0)
            if not symbol or signal_time <= 0:
                report["blocked"].append({"symbol": symbol, "reason": "INVALID_SIGNAL"})
                continue
            if self._last_signal_bar.get(symbol) == signal_time:
                continue
            direction = str(candidate.get("direction", ""))
            upper_symbol = symbol.upper()
            if upper_symbol.startswith("BOOM") and direction != "BUY":
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "BOOM_BUY_ONLY_DIRECTION_RESTRICTION",
                })
                continue
            if upper_symbol.startswith("CRASH") and direction != "SELL":
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "CRASH_SELL_ONLY_DIRECTION_RESTRICTION",
                })
                continue
            existing_directions = directions_by_symbol.get(symbol, set())
            if len(existing_directions) > 1 or (
                existing_directions and direction not in existing_directions
            ):
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "OPPOSITE_DIRECTION_POSITION_ALREADY_OPEN",
                })
                continue
            if positions_by_symbol.get(symbol, 0) >= self.max_positions_per_asset:
                report["blocked"].append({
                    "symbol": symbol,
                    "reason": "MAX_POSITIONS_PER_ASSET_REACHED",
                })
                continue

            try:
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
                self.basket_harvester.record_entry_context(symbol, {
                    "entry_time": datetime.now(UTC).isoformat(),
                    "signal_bar_time": signal_time,
                    "direction": direction,
                    "entry_price": entry,
                    "trigger_price": trigger,
                    "stop_loss": stop,
                    "take_profit": target,
                    "volume": chosen,
                    "estimated_stop_risk_usd": round(new_risk, 4),
                    "atr": atr_value,
                    "ema9": candidate.get("ema9"),
                    "ema21": candidate.get("ema21"),
                    "ema50": candidate.get("ema50"),
                    "entry_vs_ema9_atr": (
                        (entry - float(candidate["ema9"])) / atr_value
                        if candidate.get("ema9") is not None else None
                    ),
                    "entry_vs_ema21_atr": (
                        (entry - float(candidate["ema21"])) / atr_value
                        if candidate.get("ema21") is not None else None
                    ),
                    "entry_vs_ema50_atr": (
                        (entry - float(candidate["ema50"])) / atr_value
                        if candidate.get("ema50") is not None else None
                    ),
                    "spread": candidate.get("spread"),
                    "spread_atr_fraction": candidate.get("spread_atr_fraction"),
                    "score": candidate.get("score"),
                    "regime": candidate.get("regime"),
                })
                report["submitted"] += 1
                positions_by_symbol[symbol] = positions_by_symbol.get(symbol, 0) + 1
                directions_by_symbol.setdefault(symbol, set()).add(direction)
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
