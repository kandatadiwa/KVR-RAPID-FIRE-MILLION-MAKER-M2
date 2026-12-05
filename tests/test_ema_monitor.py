from kvr_rapid_fire.ema_monitor import EMATouchMonitor


def test_live_quote_detects_touch_with_volatility_scaled_tolerance():
    monitor = EMATouchMonitor()
    result = monitor.update(
        "XAUUSD", {"bid": 100.0, "ask": 100.02},
        {"ema9": 100.01, "ema21": 99.0, "ema50": 98.0},
        atr_value=1.0, tick_size=0.01,
    )
    assert result[0]["ema"] == "EMA9"
    assert result[0]["event"] == "TOUCH"
    assert result[1]["event"] == "CLEAR"


def test_live_quote_detects_approach_without_claiming_touch():
    monitor = EMATouchMonitor()
    result = monitor.update(
        "XAUUSD", {"bid": 100.10, "ask": 100.12},
        {"ema9": 100.0, "ema21": 99.0, "ema50": 98.0},
        atr_value=1.0, tick_size=0.01,
    )
    assert result[0]["event"] == "APPROACH"


def test_live_quote_detects_cross_up_and_cross_down():
    monitor = EMATouchMonitor()
    levels = {"ema9": 100.0, "ema21": 99.0, "ema50": 98.0}
    monitor.update("XAUUSD", {"bid": 99.90, "ask": 99.92}, levels, 1.0, 0.01)
    crossed_up = monitor.update(
        "XAUUSD", {"bid": 100.10, "ask": 100.12}, levels, 1.0, 0.01
    )
    assert crossed_up[0]["event"] == "CROSS_UP"
    crossed_down = monitor.update(
        "XAUUSD", {"bid": 99.90, "ask": 99.92}, levels, 1.0, 0.01
    )
    assert crossed_down[0]["event"] == "CROSS_DOWN"


def test_monitor_keeps_symbol_state_independent():
    monitor = EMATouchMonitor()
    levels = {"ema9": 100.0, "ema21": 99.0, "ema50": 98.0}
    monitor.update("XAUUSD", {"bid": 99.9, "ask": 99.92}, levels, 1.0, 0.01)
    other = monitor.update(
        "XAGUSD", {"bid": 100.1, "ask": 100.12}, levels, 1.0, 0.01
    )
    assert other[0]["event"] == "APPROACH"


def _sample(monitor, price):
    return monitor.update(
        "XAUUSD",
        {"bid": price - 0.01, "ask": price + 0.01},
        {"ema9": 100.0, "ema21": 90.0, "ema50": 80.0},
        atr_value=1.0,
        tick_size=0.01,
    )[0]


def test_rejection_requires_two_confirming_samples_away_from_ema():
    monitor = EMATouchMonitor()
    touched = _sample(monitor, 99.99)
    assert touched["reaction_state"] == "PENDING"
    assert touched["origin_side"] == "BELOW"

    first = _sample(monitor, 99.85)
    assert first["reaction_state"] == "PENDING"
    confirmed = _sample(monitor, 99.84)
    assert confirmed["reaction_state"] == "REJECTION_CONFIRMED"
    assert confirmed["reaction_direction"] == "DOWN"


def test_penetration_then_reclaim_requires_separate_confirmations():
    monitor = EMATouchMonitor()
    _sample(monitor, 100.01)
    _sample(monitor, 99.85)
    penetrated = _sample(monitor, 99.84)
    assert penetrated["reaction_state"] == "PENETRATION_CONFIRMED"
    assert penetrated["reaction_direction"] == "DOWN"

    _sample(monitor, 100.15)
    reclaimed = _sample(monitor, 100.16)
    assert reclaimed["reaction_state"] == "RECLAIM_CONFIRMED"
    assert reclaimed["reaction_direction"] == "UP"


def test_absorption_is_not_claimed_without_order_flow_data():
    monitor = EMATouchMonitor()
    result = _sample(monitor, 99.99)
    assert result["absorption_assessment"] == "UNAVAILABLE_QUOTE_ONLY"


def test_repeated_touch_count_increments_on_distinct_returns_to_touch_band():
    monitor = EMATouchMonitor()
    first = _sample(monitor, 99.99)
    assert first["touch_count"] == 1
    _sample(monitor, 99.80)
    second = _sample(monitor, 99.99)
    assert second["touch_count"] == 2


def test_changed_m1_ema_level_does_not_fabricate_a_price_cross_or_reaction():
    monitor = EMATouchMonitor()
    before_update = monitor.update(
        "XAUUSD",
        {"bid": 99.94, "ask": 99.96},
        {"ema9": 100.0, "ema21": 99.0, "ema50": 98.0},
        atr_value=1.0,
        tick_size=0.01,
    )[0]
    assert before_update["event"] == "APPROACH"

    # Price is unchanged; only the completed-candle EMA has moved beneath it.
    level_update = monitor.update(
        "XAUUSD",
        {"bid": 99.94, "ask": 99.96},
        {"ema9": 99.90, "ema21": 99.0, "ema50": 98.0},
        atr_value=1.0,
        tick_size=0.01,
    )[0]
    assert level_update["event"] == "EMA_LEVEL_UPDATE"
    assert level_update["reaction_state"] == "NONE"
    assert level_update["reaction_phase"] == "IDLE"
    assert level_update["touch_count"] == 0

    stable_level = monitor.update(
        "XAUUSD",
        {"bid": 99.90, "ask": 99.92},
        {"ema9": 99.90, "ema21": 99.0, "ema50": 98.0},
        atr_value=1.0,
        tick_size=0.01,
    )[0]
    assert stable_level["event"] == "TOUCH"
    assert stable_level["reaction_state"] == "PENDING"
