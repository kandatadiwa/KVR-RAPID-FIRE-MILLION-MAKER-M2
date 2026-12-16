from kvr_rapid_fire.instruments import classify_approved_symbol, permitted_direction


def test_classifies_gold_and_major_forex_with_broker_suffixes():
    assert classify_approved_symbol("XAUUSD.a") == "GOLD"
    assert classify_approved_symbol("EURUSDm") == "FOREX_MAJOR"
    assert classify_approved_symbol("USDJPY") == "FOREX_MAJOR"


def test_classifies_gold_broker_aliases_including_gold_micro():
    assert classify_approved_symbol("GOLD") == "GOLD"
    assert classify_approved_symbol("GOLDmicro") == "GOLD"
    assert classify_approved_symbol("GOLD.micro") == "GOLD"
    assert classify_approved_symbol("GOLDm") == "GOLD"
    assert classify_approved_symbol("XAUUSDmicro") == "GOLD"


def test_classifies_gold_using_broker_symbol_metadata_name():
    assert classify_approved_symbol("broker-symbol-1", {"name": "GOLDmicro"}) == "GOLD"
    assert classify_approved_symbol("broker-symbol-2", {"name": "XAUUSD.a"}) == "GOLD"


def test_classifies_deriv_synthetic_families():
    for symbol in (
        "Boom 1000 Index", "Crash 500 Index", "Volatility 75 Index",
        "Step Index 200", "Jump 50 Index", "High Frequency Vol 25 Index",
    ):
        assert classify_approved_symbol(symbol) == "DERIV_SYNTHETIC"


def test_rejects_equities_and_unapproved_indices():
    assert classify_approved_symbol("AAPL.OQ") is None
    assert classify_approved_symbol("Germany 40") is None
    assert classify_approved_symbol("US500") is None


def test_boom_and_crash_direction_restrictions():
    assert permitted_direction("Boom 1000 Index", "BUY")
    assert not permitted_direction("Boom 1000 Index", "SELL")
    assert permitted_direction("Crash 500 Index", "SELL")
    assert not permitted_direction("Crash 500 Index", "BUY")


def test_other_approved_instruments_allow_both_directions():
    assert permitted_direction("Volatility 75 Index", "BUY")
    assert permitted_direction("Volatility 75 Index", "SELL")
    assert permitted_direction("EURUSD", "BUY")
    assert permitted_direction("EURUSD", "SELL")
