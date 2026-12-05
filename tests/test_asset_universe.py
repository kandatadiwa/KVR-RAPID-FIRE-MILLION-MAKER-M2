import pytest

from kvr_rapid_fire.asset_universe import (
    classify_tradable_symbol,
    filter_tradable_symbols,
)


@pytest.mark.parametrize("symbol", [
    "EURUSD", "GBPUSD.a", "USDJPYm", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
])
def test_accepts_forex_majors_with_broker_suffixes(symbol):
    assert classify_tradable_symbol(symbol, {"name": symbol}) == "FOREX_MAJOR"


@pytest.mark.parametrize(("symbol", "asset_class"), [
    ("XAUUSD", "GOLD"), ("XAUUSDm", "GOLD"),
    ("BTCUSD", "BITCOIN"), ("BTCUSD.a", "BITCOIN"),
])
def test_accepts_gold_and_bitcoin_with_broker_suffixes(symbol, asset_class):
    assert classify_tradable_symbol(symbol, {"name": symbol}) == asset_class


@pytest.mark.parametrize("symbol", [
    "XTZUSD", "ETHUSD", "US30", "NAS100", "EURGBP", "GBPJPY",
])
def test_rejects_unapproved_symbols(symbol):
    assert classify_tradable_symbol(symbol, {"name": symbol}) is None


def test_accepts_recognised_deriv_synthetic_only_from_derived_path():
    info = {"name": "Volatility 75 Index", "path": "Derived\\Synthetics"}
    assert classify_tradable_symbol("Volatility 75 Index", info) == "DERIV_SYNTHETIC"


def test_rejects_synthetic_looking_name_without_deriv_derived_metadata():
    info = {"name": "Volatility 75 Index", "path": "CFD\\Indices"}
    assert classify_tradable_symbol("Volatility 75 Index", info) is None


def test_filter_returns_allowed_classes_and_rejected_symbols():
    rows = {
        "EURUSD": {"name": "EURUSD"},
        "XAUUSD": {"name": "XAUUSD"},
        "Volatility 75 Index": {
            "name": "Volatility 75 Index", "path": "Derived\\Synthetics",
        },
        "XTZUSD": {"name": "XTZUSD"},
    }
    allowed, classes, rejected = filter_tradable_symbols(
        list(rows), rows.get,
    )
    assert allowed == ["EURUSD", "XAUUSD", "Volatility 75 Index"]
    assert classes == {
        "EURUSD": "FOREX_MAJOR",
        "XAUUSD": "GOLD",
        "Volatility 75 Index": "DERIV_SYNTHETIC",
    }
    assert rejected == ["XTZUSD"]
