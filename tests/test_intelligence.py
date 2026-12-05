from datetime import UTC, datetime

from kvr_rapid_fire.intelligence import (
    assess_symbol,
    atr,
    ema,
    rank_assessments,
    validate_ohlc_history,
)


def make_bars(count=240, trend=0.08, step_seconds=60):
    rows = []
    price = 100.0
    for index in range(count):
        previous = price
        price += trend
        rows.append({"time": (index + 1) * step_seconds, "open": previous, "high": max(previous, price) + 0.04,  # noqa: E501
                     "low": min(previous, price) - 0.04, "close": price,
                     "tick_volume": 100, "spread": 1, "real_volume": 0})
    return rows


INFO = {"trade_mode": "FULL", "tick_size": 0.01, "tick_value": 1.0,
        "volume_min": 0.01, "volume_step": 0.01}
TICK = {"bid": 119.0, "ask": 119.01,
        "time_msc": int(datetime.now(UTC).timestamp() * 1000)}


def test_ema_calculation():
    assert round(ema([1.0, 2.0, 3.0], 2), 4) == 2.5556


def test_atr_is_positive():
    assert atr(make_bars(), 14) > 0


def test_strong_uptrend_is_eligible_buy():
    result = assess_symbol("TEST", INFO, TICK, make_bars(), higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    assert result.eligible is True
    assert result.direction == "BUY"
    assert result.regime == "M15_BIAS_M5_EMA_DIRECTION"
    assert result.setup is True
    assert result.reason == "M5_EMA_ENTRY_M15_BIAS_ALIGNED"
    assert result.stop_loss == 0.0
    assert result.take_profit > result.entry_price


def test_wide_spread_is_no_longer_a_strategy_gate():
    result = assess_symbol("WIDE", INFO, {**TICK, "ask": 120.0}, make_bars(), higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    assert result.eligible is True
    assert result.setup is True


def test_disabled_symbol_is_rejected():
    info = {**INFO, "trade_mode": "DISABLED"}
    result = assess_symbol("OFF", info, TICK, make_bars(), higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    assert result.reason == "TRADE_MODE_DISABLED"


def test_insufficient_history_is_rejected():
    result = assess_symbol("SHORT", INFO, {**TICK, "bid": 105.0, "ask": 105.01}, make_bars(30), higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    assert result.reason == "INSUFFICIENT_M5_HISTORY"


def test_ranking_puts_eligible_opportunities_first():
    good = assess_symbol("GOOD", INFO, TICK, make_bars(), higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    bad = assess_symbol(
        "BAD", {**INFO, "trade_mode": "LONG_ONLY"}, TICK, make_bars(trend=-0.08),
        higher_timeframe_bars=make_bars(trend=-0.08, step_seconds=900),
    )
    assert rank_assessments([bad, good])[0].symbol == "GOOD"


def test_stale_tick_is_rejected():
    stale = {**TICK, "time_msc": 1}
    result = assess_symbol("STALE", INFO, stale, make_bars(), higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    assert result.reason == "STALE_OR_INVALID_TICK"


def test_long_only_symbol_rejects_sell_direction():
    down_bars = make_bars(trend=-0.08)
    info = {**INFO, "trade_mode": "LONG_ONLY"}
    result = assess_symbol("LONG", info, {**TICK, "ask": 119.001}, down_bars, higher_timeframe_bars=make_bars(trend=-0.08, step_seconds=900))  # noqa: E501
    assert result.direction == "SELL"
    assert result.eligible is False
    assert result.reason == "DIRECTION_NOT_PERMITTED_BY_BROKER"



def test_rejects_impossible_ohlc_bar():
    bars = make_bars()
    bars[-1] = {**bars[-1], "high": bars[-1]["close"] - 1.0}
    result = assess_symbol("BAD_OHLC", INFO, TICK, bars, higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    assert result.eligible is False
    assert result.reason == "INVALID_OHLC_HISTORY"


def test_rejects_non_finite_ohlc_value():
    bars = make_bars()
    bars[-1] = {**bars[-1], "low": float("nan")}
    assert validate_ohlc_history(bars) == "INVALID_OHLC_HISTORY"


def test_rejects_duplicate_or_out_of_order_bar_timestamps():
    bars = make_bars()
    bars[-1] = {**bars[-1], "time": bars[-2]["time"]}
    result = assess_symbol("DUPLICATE_TIME", INFO, TICK, bars, higher_timeframe_bars=make_bars(step_seconds=900))  # noqa: E501
    assert result.eligible is False
    assert result.reason == "NON_CHRONOLOGICAL_HISTORY"


def test_accepts_valid_ordered_ohlc_history():
    assert validate_ohlc_history(make_bars()) is None


def test_m5_entry_is_blocked_when_m15_bias_conflicts():
    result = assess_symbol("CONFLICT", INFO, TICK, make_bars(), higher_timeframe_bars=make_bars(trend=-0.08, step_seconds=900))  # noqa: E501
    assert result.direction == "BUY"
    assert result.setup is False
    assert result.reason == "M5_M15_BIAS_CONFLICT"


def test_m15_history_is_required_for_entry():
    result = assess_symbol("NO_M15", INFO, TICK, make_bars(), higher_timeframe_bars=[])
    assert result.setup is False
    assert result.reason == "INSUFFICIENT_M15_HISTORY"
