from kvr_rapid_fire.entry_engines import (
    evaluate_all_engines,
    evaluate_ema_touch_reject,
    evaluate_first_red_point,
    evaluate_lsrc,
)


def trending_bars(count=80):
    bars = []
    for index in range(count):
        close = 100.0 + index * 0.1
        bars.append({
            "time": 1_700_000_000 + index * 60,
            "open": close - 0.05,
            "high": close + 0.12,
            "low": close - 0.12,
            "close": close,
        })
    return bars


def lsrc_buy_bars():
    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.0,
    } for index in range(80)]
    bars[-3] = {**bars[-3], "low": 98.5, "high": 100.5, "close": 99.5}
    bars[-2] = {**bars[-2], "open": 99.5, "high": 100.5, "low": 99.2, "close": 100.2}
    bars[-1] = {**bars[-1], "open": 100.2, "high": 101.0, "low": 100.1, "close": 100.8}
    return bars


def test_engine_a_detects_completed_ema9_touch_and_bullish_rejection():
    bars = trending_bars()
    # Pull the trigger candle's wick into the pre-trigger EMA9 area.
    from kvr_rapid_fire.intelligence import ema
    reference = ema([row["close"] for row in bars[:-1]], 9)
    bars[-1]["low"] = reference - 0.01
    bars[-1]["close"] = reference + 0.08
    bars[-1]["high"] = reference + 0.12
    bars[-1]["open"] = reference + 0.02

    signal = evaluate_ema_touch_reject("EURUSD", bars)
    assert signal.engine == "A"
    assert signal.status == "READY"
    assert signal.direction == "BUY"
    assert signal.reason == "EMA9_TOUCH_BULLISH_REJECTION"
    assert signal.stop_loss < signal.entry_price
    assert signal.take_profit > signal.entry_price


def test_engine_a_waits_without_an_ema_touch_rejection():
    signal = evaluate_ema_touch_reject("EURUSD", trending_bars())
    assert signal.status == "WAIT"
    assert signal.reason == "NO_VALID_BULLISH_EMA9_REJECTION"


def test_engine_c_requires_sweep_reclaim_and_structure_break():
    signal = evaluate_lsrc("XAUUSD", lsrc_buy_bars())
    assert signal.engine == "C"
    assert signal.status == "READY"
    assert signal.variant == "C2"
    assert signal.direction == "BUY"
    assert signal.reason == "LSRC_SWEEP_RECLAIM_STRUCTURE_BREAK"
    assert signal.stop_loss < signal.entry_price
    assert signal.take_profit > signal.entry_price


def test_engine_c_labels_basic_reclaim_research_only_until_break():
    bars = lsrc_buy_bars()
    bars[-1]["high"] = 100.4
    bars[-1]["close"] = 100.3
    signal = evaluate_lsrc("XAUUSD", bars)
    assert signal.status == "RESEARCH_ONLY"
    assert signal.variant == "C1"
    assert signal.reason == "LSRC_BASIC_RECLAIM_AWAITING_STRUCTURE_BREAK"


def test_engine_b_detects_first_red_pullback_and_bullish_continuation():
    bars = trending_bars()
    bars[-3] = {**bars[-3], "open": 107.35, "high": 107.65, "low": 107.30, "close": 107.60}
    bars[-2] = {**bars[-2], "open": 107.65, "high": 107.70, "low": 107.40, "close": 107.50}
    bars[-1] = {**bars[-1], "open": 107.55, "high": 107.95, "low": 107.50, "close": 107.90}
    signal = evaluate_first_red_point("GBPUSD", bars)
    assert signal.engine == "B"
    assert signal.status == "READY"
    assert signal.variant == "B1"
    assert signal.direction == "BUY"
    assert signal.reason == "FIRST_RED_PULLBACK_HIGH_BREAK"
    assert signal.stop_loss < signal.entry_price
    assert signal.take_profit > signal.entry_price


