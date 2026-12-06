from __future__ import annotations

from math import isfinite
from statistics import fmean
from typing import Any

from kvr_rapid_fire.intelligence import ema, validate_ohlc_history


def _atr(bars: list[dict[str, Any]], period: int = 14) -> float:
    ranges: list[float] = []
    for previous, current in zip(bars[-period - 1:-1], bars[-period:], strict=True):
        high = float(current["high"])
        low = float(current["low"])
        previous_close = float(previous["close"])
        ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    return fmean(ranges)


def _pivots(
    bars: list[dict[str, Any]], *, side: str, left: int, right: int,
) -> list[dict[str, float | int]]:
    key = "high" if side == "HIGH" else "low"
    output: list[dict[str, float | int]] = []
    for index in range(left, len(bars) - right):
        value = float(bars[index][key])
        neighbours = [
            float(bars[offset][key])
            for offset in range(index - left, index + right + 1)
            if offset != index
        ]
        if side == "HIGH":
            is_pivot = value >= max(neighbours) and value > min(neighbours)
        else:
            is_pivot = value <= min(neighbours) and value < max(neighbours)
        if is_pivot:
            output.append({"index": index, "time": int(bars[index].get("time") or 0),
                           "price": value})
    return output


def analyze_market_structure(
    bars: list[dict[str, Any]], *,
    timeframe: str,
    pivot_left: int = 3,
    pivot_right: int = 3,
    equal_level_atr_fraction: float = 0.08,
    sweep_atr_fraction: float = 0.03,
    break_atr_fraction: float = 0.03,
    displacement_atr_fraction: float = 0.60,
) -> dict[str, Any]:
    """Classify confirmed swing structure and closed-candle events without lookahead."""
    result: dict[str, Any] = {
        "timeframe": timeframe,
        "status": "INSUFFICIENT_HISTORY",
        "bar_count": len(bars),
        "ema_bias": "NEUTRAL",
        "structure_bias": "NEUTRAL",
        "last_closed_time": int(bars[-1].get("time") or 0) if bars else 0,
        "atr": 0.0,
        "last_swing_high": None,
        "last_swing_low": None,
        "structure_event": "NONE",
        "liquidity_sweep": "NONE",
        "equal_high_liquidity": False,
        "equal_high_level": None,
        "equal_low_liquidity": False,
        "equal_low_level": None,
        "displacement": "NONE",
        "confirmed_swing_high_count": 0,
        "confirmed_swing_low_count": 0,
    }
    if pivot_left < 1 or pivot_right < 1:
        raise ValueError("Pivot confirmation windows must be positive")
    if len(bars) < max(60, pivot_left + pivot_right + 15):
        return result
    history_error = validate_ohlc_history(bars)
    if history_error:
        result["status"] = "INVALID_HISTORY"
        result["reason"] = history_error
        return result

    atr_value = _atr(bars)
    if not isfinite(atr_value) or atr_value <= 0:
        result["status"] = "INVALID_ATR"
        return result
    closes = [float(item["close"]) for item in bars]
    ema9, ema21, ema50 = ema(closes, 9), ema(closes, 21), ema(closes, 50)
    ema_bias = (
        "BULLISH" if ema9 > ema21 > ema50 and closes[-1] > ema9
        else "BEARISH" if ema9 < ema21 < ema50 and closes[-1] < ema9
        else "NEUTRAL"
    )
    swing_highs = _pivots(bars, side="HIGH", left=pivot_left, right=pivot_right)
    swing_lows = _pivots(bars, side="LOW", left=pivot_left, right=pivot_right)
    last_high = swing_highs[-1] if swing_highs else None
    last_low = swing_lows[-1] if swing_lows else None
    previous_high = swing_highs[-2] if len(swing_highs) >= 2 else None
    previous_low = swing_lows[-2] if len(swing_lows) >= 2 else None

    structure_bias = "NEUTRAL"
    if previous_high and previous_low and last_high and last_low:
        higher_high = float(last_high["price"]) > float(previous_high["price"])
        higher_low = float(last_low["price"]) > float(previous_low["price"])
        lower_high = float(last_high["price"]) < float(previous_high["price"])
        lower_low = float(last_low["price"]) < float(previous_low["price"])
        if higher_high and higher_low:
            structure_bias = "BULLISH"
        elif lower_high and lower_low:
            structure_bias = "BEARISH"

    current = bars[-1]
    previous = bars[-2]
    current_close = float(current["close"])
    previous_close = float(previous["close"])
    break_buffer = atr_value * break_atr_fraction
    sweep_buffer = atr_value * sweep_atr_fraction
    structure_event = "NONE"
    liquidity_sweep = "NONE"

    if last_high:
        level = float(last_high["price"])
        if previous_close <= level and current_close > level + break_buffer:
            structure_event = (
                "MSS_BULLISH" if structure_bias == "BEARISH" else "BOS_BULLISH"
            )
        if float(current["high"]) >= level + sweep_buffer and current_close < level:
            liquidity_sweep = "BUY_SIDE_LIQUIDITY_SWEPT"
    if last_low:
        level = float(last_low["price"])
        if previous_close >= level and current_close < level - break_buffer:
            structure_event = (
                "MSS_BEARISH" if structure_bias == "BULLISH" else "BOS_BEARISH"
            )
        if float(current["low"]) <= level - sweep_buffer and current_close > level:
            liquidity_sweep = (
                "SELL_SIDE_LIQUIDITY_SWEPT"
                if liquidity_sweep == "NONE" else "BOTH_SIDES_SWEPT"
            )

    equal_high = False
    equal_high_level: float | None = None
    if previous_high and last_high:
        high_a, high_b = float(previous_high["price"]), float(last_high["price"])
        equal_high = abs(high_a - high_b) <= atr_value * equal_level_atr_fraction
        if equal_high:
            equal_high_level = (high_a + high_b) / 2.0
    equal_low = False
    equal_low_level: float | None = None
    if previous_low and last_low:
        low_a, low_b = float(previous_low["price"]), float(last_low["price"])
        equal_low = abs(low_a - low_b) <= atr_value * equal_level_atr_fraction
        if equal_low:
            equal_low_level = (low_a + low_b) / 2.0

    candle_range = float(current["high"]) - float(current["low"])
    body = abs(current_close - float(current["open"]))
    close_location = (
        (current_close - float(current["low"])) / candle_range if candle_range > 0 else 0.5
    )
    displacement = "NONE"
    if body / atr_value >= displacement_atr_fraction:
        if current_close > float(current["open"]) and close_location >= 0.75:
            displacement = "BULLISH"
        elif current_close < float(current["open"]) and close_location <= 0.25:
            displacement = "BEARISH"

    result.update({
        "status": "READY",
        "ema_bias": ema_bias,
        "structure_bias": structure_bias,
        "atr": atr_value,
        "last_swing_high": last_high,
        "last_swing_low": last_low,
        "structure_event": structure_event,
        "liquidity_sweep": liquidity_sweep,
        "equal_high_liquidity": equal_high,
        "equal_high_level": equal_high_level,
        "equal_low_liquidity": equal_low,
        "equal_low_level": equal_low_level,
        "displacement": displacement,
        "confirmed_swing_high_count": len(swing_highs),
        "confirmed_swing_low_count": len(swing_lows),
        "confirmation": {
            "pivot_left_bars": pivot_left,
            "pivot_right_closed_bars": pivot_right,
            "break_buffer_atr": break_atr_fraction,
            "sweep_buffer_atr": sweep_atr_fraction,
            "equal_level_tolerance_atr": equal_level_atr_fraction,
            "displacement_minimum_body_atr": displacement_atr_fraction,
        },
    })
    return result


