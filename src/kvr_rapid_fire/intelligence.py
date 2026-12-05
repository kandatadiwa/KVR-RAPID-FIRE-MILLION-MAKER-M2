from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from math import isfinite
from statistics import fmean
from typing import Any


@dataclass(frozen=True)
class MarketAssessment:
    symbol: str
    eligible: bool
    reason: str
    direction: str
    regime: str
    score: float
    close: float
    atr: float
    ema9: float
    ema21: float
    ema50: float
    spread: float
    spread_atr_fraction: float
    bars: int
    setup: bool = False
    signal_bar_time: int = 0
    entry_price: float = 0.0
    stop_loss: float = 0.0
    take_profit: float = 0.0
    trigger_price: float = 0.0
    ema_interactions: list[dict[str, Any]] | None = None
    multi_timeframe_context: dict[str, Any] | None = None
    scenario_analysis: dict[str, Any] | None = None
    ema_tick_feed: dict[str, Any] | None = None
    tick_dynamics: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def ema(values: list[float], period: int) -> float:
    if not values or period < 1:
        raise ValueError("EMA requires values and a positive period")
    alpha = 2.0 / (period + 1.0)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


def atr(bars: list[dict[str, Any]], period: int = 14) -> float:
    if len(bars) < period + 1:
        raise ValueError(f"ATR requires at least {period + 1} bars")
    true_ranges: list[float] = []
    for previous, current in zip(bars[-period - 1:-1], bars[-period:], strict=True):
        high, low, previous_close = current["high"], current["low"], previous["close"]
        true_ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    return fmean(true_ranges)


def validate_ohlc_history(bars: list[dict[str, Any]]) -> str | None:
    """Return a deterministic rejection reason for malformed or unordered OHLC bars."""
    required = ("open", "high", "low", "close")
    previous_time: int | None = None
    for bar in bars:
        try:
            values = {key: float(bar[key]) for key in required}
        except (KeyError, TypeError, ValueError):
            return "INVALID_OHLC_HISTORY"
        if any(not isfinite(value) or value <= 0 for value in values.values()):
            return "INVALID_OHLC_HISTORY"
        if (
            values["high"] < values["low"]
            or values["high"] < max(values["open"], values["close"])
            or values["low"] > min(values["open"], values["close"])
        ):
            return "INVALID_OHLC_HISTORY"
        if "time" in bar:
            try:
                timestamp = int(bar["time"])
            except (TypeError, ValueError, OverflowError):
                return "NON_CHRONOLOGICAL_HISTORY"
            if timestamp <= 0 or (previous_time is not None and timestamp <= previous_time):
                return "NON_CHRONOLOGICAL_HISTORY"
            previous_time = timestamp
    return None