def test_engine_b_detects_first_green_pullback_and_bearish_continuation():
    bars = []
    for index in range(80):
        close = 200.0 - index * 0.1
        bars.append({
            "time": 1_700_000_000 + index * 60,
            "open": close + 0.05,
            "high": close + 0.12,
            "low": close - 0.12,
            "close": close,
        })
    bars[-3] = {**bars[-3], "open": 192.75, "high": 192.80, "low": 192.45, "close": 192.50}
    bars[-2] = {**bars[-2], "open": 192.45, "high": 192.70, "low": 192.40, "close": 192.65}
    bars[-1] = {**bars[-1], "open": 192.60, "high": 192.65, "low": 192.20, "close": 192.25}
    signal = evaluate_first_red_point("GBPUSD", bars)
    assert signal.engine == "B"
    assert signal.status == "READY"
    assert signal.variant == "B1"
    assert signal.direction == "SELL"
    assert signal.reason == "FIRST_GREEN_PULLBACK_LOW_BREAK"
    assert signal.stop_loss > signal.entry_price
    assert signal.take_profit < signal.entry_price


def test_all_three_engines_return_separate_attributed_results():
    signals = evaluate_all_engines("GBPUSD", trending_bars())
    assert [signal.engine for signal in signals] == ["A", "B", "C"]



def lsrc_sell_bars():
    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 200.0,
        "high": 201.0,
        "low": 199.0,
        "close": 200.0,
    } for index in range(80)]
    bars[-3] = {**bars[-3], "high": 201.5, "low": 199.5, "close": 200.5}
    bars[-2] = {**bars[-2], "open": 200.5, "high": 200.8, "low": 199.5, "close": 199.8}
    bars[-1] = {**bars[-1], "open": 199.8, "high": 199.9, "low": 199.0, "close": 199.2}
    return bars


def test_engine_c_detects_sell_side_sweep_reclaim_and_structure_break():
    signal = evaluate_lsrc("GBPUSD", lsrc_sell_bars())
    assert signal.engine == "C"
    assert signal.status == "READY"
    assert signal.variant == "C2"
    assert signal.direction == "SELL"
    assert signal.stop_loss > signal.entry_price
    assert signal.take_profit < signal.entry_price


def test_engine_c_basic_sell_reclaim_stays_research_only():
    bars = lsrc_sell_bars()
    bars[-1]["low"] = 199.6
    bars[-1]["close"] = 199.7
    signal = evaluate_lsrc("GBPUSD", bars)
    assert signal.status == "RESEARCH_ONLY"
    assert signal.variant == "C1"
    assert signal.direction == "SELL"


def test_engine_c_confirmation_must_be_after_reclaim():
    bars = lsrc_buy_bars()
    bars[-1]["close"] = bars[-2]["high"]
    signal = evaluate_lsrc("XAUUSD", bars)
    assert signal.status != "READY"


def test_engine_a_detects_completed_ema9_touch_and_bearish_rejection():
    bars = []
    for index in range(80):
        close = 100.0 - index * 0.1
        bars.append({
            "time": 1_700_000_000 + index * 60,
            "open": close + 0.05,
            "high": close + 0.12,
            "low": close - 0.12,
            "close": close,
        })
    from kvr_rapid_fire.intelligence import ema
    reference = ema([row["close"] for row in bars[:-1]], 9)
    bars[-1]["high"] = reference + 0.01
    bars[-1]["open"] = reference - 0.02
    bars[-1]["close"] = reference - 0.08
    bars[-1]["low"] = reference - 0.12

    signal = evaluate_ema_touch_reject("EURUSD", bars)
    assert signal.status == "READY"
    assert signal.direction == "SELL"
    assert signal.reason == "EMA9_TOUCH_BEARISH_REJECTION"
    assert signal.stop_loss > signal.entry_price
    assert signal.take_profit < signal.entry_price


def test_engine_a_rejects_flat_ema_structure():
    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 100.0,
        "high": 100.1,
        "low": 99.9,
        "close": 100.0,
    } for index in range(80)]
    signal = evaluate_ema_touch_reject("GBPUSD", bars)
    assert signal.status == "WAIT"
    assert signal.reason == "EMA_TREND_NOT_ALIGNED"
