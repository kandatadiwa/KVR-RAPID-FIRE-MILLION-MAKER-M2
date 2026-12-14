"""Research-only LSRC signal generator; isolated from all execution modules."""
from __future__ import annotations

from math import isfinite
from typing import Any

VARIANTS = ("C1_SIMPLE_RECLAIM", "C2_RECLAIM_MICRO_BREAK")


def _validate_bars(bars: list[dict[str, Any]]) -> None:
    previous_time = 0
    for bar in bars:
        try:
            timestamp = int(bar["time"])
            opening, high, low, close = (
                float(bar[key]) for key in ("open", "high", "low", "close")
            )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("bars require numeric time/open/high/low/close fields") from exc
        if timestamp <= previous_time:
            raise ValueError("bars must have strictly increasing positive timestamps")
        if any(not isfinite(value) or value <= 0 for value in (opening, high, low, close)):
            raise ValueError("OHLC values must be finite and positive")
        if high < max(opening, close) or low > min(opening, close) or high < low:
            raise ValueError("invalid OHLC candle geometry")
        previous_time = timestamp


def generate_lsrc_signals(
    bars: list[dict[str, Any]],
    *,
    swing_left: int = 2,
    swing_right: int = 2,
    swing_lookback: int = 50,
    sweep_buffer: float = 0.0,
) -> dict[str, list[dict[str, Any]]]:
    """Emit C1 reclaim and C2 next-bar micro-break events using closed candles only.

    A pivot is usable only after swing_right later bars have closed. Signal time
    is the completed confirmation bar; any backtest fill must occur no earlier
    than the following bar. This function never executes or manages orders.
    """
    if swing_left < 1 or swing_right < 1 or swing_lookback < swing_left + swing_right + 1:
        raise ValueError("invalid swing confirmation/lookback configuration")
    if not isfinite(sweep_buffer) or sweep_buffer < 0:
        raise ValueError("sweep_buffer must be finite and non-negative")
    _validate_bars(bars)

    result = {variant: [] for variant in VARIANTS}
    latest_low: tuple[int, float] | None = None
    latest_high: tuple[int, float] | None = None
    consumed_lows: set[int] = set()
    consumed_highs: set[int] = set()
    pending: dict[str, Any] | None = None

    for index, bar in enumerate(bars):
        pivot_index = index - swing_right
        if pivot_index >= swing_left:
            pivot = bars[pivot_index]
            left = bars[pivot_index - swing_left:pivot_index]
            right = bars[pivot_index + 1:index + 1]
            pivot_low, pivot_high = float(pivot["low"]), float(pivot["high"])
            if all(pivot_low < float(row["low"]) for row in left + right):
                latest_low = (pivot_index, pivot_low)
            if all(pivot_high > float(row["high"]) for row in left + right):
                latest_high = (pivot_index, pivot_high)

        if pending is not None:
            event = pending
            if index == event["reclaim_index"] + 1:
                confirmed = (
                    event["direction"] == "BUY"
                    and float(bar["high"]) > event["reclaim_extreme"]
                ) or (
                    event["direction"] == "SELL"
                    and float(bar["low"]) < event["reclaim_extreme"]
                )
                if confirmed:
                    result["C2_RECLAIM_MICRO_BREAK"].append({
                        **event,
                        "variant": "C2_RECLAIM_MICRO_BREAK",
                        "signal_time": int(bar["time"]),
                        "signal_index": index,
                        "confirmation_level": event["reclaim_extreme"],
                    })
            pending = None

        if latest_low is not None:
            pivot_id, level = latest_low
            if (
                pivot_id not in consumed_lows
                and index - pivot_id <= swing_lookback
                and float(bar["low"]) < level - sweep_buffer
                and float(bar["close"]) > level
            ):
                event = {
                    "direction": "BUY", "swept_level": level,
                    "sweep_extreme": float(bar["low"]),
                    "reclaim_extreme": float(bar["high"]),
                    "pivot_time": int(bars[pivot_id]["time"]),
                    "reclaim_time": int(bar["time"]),
                    "reclaim_index": index, "signal_time": int(bar["time"]),
                    "signal_index": index, "variant": "C1_SIMPLE_RECLAIM",
                }
                result["C1_SIMPLE_RECLAIM"].append(event.copy())
                pending = event.copy()
                consumed_lows.add(pivot_id)

        if latest_high is not None:
            pivot_id, level = latest_high
            if (
                pivot_id not in consumed_highs
                and index - pivot_id <= swing_lookback
                and float(bar["high"]) > level + sweep_buffer
                and float(bar["close"]) < level
            ):
                event = {
                    "direction": "SELL", "swept_level": level,
                    "sweep_extreme": float(bar["high"]),
                    "reclaim_extreme": float(bar["low"]),
                    "pivot_time": int(bars[pivot_id]["time"]),
                    "reclaim_time": int(bar["time"]),
                    "reclaim_index": index, "signal_time": int(bar["time"]),
                    "signal_index": index, "variant": "C1_SIMPLE_RECLAIM",
                }
                result["C1_SIMPLE_RECLAIM"].append(event.copy())
                pending = event.copy()
                consumed_highs.add(pivot_id)

    return result
