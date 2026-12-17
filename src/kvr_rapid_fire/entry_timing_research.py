from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class EntryTimingCandidate:
    """Research-only early pullback-reclaim candidate; never an execution instruction."""

    setup: bool
    direction: str
    reason: str
    signal_bar_time: int
    reference_entry: float
    stop_loss: float
    take_profit: float
    atr: float
    ema9: float
    ema21: float
    ema50: float
    pullback_touch_bars_ago: int | None
    entry_extension_atr: float
    signal_range_atr: float
    body_fraction: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _atr_value(bars: list[dict[str, Any]], period: int = 14) -> float:
    if len(bars) < period + 1:
        return 0.0
    ranges = []
    for previous, current in zip(
        bars[-period - 1:-1], bars[-period:], strict=True
    ):
        high = float(current["high"])
        low = float(current["low"])
        previous_close = float(previous["close"])
        ranges.append(
            max(
                high - low,
                abs(high - previous_close),
                abs(low - previous_close),
            )
        )
    return sum(ranges) / len(ranges)


def _ema_series(values: list[float], period: int) -> list[float]:
    if not values or period < 1:
        return []
    alpha = 2.0 / (period + 1.0)
    result = values[0]
    output = [result]
    for value in values[1:]:
        result = alpha * value + (1.0 - alpha) * result
        output.append(result)
    return output


def assess_early_pullback_reclaim(
    bars: list[dict[str, Any]],
    *,
    touch_lookback: int = 4,
    max_entry_extension_atr: float = 0.35,
    min_body_fraction: float = 0.45,
    max_signal_range_atr: float = 1.25,
    stop_buffer_atr: float = 0.10,
    reward_risk: float = 2.0,
) -> EntryTimingCandidate:
    """Evaluate a closed-M1-bar reclaim hypothesis for offline research only.

    Unlike the active breakout engine, this candidate does not require the
    confirmation candle to close beyond the prior candle's high/low. It requires
    a recent EMA9/EMA21 pullback, a directional reclaim close, and a strict
    extension cap. The reference entry is the signal close; research replay must
    execute at the next M1 open and apply bid/ask, spread, commission and slippage.
    """
    if touch_lookback < 1 or max_entry_extension_atr <= 0:
        raise ValueError("Invalid pullback research parameters")
    if not 0 < min_body_fraction <= 1 or max_signal_range_atr <= 0:
        raise ValueError("Invalid candle quality parameters")
    if stop_buffer_atr < 0 or reward_risk <= 0:
        raise ValueError("Invalid stop/target parameters")

    def rejected(reason: str, atr_value: float = 0.0) -> EntryTimingCandidate:
        last = bars[-1] if bars else {}
        return EntryTimingCandidate(
            False, "NEUTRAL", reason, int(last.get("time", 0) or 0),
            0.0, 0.0, 0.0, atr_value, 0.0, 0.0, 0.0,
            None, 0.0, 0.0, 0.0,
        )

    if len(bars) < 60:
        return rejected("INSUFFICIENT_M1_HISTORY")
    atr_value = _atr_value(bars, 14)
    if atr_value <= 0:
        return rejected("INVALID_ATR", atr_value)

    closes = [float(bar["close"]) for bar in bars]
    e9s = _ema_series(closes, 9)
    e21s = _ema_series(closes, 21)
    e50s = _ema_series(closes, 50)
    current = bars[-1]
    previous = bars[-2]
    close = float(current["close"])
    open_price = float(current["open"])
    high = float(current["high"])
    low = float(current["low"])
    candle_range = high - low
    body = abs(close - open_price)
    body_fraction = body / candle_range if candle_range > 0 else 0.0
    range_atr = candle_range / atr_value
    e9, e21, e50 = e9s[-1], e21s[-1], e50s[-1]
    extension_atr = abs(close - e9) / atr_value
    signal_time = int(current.get("time", 0) or 0)

    if candle_range <= 0:
        return rejected("INVALID_SIGNAL_CANDLE", atr_value)

    # Search only completed candles before the current reclaim candle.
    first_touch = max(0, len(bars) - 1 - touch_lookback)
    touch_index: int | None = None
    direction = "NEUTRAL"

    bullish_trend = (
        e9 > e21 > e50
        and e9 > e9s[-2]
        and close > e9
    )
    bearish_trend = (
        e9 < e21 < e50
        and e9 < e9s[-2]
        and close < e9
    )

    if bullish_trend:
        direction = "BUY"
        for index in range(len(bars) - 2, first_touch - 1, -1):
            if float(bars[index]["low"]) <= e9s[index] or float(bars[index]["low"]) <= e21s[index]:
                touch_index = index
                break
        reclaim = (
            close > open_price
            and close > float(previous["close"])
            and close > e9
        )
        stop_anchor = (
            min(float(bar["low"]) for bar in bars[touch_index:])
            if touch_index is not None
            else 0.0
        )
        stop = stop_anchor - stop_buffer_atr * atr_value if touch_index is not None else 0.0
        risk = close - stop
    elif bearish_trend:
        direction = "SELL"
        for index in range(len(bars) - 2, first_touch - 1, -1):
            if (
                float(bars[index]["high"]) >= e9s[index]
                or float(bars[index]["high"]) >= e21s[index]
            ):
                touch_index = index
                break
        reclaim = (
            close < open_price
            and close < float(previous["close"])
            and close < e9
        )
        stop_anchor = (
            max(float(bar["high"]) for bar in bars[touch_index:])
            if touch_index is not None
            else 0.0
        )
        stop = stop_anchor + stop_buffer_atr * atr_value if touch_index is not None else 0.0
        risk = stop - close
    else:
        return EntryTimingCandidate(
            False, "NEUTRAL", "NO_ALIGNED_EMA_TREND", signal_time, 0.0,
            0.0, 0.0, atr_value, e9, e21, e50, None,
            extension_atr, range_atr, body_fraction,
        )

    touch_bars_ago = len(bars) - 1 - touch_index if touch_index is not None else None
    if touch_index is None:
        reason = "NO_RECENT_EMA_PULLBACK"
    elif not reclaim:
        reason = "RECLAIM_NOT_CONFIRMED"
    elif body_fraction < min_body_fraction:
        reason = "WEAK_RECLAIM_BODY"
    elif range_atr > max_signal_range_atr:
        reason = "SIGNAL_CANDLE_TOO_LARGE"
    elif extension_atr > max_entry_extension_atr:
        reason = "ENTRY_TOO_EXTENDED_FROM_EMA9"
    elif risk <= 0:
        reason = "INVALID_STRUCTURAL_STOP"
    else:
        reason = "RESEARCH_EARLY_PULLBACK_RECLAIM_CANDIDATE"

    setup = reason == "RESEARCH_EARLY_PULLBACK_RECLAIM_CANDIDATE"
    target = close + reward_risk * risk if direction == "BUY" else close - reward_risk * risk
    if direction == "SELL" and target <= 0:
        setup = False
        reason = "INVALID_TARGET_PRICE"
    return EntryTimingCandidate(
        setup, direction, reason, signal_time, close if setup else 0.0,
        stop if setup else 0.0, target if setup else 0.0,
        atr_value, e9, e21, e50, touch_bars_ago,
        extension_atr, range_atr, body_fraction,
    )
