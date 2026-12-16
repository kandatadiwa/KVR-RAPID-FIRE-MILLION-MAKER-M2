from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from kvr_rapid_fire.intelligence import atr, ema, validate_ohlc_history


@dataclass(frozen=True)
class EntrySignal:
    engine: str
    symbol: str
    status: str
    direction: str
    reason: str
    signal_bar_time: int
    entry_price: float = 0.0
    stop_loss: float = 0.0
    take_profit: float = 0.0
    trigger_price: float = 0.0
    variant: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _wait(engine: str, symbol: str, reason: str, bar_time: int) -> EntrySignal:
    return EntrySignal(engine, symbol, "WAIT", "NEUTRAL", reason, bar_time)


def _signal(
    engine: str,
    symbol: str,
    direction: str,
    reason: str,
    bar_time: int,
    entry: float,
    stop: float,
    variant: str = "",
) -> EntrySignal:
    risk = abs(entry - stop)
    target = entry + 2.0 * risk if direction == "BUY" else entry - 2.0 * risk
    return EntrySignal(
        engine, symbol, "READY", direction, reason, bar_time,
        entry, stop, target, stop, variant,
    )


def evaluate_ema_touch_reject(
    symbol: str, bars: list[dict[str, Any]], *, touch_atr_tolerance: float = 0.05
) -> EntrySignal:
    """Engine A: aligned EMA9/21/50 trend, EMA9 wick touch, closed rejection candle."""
    bar_time = int(bars[-1].get("time", 0)) if bars else 0
    if len(bars) < 60 or validate_ohlc_history(bars):
        return _wait("A", symbol, "INSUFFICIENT_OR_INVALID_M1_HISTORY", bar_time)
    volatility = atr(bars, 14)
    if volatility <= 0:
        return _wait("A", symbol, "INVALID_ATR", bar_time)

    prior_closes = [float(row["close"]) for row in bars[:-1]]
    e9, e21, e50 = (ema(prior_closes, period) for period in (9, 21, 50))
    candle = bars[-1]
    open_price, high, low, close = (
        float(candle[key]) for key in ("open", "high", "low", "close")
    )
    tolerance = volatility * touch_atr_tolerance

    if e9 > e21 > e50:
        touched = low <= e9 + tolerance and high >= e9 - tolerance
        rejected = close > open_price and close > e9
        if touched and rejected:
            stop = low - 0.1 * volatility
            return _signal("A", symbol, "BUY", "EMA9_TOUCH_BULLISH_REJECTION",
                            bar_time, close, stop)
        return _wait("A", symbol, "NO_VALID_BULLISH_EMA9_REJECTION", bar_time)

    if e9 < e21 < e50:
        touched = low <= e9 + tolerance and high >= e9 - tolerance
        rejected = close < open_price and close < e9
        if touched and rejected:
            stop = high + 0.1 * volatility
            return _signal("A", symbol, "SELL", "EMA9_TOUCH_BEARISH_REJECTION",
                            bar_time, close, stop)
        return _wait("A", symbol, "NO_VALID_BEARISH_EMA9_REJECTION", bar_time)

    return _wait("A", symbol, "EMA_TREND_NOT_ALIGNED", bar_time)


def evaluate_first_red_point(symbol: str, bars: list[dict[str, Any]]) -> EntrySignal:
    """Engine B: first countertrend candle in an aligned EMA trend, then break.

    Proposed operational definition for the previously unnamed First Red Point
    trigger: in an EMA9/21/50-aligned uptrend, the first bearish pullback candle
    after a bullish candle is confirmed by a completed bullish candle closing
    above the pullback high. The downtrend is mirrored. All decisions use closed
    M1 candles; the entry is the confirmation close and the stop is beyond the
    pullback candle. This is a testable interpretation, not a claim about an
    earlier user-specified formula.
    """
    bar_time = int(bars[-1].get("time", 0)) if bars else 0
    if len(bars) < 60 or validate_ohlc_history(bars):
        return _wait("B", symbol, "INSUFFICIENT_OR_INVALID_M1_HISTORY", bar_time)
    volatility = atr(bars, 14)
    if volatility <= 0:
        return _wait("B", symbol, "INVALID_ATR", bar_time)

    prior_closes = [float(row["close"]) for row in bars[:-2]]
    e9, e21, e50 = (ema(prior_closes, period) for period in (9, 21, 50))
    impulse, pullback, confirmation = bars[-3], bars[-2], bars[-1]
    impulse_open, impulse_close = float(impulse["open"]), float(impulse["close"])
    pullback_open, pullback_close = float(pullback["open"]), float(pullback["close"])
    confirm_open = float(confirmation["open"])
    confirm_close = float(confirmation["close"])

    if e9 > e21 > e50:
        first_red = impulse_close > impulse_open and pullback_close < pullback_open
        continuation = (
            confirm_close > confirm_open
            and confirm_close > float(pullback["high"])
        )
        if first_red and continuation:
            stop = float(pullback["low"]) - 0.1 * volatility
            return _signal(
                "B", symbol, "BUY", "FIRST_RED_PULLBACK_HIGH_BREAK",
                bar_time, confirm_close, stop, "B1",
            )
        return _wait("B", symbol, "NO_FIRST_RED_BULLISH_CONTINUATION", bar_time)

    if e9 < e21 < e50:
        first_green = impulse_close < impulse_open and pullback_close > pullback_open
        continuation = (
            confirm_close < confirm_open
            and confirm_close < float(pullback["low"])
        )
        if first_green and continuation:
            stop = float(pullback["high"]) + 0.1 * volatility
            return _signal(
                "B", symbol, "SELL", "FIRST_GREEN_PULLBACK_LOW_BREAK",
                bar_time, confirm_close, stop, "B1",
            )
        return _wait("B", symbol, "NO_FIRST_GREEN_BEARISH_CONTINUATION", bar_time)

    return _wait("B", symbol, "EMA_TREND_NOT_ALIGNED", bar_time)


