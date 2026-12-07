import pytest

from kvr_rapid_fire.asset_universe import (
    classify_tradable_symbol,
    direction_permitted,
    filter_tradable_symbols,
)


@pytest.mark.parametrize("symbol", [
    "EURUSD", "GBPUSD.a", "USDJPYm", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
])
def test_accepts_only_the_seven_forex_majors_with_broker_suffixes(symbol):
    assert classify_tradable_symbol(symbol, {"name": symbol}) == "FOREX_MAJOR"


@pytest.mark.parametrize("symbol", [
    "XAUUSD", "BTCUSD", "ETHUSD", "EURGBP", "GBPJPY", "US30", "NAS100",
])
def test_rejects_gold_crypto_crosses_and_other_cfds(symbol):
    assert classify_tradable_symbol(symbol, {"name": symbol}) is None


@pytest.mark.parametrize(("symbol", "path", "expected"), [
    ("Boom 1000 Index", "Crash Boom Indices", "BOOM_INDEX"),
    ("Boom 500 Index", "Crash Boom Indices", "BOOM_INDEX"),
    ("Crash 1000 Index", "Crash Boom Indices", "CRASH_INDEX"),
    ("Crash 500 Index", "Crash Boom Indices", "CRASH_INDEX"),
    ("Volatility Boom 400 Index", "Volatility Crash/Boom Indices", "BOOM_INDEX"),
    ("Crash Boom Flip 150 Index", "Crash Boom Flip Indices", "CRASH_INDEX"),
])
def test_accepts_boom_and_crash_families_only(symbol, path, expected):
    info = {"name": symbol, "path": f"{path}{chr(92)}{symbol}"}
    assert classify_tradable_symbol(symbol, info) == expected


@pytest.mark.parametrize(("symbol", "path"), [
    ("Volatility 75 Index", "Volatility Indices"),
    ("Step Index 500", "Step Indices"),
    ("Jump 75 Index", "Jump Indices"),
    ("Crash 150 Index", "Stock Indices"),
    ("Boom 500 Index", "Volatility Indices"),
    ("Boom Crash Flip 100", "Crash Boom Indices"),
])
def test_rejects_other_synthetics_and_unverified_paths(symbol, path):
    info = {"name": symbol, "path": f"{path}{chr(92)}{symbol}"}
    assert classify_tradable_symbol(symbol, info) is None


@pytest.mark.parametrize(("asset_class", "direction", "expected"), [
    ("FOREX_MAJOR", "BUY", True),
    ("FOREX_MAJOR", "SELL", True),
    ("BOOM_INDEX", "BUY", True),
    ("BOOM_INDEX", "SELL", False),
    ("CRASH_INDEX", "SELL", True),
    ("CRASH_INDEX", "BUY", False),
    (None, "BUY", False),
])
def test_direction_permissions(asset_class, direction, expected):
    assert direction_permitted(asset_class, direction) is expected


def test_filter_orders_forex_majors_before_boom_then_crash_and_rejects_rest():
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
        "GBPUSD": {"name": "GBPUSD"},
    }
    allowed, classes, rejected = filter_tradable_symbols(list(rows), rows.get)
    assert allowed == ["EURUSD", "GBPUSD", "Boom 500 Index", "Crash 1000 Index"]
    assert classes == {
        "Crash 1000 Index": "CRASH_INDEX",
        "EURUSD": "FOREX_MAJOR",
        "Boom 500 Index": "BOOM_INDEX",
        "GBPUSD": "FOREX_MAJOR",
    }
    assert rejected == ["XAUUSD"]