def combine_multi_timeframe_context(
    m15: dict[str, Any], m5: dict[str, Any], m1_entry_bias: str,
) -> dict[str, Any]:
    """Describe M15 context, M5 structure/EMA, and M1 entry-direction agreement."""
    m15_bias = str(m15.get("ema_bias") or "NEUTRAL")
    m5_structure_bias = str(m5.get("structure_bias") or "NEUTRAL")
    m5_ema_bias = str(m5.get("ema_bias") or m5_structure_bias)
    m1_entry_direction = str(m1_entry_bias or "NEUTRAL").upper()
    normalized_m1_bias = {"BUY": "BULLISH", "SELL": "BEARISH"}.get(
        m1_entry_direction, m1_entry_direction,
    )
    if normalized_m1_bias not in {"BULLISH", "BEARISH", "NEUTRAL"}:
        normalized_m1_bias = "NEUTRAL"
    biases = [m15_bias, m5_ema_bias, m5_structure_bias, normalized_m1_bias]
    if m15.get("status") != "READY" or m5.get("status") != "READY":
        alignment = "INSUFFICIENT_DATA"
        directional_bias = "NEUTRAL"
    elif all(item == "BULLISH" for item in biases):
        alignment, directional_bias = "FULLY_ALIGNED", "BULLISH"
    elif all(item == "BEARISH" for item in biases):
        alignment, directional_bias = "FULLY_ALIGNED", "BEARISH"
    elif "BULLISH" in biases and "BEARISH" in biases:
        alignment, directional_bias = "CONFLICTING", "NEUTRAL"
    elif m5_structure_bias == normalized_m1_bias and normalized_m1_bias != "NEUTRAL":
        alignment, directional_bias = "LOWER_TIMEFRAME_ALIGNED", normalized_m1_bias
    else:
        alignment, directional_bias = "MIXED", "NEUTRAL"
    return {
        "status": "READY" if alignment != "INSUFFICIENT_DATA" else "INSUFFICIENT_DATA",
        "alignment": alignment,
        "directional_bias": directional_bias,
        "m15_ema_bias": m15_bias,
        "m15_structure_bias": m15.get("structure_bias", "NEUTRAL"),
        "m15_structure_event": m15.get("structure_event", "NONE"),
        "m15_liquidity_sweep": m15.get("liquidity_sweep", "NONE"),
        "m5_ema_bias": m5_ema_bias,
        "m5_structure_bias": m5_structure_bias,
        "m1_ema_bias": normalized_m1_bias,
        "m1_entry_direction": m1_entry_direction,
        "m5_structure_event": m5.get("structure_event", "NONE"),
        "m5_liquidity_sweep": m5.get("liquidity_sweep", "NONE"),
        "m5_displacement": m5.get("displacement", "NONE"),
        "m5_equal_high_liquidity": bool(m5.get("equal_high_liquidity", False)),
        "m5_equal_high_level": m5.get("equal_high_level"),
        "m5_equal_low_liquidity": bool(m5.get("equal_low_liquidity", False)),
        "m5_equal_low_level": m5.get("equal_low_level"),
    }