def evaluate_lsrc(
    symbol: str,
    bars: list[dict[str, Any]],
    *,
    swing_lookback: int = 20,
    minimum_sweep_atr: float = 0.05,
) -> EntrySignal:
    """Engine C2: prior swing liquidity sweep, close reclaim, next-bar structure break.

    The sweep, reclaim and confirmation are three completed bars. Swing levels are
    computed only from bars preceding the sweep, avoiding look-ahead pivots.
    """
    bar_time = int(bars[-1].get("time", 0)) if bars else 0
    minimum_bars = max(60, swing_lookback + 17)
    if len(bars) < minimum_bars or validate_ohlc_history(bars):
        return _wait("C", symbol, "INSUFFICIENT_OR_INVALID_M1_HISTORY", bar_time)
    # Freeze the sweep threshold using data available before the sweep candle.
    volatility = atr(bars[:-2], 14)
    if volatility <= 0:
        return _wait("C", symbol, "INVALID_ATR", bar_time)

    sweep, reclaim, confirmation = bars[-3], bars[-2], bars[-1]
    swing_window = bars[-(swing_lookback + 3):-3]
    swing_high = max(float(row["high"]) for row in swing_window)
    swing_low = min(float(row["low"]) for row in swing_window)
    penetration = minimum_sweep_atr * volatility

    swept_low = float(sweep["low"]) < swing_low - penetration
    reclaimed_low = float(reclaim["close"]) > swing_low
    confirmed_buy = (
        float(confirmation["close"]) > float(reclaim["high"])
        and float(confirmation["close"]) > float(confirmation["open"])
    )
    if swept_low and reclaimed_low and confirmed_buy:
        entry = float(confirmation["close"])
        stop = min(float(sweep["low"]), float(reclaim["low"])) - 0.1 * volatility
        return _signal("C", symbol, "BUY", "LSRC_SWEEP_RECLAIM_STRUCTURE_BREAK",
                       bar_time, entry, stop, "C2")

    swept_high = float(sweep["high"]) > swing_high + penetration
    reclaimed_high = float(reclaim["close"]) < swing_high
    confirmed_sell = (
        float(confirmation["close"]) < float(reclaim["low"])
        and float(confirmation["close"]) < float(confirmation["open"])
    )
    if swept_high and reclaimed_high and confirmed_sell:
        entry = float(confirmation["close"])
        stop = max(float(sweep["high"]), float(reclaim["high"])) + 0.1 * volatility
        return _signal("C", symbol, "SELL", "LSRC_SWEEP_RECLAIM_STRUCTURE_BREAK",
                       bar_time, entry, stop, "C2")

    basic_buy = swept_low and reclaimed_low
    basic_sell = swept_high and reclaimed_high
    if basic_buy or basic_sell:
        return EntrySignal(
            "C", symbol, "RESEARCH_ONLY", "BUY" if basic_buy else "SELL",
            "LSRC_BASIC_RECLAIM_AWAITING_STRUCTURE_BREAK", bar_time,
            variant="C1",
        )
    return _wait("C", symbol, "NO_CONFIRMED_LIQUIDITY_SWEEP_RECLAIM", bar_time)


def evaluate_all_engines(
    symbol: str, bars: list[dict[str, Any]]
) -> list[EntrySignal]:
    """Evaluate A/B/C independently; only READY signals may be considered for execution."""
    return [
        evaluate_ema_touch_reject(symbol, bars),
        evaluate_first_red_point(symbol, bars),
        evaluate_lsrc(symbol, bars),
    ]
