from kvr_rapid_fire.instruments import (
    APPROVED_SYMBOLS,
    classify_approved_symbol,
    permitted_direction,
)


def test_execution_universe_is_exactly_three_instruments():
    assert APPROVED_SYMBOLS == {
        "XAUUSD": "GOLD",
        "EURUSD": "FOREX_MAJOR",
        "GBPUSD": "FOREX_MAJOR",
    }


def test_classifies_only_the_three_approved_instruments_with_suffixes():
    assert classify_approved_symbol("XAUUSD.a") == "GOLD"
    assert classify_approved_symbol("EURUSDm") == "FOREX_MAJOR"
    assert classify_approved_symbol("GBPUSD.pro") == "FOREX_MAJOR"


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
    for symbol in ("XAUUSD", "EURUSD", "GBPUSD"):
        assert permitted_direction(symbol, "BUY")
        assert permitted_direction(symbol, "SELL")
    assert not permitted_direction("USDJPY", "BUY")
    assert not permitted_direction("Boom 1000 Index", "BUY")