def market_structure_sl_tp(
    structure: dict[str, Any], *, direction: str, entry_price: float,
    stop_buffer_atr: float = 0.10, fallback_reward_r: float = 2.0,
) -> dict[str, float | str]:
    """Build protective levels from confirmed swings; never use forming pivots."""
    if direction not in {"BUY", "SELL"} or entry_price <= 0:
        raise ValueError("INVALID_DIRECTION_OR_ENTRY")
    atr_value = float(structure.get("atr") or 0.0)
    if structure.get("status") != "READY" or atr_value <= 0:
        raise ValueError("MARKET_STRUCTURE_UNAVAILABLE")
    swing_key = "last_swing_low" if direction == "BUY" else "last_swing_high"
    opposing_key = "last_swing_high" if direction == "BUY" else "last_swing_low"
    swing = structure.get(swing_key)
    opposing = structure.get(opposing_key)
    if not isinstance(swing, dict):
        raise ValueError("CONFIRMED_PROTECTIVE_SWING_UNAVAILABLE")
    swing_price = float(swing.get("price") or 0.0)
    # The protective swing is mandatory; an opposing target swing is optional
    # because the strategy explicitly falls back to a 2R target when absent.
    opposing_price = (
        float(opposing.get("price") or 0.0) if isinstance(opposing, dict) else 0.0
    )
    if swing_price <= 0:
        raise ValueError("INVALID_PROTECTIVE_SWING")
    buffer = atr_value * stop_buffer_atr
    stop = swing_price - buffer if direction == "BUY" else swing_price + buffer
    risk_distance = entry_price - stop if direction == "BUY" else stop - entry_price
    if risk_distance <= 0:
        raise ValueError("STRUCTURAL_STOP_ON_WRONG_SIDE")
    target_is_valid = (
        opposing_price > entry_price if direction == "BUY"
        else 0 < opposing_price < entry_price
    )
    target = (
        opposing_price if target_is_valid
        else entry_price + fallback_reward_r * risk_distance
        if direction == "BUY"
        else entry_price - fallback_reward_r * risk_distance
    )
    return {
        "stop_loss": stop,
        "take_profit": target,
        "risk_distance": risk_distance,
        "reward_r": abs(target - entry_price) / risk_distance,
        "source": "CONFIRMED_M1_SWING",
    }
