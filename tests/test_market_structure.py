import math

import pytest

from kvr_rapid_fire.market_structure import (
    analyze_market_structure,
    combine_multi_timeframe_context,
    market_structure_sl_tp,
)


def make_bars(count=160, trend=0.0):
    bars = []
    for index in range(count):
        center = 100.0 + index * trend + math.sin(index * math.pi / 5.0) * 0.5
        bars.append({
            "time": 1_700_000_000 + index * 60,
            "open": center - 0.03,
            "high": center + 0.08,
            "low": center - 0.08,
            "close": center + 0.03,
            "tick_volume": 100,
            "spread": 1,
            "real_volume": 0,
        })
    return bars


def test_market_structure_uses_confirmed_pivots_and_detects_bullish_sequence():
    result = analyze_market_structure(make_bars(trend=0.03), timeframe="M5")
    assert result["status"] == "READY"
    assert result["structure_bias"] == "BULLISH"
    assert result["confirmed_swing_high_count"] >= 2
    assert result["confirmed_swing_low_count"] >= 2
    assert result["confirmation"]["pivot_right_closed_bars"] == 3


def test_latest_three_bars_are_not_used_as_unconfirmed_pivots():
    bars = make_bars()
    before = analyze_market_structure(bars, timeframe="M5")
    last_confirmable = len(bars) - 4
    assert before["last_swing_high"]["index"] <= last_confirmable
    assert before["last_swing_low"]["index"] <= last_confirmable
    assert before["equal_high_liquidity"] is True
    assert before["equal_low_liquidity"] is True


def test_closed_candle_break_above_confirmed_swing_is_detected_as_bos():
    bars = make_bars()
    baseline = analyze_market_structure(bars, timeframe="M5")
    level = float(baseline["last_swing_high"]["price"])
    bars[-2].update({"open": level - 0.25, "high": level - 0.05,
                     "low": level - 0.35, "close": level - 0.15})
    bars[-1].update({"open": level - 0.10, "high": level + 0.60,
                     "low": level - 0.20, "close": level + 0.50})
    result = analyze_market_structure(bars, timeframe="M5")
    assert result["structure_event"] == "BOS_BULLISH"
    assert result["displacement"] == "BULLISH"


def test_wick_through_and_close_back_below_swing_is_buy_side_sweep():
    bars = make_bars()
    baseline = analyze_market_structure(bars, timeframe="M5")
    level = float(baseline["last_swing_high"]["price"])
    atr_value = float(baseline["atr"])
    bars[-1].update({
        "open": level - atr_value * 0.20,
        "high": level + atr_value * 0.10,
        "low": level - atr_value * 0.30,
        "close": level - atr_value * 0.05,
    })
    result = analyze_market_structure(bars, timeframe="M5")
    assert result["liquidity_sweep"] == "BUY_SIDE_LIQUIDITY_SWEPT"


def test_market_structure_rejects_unordered_or_invalid_history():
    bars = make_bars()
    bars[-1]["time"] = bars[-2]["time"]
    result = analyze_market_structure(bars, timeframe="M15")
    assert result["status"] == "INVALID_HISTORY"
    assert result["reason"] == "NON_CHRONOLOGICAL_HISTORY"


def test_multi_timeframe_context_distinguishes_alignment_and_conflict():
    bullish = {"status": "READY", "ema_bias": "BULLISH"}
    m5 = {"status": "READY", "structure_bias": "BULLISH",
          "structure_event": "BOS_BULLISH", "liquidity_sweep": "NONE",
          "displacement": "BULLISH"}
    aligned = combine_multi_timeframe_context(bullish, m5, "BUY")
    assert aligned["alignment"] == "FULLY_ALIGNED"
    assert aligned["directional_bias"] == "BULLISH"

    bearish = {"status": "READY", "ema_bias": "BEARISH"}
    conflict = combine_multi_timeframe_context(bearish, m5, "BUY")
    assert conflict["alignment"] == "CONFLICTING"
    assert conflict["directional_bias"] == "NEUTRAL"


def test_multi_timeframe_context_fails_closed_on_missing_timeframe_history():
    result = combine_multi_timeframe_context(
        {"status": "INSUFFICIENT_HISTORY", "ema_bias": "BULLISH"},
        {"status": "READY", "structure_bias": "BULLISH"},
        "BUY",
    )
    assert result["alignment"] == "INSUFFICIENT_DATA"
    assert result["directional_bias"] == "NEUTRAL"



def test_market_structure_sl_tp_uses_confirmed_swings_and_atr_buffer():
    levels = {
        "status": "READY", "atr": 1.0,
        "last_swing_low": {"price": 99.0},
        "last_swing_high": {"price": 103.0},
    }
    buy = market_structure_sl_tp(levels, direction="BUY", entry_price=101.0)
    sell = market_structure_sl_tp(levels, direction="SELL", entry_price=101.0)
    assert buy["stop_loss"] == 98.9
    assert buy["take_profit"] == 103.0
    assert sell["stop_loss"] == 103.1
    assert sell["take_profit"] == 99.0


def test_market_structure_sl_tp_uses_two_r_fallback_when_opposing_swing_is_not_ahead():
    levels = {
        "status": "READY", "atr": 1.0,
        "last_swing_low": {"price": 99.0},
        "last_swing_high": {"price": 100.5},
    }
    result = market_structure_sl_tp(levels, direction="BUY", entry_price=101.0)
    assert result["take_profit"] == pytest.approx(105.2)
    assert result["reward_r"] == pytest.approx(2.0)
    assert result["source"] == "CONFIRMED_M1_SWING"


def test_market_structure_sl_tp_uses_two_r_fallback_when_opposing_swing_is_missing():
    levels = {
        "status": "READY", "atr": 1.0,
        "last_swing_low": {"price": 99.0},
        "last_swing_high": None,
    }
    result = market_structure_sl_tp(levels, direction="BUY", entry_price=101.0)
    assert result["stop_loss"] == pytest.approx(98.9)
    assert result["take_profit"] == pytest.approx(105.2)
    assert result["reward_r"] == pytest.approx(2.0)


def test_market_structure_sl_tp_fails_closed_without_confirmed_structure():
    with pytest.raises(ValueError, match="MARKET_STRUCTURE_UNAVAILABLE"):
        market_structure_sl_tp(
            {"status": "INSUFFICIENT_HISTORY"}, direction="BUY", entry_price=100.0,
        )
