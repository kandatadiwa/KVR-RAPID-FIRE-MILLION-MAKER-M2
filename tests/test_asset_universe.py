import pytest

from kvr_rapid_fire.asset_universe import (
    classify_tradable_symbol,
    direction_permitted,
    filter_tradable_symbols,
)


@pytest.mark.parametrize("symbol", [
    "EURUSD", "GBPUSD.a", "USDJPYm", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
])
def test_accepts_seven_forex_majors_with_broker_suffixes(symbol):
    assert classify_tradable_symbol(symbol, {"name": symbol}) == "FOREX_MAJOR"


@pytest.mark.parametrize("symbol", ["XAUUSD", "XAUUSD.a", "GOLD"])
def test_accepts_gold_symbols(symbol):
    assert classify_tradable_symbol(symbol, {"name": symbol}) == "GOLD"


@pytest.mark.parametrize(("symbol", "path"), [
    ("Volatility 75 Index", "Volatility Indices"),
    ("Volatility 100 (1s) Index", "Volatility Indices"),
    ("Step Index 500", "Step Indices"),
    ("Jump 75 Index", "Jump Indices"),
    ("Range Break 100 Index", "Range Break Indices"),
    ("Daily Reset 10 Index", "Daily Reset Indices"),
])
def test_accepts_other_deriv_synthetics(symbol, path):
    info = {"name": symbol, "path": f"{path}{chr(92)}{symbol}"}
    assert classify_tradable_symbol(symbol, info) == "DERIV_SYNTHETIC"


@pytest.mark.parametrize(("symbol", "path", "expected"), [
    ("Boom 1000 Index", "Crash Boom Indices", "BOOM_INDEX"),
    ("Boom 500 Index", "Crash Boom Indices", "BOOM_INDEX"),
    ("Crash 1000 Index", "Crash Boom Indices", "CRASH_INDEX"),
    ("Crash 500 Index", "Crash Boom Indices", "CRASH_INDEX"),
    ("Volatility Boom 400 Index", "Volatility Crash/Boom Indices", "BOOM_INDEX"),
])
def test_classifies_boom_and_crash_directional_families(symbol, path, expected):
    info = {"name": symbol, "path": f"{path}{chr(92)}{symbol}"}
    assert classify_tradable_symbol(symbol, info) == expected


@pytest.mark.parametrize(("symbol", "path"), [
    ("BTCUSD", "Crypto"),
    ("ETHUSD", "Crypto"),
    ("EURGBP", "Forex"),
    ("GBPJPY", "Forex"),
    ("US30", "Stock Indices"),
    ("NAS100", "Stock Indices"),
    ("Boom Crash Flip 100", "Crash Boom Indices"),
])
def test_rejects_nonapproved_or_mixed_direction_products(symbol, path):
    info = {"name": symbol, "path": f"{path}{chr(92)}{symbol}"}
    assert classify_tradable_symbol(symbol, info) is None


@pytest.mark.parametrize(("asset_class", "direction", "expected"), [
    ("FOREX_MAJOR", "BUY", True),
    ("FOREX_MAJOR", "SELL", True),
    ("GOLD", "BUY", True),
    ("GOLD", "SELL", True),
    ("DERIV_SYNTHETIC", "BUY", True),
    ("DERIV_SYNTHETIC", "SELL", True),
    ("BOOM_INDEX", "BUY", True),
    ("BOOM_INDEX", "SELL", False),
    ("CRASH_INDEX", "SELL", True),
    ("CRASH_INDEX", "BUY", False),
    (None, "BUY", False),
])
def test_direction_permissions(asset_class, direction, expected):
    assert direction_permitted(asset_class, direction) is expected


def test_filter_orders_gold_forex_boom_crash_and_other_synthetics():
    rows = {
        "Crash 1000 Index": {
            "name": "Crash 1000 Index",
            "path": f"Crash Boom Indices{chr(92)}Crash 1000 Index",
        },
        "EURUSD": {"name": "EURUSD"},
        "Boom 500 Index": {
            "name": "Boom 500 Index",
            "path": f"Crash Boom Indices{chr(92)}Boom 500 Index",
        },
        "XAUUSD": {"name": "XAUUSD"},
        "Volatility 75 Index": {
            "name": "Volatility 75 Index",
            "path": f"Volatility Indices{chr(92)}Volatility 75 Index",
        },
        "GBPUSD": {"name": "GBPUSD"},
        "EURGBP": {"name": "EURGBP"},
    }
    allowed, classes, rejected = filter_tradable_symbols(list(rows), rows.get)
    assert allowed == [
        "XAUUSD", "EURUSD", "GBPUSD", "Boom 500 Index",
        "Crash 1000 Index", "Volatility 75 Index",
    ]
    assert classes["XAUUSD"] == "GOLD"
    assert classes["Volatility 75 Index"] == "DERIV_SYNTHETIC"
    assert rejected == ["EURGBP"]
