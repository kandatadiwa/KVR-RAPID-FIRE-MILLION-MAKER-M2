from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any


@dataclass
class _PreviousPrice:
    mid: float
    ema_values: dict[str, float]


class EMATouchMonitor:
    """Observe live quote interaction with closed-bar EMA reference levels.

    This is market telemetry only: it does not create or authorize an order.
    The scanner calls it once per scan cycle using the latest broker tick.
    """

    PERIODS = ("ema9", "ema21", "ema50")

    def __init__(self, *, proximity_atr_fraction: float = 0.15,
                 touch_atr_fraction: float = 0.03) -> None:
        if not 0 < touch_atr_fraction <= proximity_atr_fraction:
            raise ValueError("EMA touch tolerance must be positive and <= proximity")
        self.proximity_atr_fraction = proximity_atr_fraction
        self.touch_atr_fraction = touch_atr_fraction
        self._previous: dict[str, _PreviousPrice] = {}

    def update(
        self, symbol: str, tick: dict[str, Any], ema_values: dict[str, float],
        atr_value: float, tick_size: float,
    ) -> list[dict[str, Any]]:
        bid, ask = float(tick.get("bid") or 0), float(tick.get("ask") or 0)
        if (not symbol or not isfinite(bid) or not isfinite(ask) or bid <= 0
                or ask <= bid or not isfinite(atr_value) or atr_value <= 0
                or not isfinite(tick_size) or tick_size <= 0):
            return []
        mid = (bid + ask) / 2.0
        tolerance = max(2.0 * tick_size, atr_value * self.touch_atr_fraction)
        proximity = max(tolerance, atr_value * self.proximity_atr_fraction)
        previous = self._previous.get(symbol)
        observations: list[dict[str, Any]] = []
        for period in self.PERIODS:
            level = float(ema_values.get(period, 0.0))
            if not isfinite(level) or level <= 0:
                continue
            distance = mid - level
            absolute_distance = abs(distance)
            previous_level = previous.ema_values.get(period) if previous else None
            crossed_up = (
                previous is not None and previous.mid <= float(previous_level)
                and mid > level
            ) if previous_level is not None else False
            crossed_down = (
                previous is not None and previous.mid >= float(previous_level)
                and mid < level
            ) if previous_level is not None else False
            spread_touches = bid <= level + tolerance and ask >= level - tolerance
            if crossed_up:
                event = "CROSS_UP"
            elif crossed_down:
                event = "CROSS_DOWN"
            elif absolute_distance <= tolerance or spread_touches:
                event = "TOUCH"
            elif absolute_distance <= proximity:
                event = "APPROACH"
            else:
                event = "CLEAR"
            observations.append({
                "ema": period.upper(),
                "level": level,
                "price_mid": mid,
                "distance": distance,
                "distance_atr": distance / atr_value,
                "event": event,
                "side": "ABOVE" if distance > 0 else "BELOW" if distance < 0 else "AT",
                "touch_tolerance": tolerance,
            })
        self._previous[symbol] = _PreviousPrice(mid, {
            key: float(ema_values[key]) for key in self.PERIODS
            if key in ema_values and isfinite(float(ema_values[key]))
        })
        return observations
