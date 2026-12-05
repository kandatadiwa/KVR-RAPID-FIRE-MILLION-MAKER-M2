from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import isfinite
from statistics import fmean, median
from typing import Any


@dataclass(frozen=True)
class _QuotePoint:
    time_msc: int
    midpoint: float
    spread: float


class TickDynamicsMonitor:
    """Describe short-horizon quote movement without inferring aggressor-side flow."""

    def __init__(self, *, lookback_seconds: int = 30, max_samples: int = 2000) -> None:
        if lookback_seconds < 2 or max_samples < 3:
            raise ValueError("Tick-dynamics window and sample cap are too small")
        self.lookback_seconds = lookback_seconds
        self.max_samples = max_samples
        self._points: dict[str, deque[_QuotePoint]] = {}
        self._latest: dict[str, dict[str, Any]] = {}

    def update(self, symbol: str, tick: dict[str, Any]) -> dict[str, Any] | None:
        try:
            time_msc = int(tick.get("time_msc") or 0)
            bid = float(tick.get("bid") or 0.0)
            ask = float(tick.get("ask") or 0.0)
        except (TypeError, ValueError, OverflowError):
            return self._latest.get(symbol)
        if (
            not symbol or time_msc <= 0 or not isfinite(bid) or not isfinite(ask)
            or bid <= 0 or ask <= bid
        ):
            return self._latest.get(symbol)

        point = _QuotePoint(time_msc, (bid + ask) / 2.0, ask - bid)
        points = self._points.setdefault(symbol, deque())
        if points and point.time_msc < points[-1].time_msc:
            return self._latest.get(symbol)
        if points and point.time_msc == points[-1].time_msc:
            if point.midpoint == points[-1].midpoint and point.spread == points[-1].spread:
                return self._latest.get(symbol)
        points.append(point)

        cutoff = time_msc - self.lookback_seconds * 1000
        while len(points) > 1 and points[0].time_msc < cutoff:
            points.popleft()
        while len(points) > self.max_samples:
            points.popleft()

        first, last = points[0], points[-1]
        elapsed = max(0.0, (last.time_msc - first.time_msc) / 1000.0)
        moves_bps: list[float] = []
        velocities: list[tuple[float, float]] = []
        for previous, current in zip(points, list(points)[1:], strict=False):
            if previous.midpoint <= 0:
                continue
            move = (current.midpoint - previous.midpoint) / previous.midpoint * 10_000.0
            moves_bps.append(move)
            delta = (current.time_msc - previous.time_msc) / 1000.0
            if delta > 0:
                midpoint_time = (previous.time_msc + current.time_msc) / 2000.0
                velocities.append((midpoint_time, move / delta))

        price_change_bps = (
            (last.midpoint - first.midpoint) / first.midpoint * 10_000.0
            if first.midpoint > 0 else 0.0
        )
        mid_high = max(point.midpoint for point in points)
        mid_low = min(point.midpoint for point in points)
        mid_range_bps = (
            (mid_high - mid_low) / first.midpoint * 10_000.0
            if first.midpoint > 0 else 0.0
        )
        tick_rate = (len(points) - 1) / elapsed if elapsed > 0 else 0.0
        velocity = velocities[-1][1] if velocities else None
        acceleration = None
        if len(velocities) >= 2:
            previous_velocity, current_velocity = velocities[-2], velocities[-1]
            delta_midpoint_time = current_velocity[0] - previous_velocity[0]
            if delta_midpoint_time > 0:
                acceleration = (
                    current_velocity[1] - previous_velocity[1]
                ) / delta_midpoint_time

        spreads = [point.spread for point in points]
        median_spread = median(spreads)
        spread_ratio = last.spread / median_spread if median_spread > 0 else None
        direction = (
            "UP" if price_change_bps > 0 else "DOWN" if price_change_bps < 0 else "FLAT"
        )
        result = {
            "status": "READY" if len(points) >= 3 and elapsed >= 1.0 else "WARMING_UP",
            "sample_count": len(points),
            "window_seconds": elapsed,
            "lookback_seconds": self.lookback_seconds,
            "quote_direction": direction,
            "price_change_bps": price_change_bps,
            "mid_range_bps": mid_range_bps,
            "mean_absolute_tick_move_bps": fmean(abs(value) for value in moves_bps)
            if moves_bps else 0.0,
            "max_absolute_tick_move_bps": max((abs(value) for value in moves_bps), default=0.0),
            "tick_rate_per_second": tick_rate,
            "mid_velocity_bps_per_second": velocity,
            "mid_acceleration_bps_per_second2": acceleration,
            "current_spread": last.spread,
            "median_spread": median_spread,
            "spread_expansion_ratio": spread_ratio,
            "last_tick_time_msc": last.time_msc,
            "measurement": "QUOTE_MIDPOINT_DYNAMICS_NOT_AGGRESSOR_SIDE_ORDER_FLOW",
        }
        self._latest[symbol] = result
        return result

    def snapshot(self, symbol: str) -> dict[str, Any] | None:
        """Return the latest cached per-symbol quote-dynamics summary."""
        latest = self._latest.get(symbol)
        return dict(latest) if latest is not None else None
