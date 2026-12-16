from kvr_rapid_fire.instruments import (
    APPROVED_SYMBOLS,
    classify_approved_symbol,
    permitted_direction,
)


def test_execution_universe_contains_exactly_six_selected_instruments():
    assert APPROVED_SYMBOLS == {
        "XAUUSD": "GOLD",
        "XAUUSDMICRO": "GOLD",
        "EURUSD": "FOREX_MAJOR",
        "EURUSDMICRO": "FOREX_MAJOR",
        "GBPUSD": "FOREX_MAJOR",
        "GBPUSDMICRO": "FOREX_MAJOR",
    }


def test_classifies_six_approved_symbols_and_broker_suffixes():
    for symbol in (
        "XAUUSD", "XAUUSDmicro", "XAUUSD.a",
        "EURUSD", "EURUSDmicro", "EURUSD.pro",
        "GBPUSD", "GBPUSDmicro", "GBPUSD.a",
    ):
        assert classify_approved_symbol(symbol) is not None


def test_rejects_other_forex_majors_and_all_synthetics():
    for symbol in (
        "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
        "Boom 1000 Index", "Crash 500 Index", "Volatility 75 Index",
        "Step Index 200", "Jump 50 Index",
    ):
        assert classify_approved_symbol(symbol) is None


def test_rejects_equities_and_unapproved_indices():
    assert classify_approved_symbol("AAPL.OQ") is None
    assert classify_approved_symbol("Germany 40") is None
    assert classify_approved_symbol("US500") is None


def test_both_directions_are_allowed_only_on_approved_assets():
    for symbol in (
        "XAUUSD", "XAUUSDmicro", "EURUSD", "EURUSDmicro",
        "GBPUSD", "GBPUSDmicro",
    ):
        assert permitted_direction(symbol, "BUY")
        assert permitted_direction(symbol, "SELL")
    assert not permitted_direction("USDJPY", "BUY")
    assert not permitted_direction("Boom 1000 Index", "BUY")
