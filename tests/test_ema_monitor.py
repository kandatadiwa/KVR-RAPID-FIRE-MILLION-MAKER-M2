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