def assess_symbol(
    symbol: str,
    info: dict[str, Any] | None,
    tick: dict[str, Any] | None,
    bars: list[dict[str, Any]],
    *,
    higher_timeframe_bars: list[dict[str, Any]] | None = None,
    max_spread_atr_fraction: float = 0.15,
    min_tick_age_seconds: int = 120,
) -> MarketAssessment:
    def rejected(reason: str, spread: float = 0.0, atr_value: float = 0.0) -> MarketAssessment:
        return MarketAssessment(symbol, False, reason, "NEUTRAL", "UNCLASSIFIED", 0.0,
                                0.0, atr_value, 0.0, 0.0, 0.0, spread,
                                spread / atr_value if atr_value > 0 else 0.0, len(bars))

    if not info:
        return rejected("SYMBOL_SPEC_UNAVAILABLE")
    if not tick:
        return rejected("TICK_UNAVAILABLE")
    if info.get("trade_mode") in {"DISABLED", "CLOSE_ONLY", "UNKNOWN"}:
        return rejected(f"TRADE_MODE_{info.get('trade_mode', 'UNKNOWN')}")
    if info.get("tick_size", 0) <= 0 or info.get("tick_value", 0) <= 0:
        return rejected("INVALID_TICK_SPECIFICATION")
    if info.get("volume_min", 0) <= 0 or info.get("volume_step", 0) <= 0:
        return rejected("INVALID_VOLUME_SPECIFICATION")
    tick_time_msc = int(tick.get("time_msc", 0))
    if tick_time_msc <= 0:
        return rejected("TICK_TIMESTAMP_UNAVAILABLE")
    tick_age = datetime.now(UTC).timestamp() - tick_time_msc / 1000.0
    if tick_age > min_tick_age_seconds or tick_age < -5:
        return rejected("STALE_OR_INVALID_TICK")
    bid, ask = float(tick.get("bid", 0)), float(tick.get("ask", 0))
    if bid <= 0 or ask <= bid:
        return rejected("INVALID_BID_ASK")
    if len(bars) < 60:
        return rejected("INSUFFICIENT_M5_HISTORY", ask - bid)
    history_error = validate_ohlc_history(bars)
    if history_error:
        return rejected(history_error, ask - bid)
    if higher_timeframe_bars is None or len(higher_timeframe_bars) < 60:
        return rejected("INSUFFICIENT_M15_HISTORY", ask - bid)
    higher_history_error = validate_ohlc_history(higher_timeframe_bars)
    if higher_history_error:
        return rejected(f"M15_{higher_history_error}", ask - bid)
    closes = [float(row["close"]) for row in bars]
    higher_closes = [float(row["close"]) for row in higher_timeframe_bars]
    atr_value = atr(bars, 14)
    spread = ask - bid
    spread_fraction = spread / atr_value if atr_value > 0 else float("inf")
    if atr_value <= 0 or not isfinite(atr_value):
        return rejected("INVALID_ATR", spread, atr_value)

    e9, e21, e50 = ema(closes, 9), ema(closes, 21), ema(closes, 50)
    m15_ema9, m15_ema21 = ema(higher_closes, 9), ema(higher_closes, 21)
    close = closes[-1]
    # M15 establishes directional permission; completed M5 EMA9/EMA21 sets entry direction.
    if e9 > e21:
        direction = "BUY"
    elif e9 < e21:
        direction = "SELL"
    else:
        direction = "NEUTRAL"
    if m15_ema9 > m15_ema21:
        higher_bias = "BUY"
    elif m15_ema9 < m15_ema21:
        higher_bias = "SELL"
    else:
        higher_bias = "NEUTRAL"

    regime = "M15_BIAS_M5_EMA_DIRECTION"
    direction_allowed = not (
        (info.get("trade_mode") == "LONG_ONLY" and direction == "SELL")
        or (info.get("trade_mode") == "SHORT_ONLY" and direction == "BUY")
    )
    timeframe_aligned = direction != "NEUTRAL" and direction == higher_bias
    eligible = timeframe_aligned and direction_allowed
    score = 100.0 if eligible else 0.0
    setup = eligible and int(bars[-1].get("time", 0)) > 0
    signal_time = int(bars[-1].get("time", 0))
    entry_price = ask if direction == "BUY" else bid
    # Keep a take-profit target while omitting broker-side stop-loss placement.
    stop_loss = 0.0
    take_profit = (
        entry_price + 2.0 * atr_value if direction == "BUY"
        else entry_price - 2.0 * atr_value if direction == "SELL"
        else 0.0
    )
    trigger_price = 0.0
    if setup:
        reason = "M5_EMA_ENTRY_M15_BIAS_ALIGNED"
    elif not direction_allowed:
        reason = "DIRECTION_NOT_PERMITTED_BY_BROKER"
    elif direction == "NEUTRAL" or higher_bias == "NEUTRAL":
        reason = "M5_OR_M15_EMA_NEUTRAL"
    else:
        reason = "M5_M15_BIAS_CONFLICT"

    return MarketAssessment(
        symbol=symbol, eligible=eligible, reason=reason, direction=direction,
        regime=regime, score=score, close=close, atr=atr_value, ema9=e9,
        ema21=e21, ema50=e50, spread=spread,
        spread_atr_fraction=spread_fraction, bars=len(bars), setup=setup,
        signal_bar_time=signal_time, entry_price=entry_price, stop_loss=stop_loss,
        take_profit=take_profit, trigger_price=trigger_price,
    )


def rank_assessments(items: list[MarketAssessment]) -> list[MarketAssessment]:
    return sorted(items, key=lambda item: (item.eligible, item.score), reverse=True)
