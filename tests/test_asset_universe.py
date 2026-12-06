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


@pytest.mark.parametrize(("symbol", "path", "description"), [
    ("Volatility 10 Index", "Volatility Indices", "Constant volatility"),
    ("Volatility 10 (1s) Index", "Volatility Indices", "1 second ticks"),
    ("High Frequency Vol 100 Index", "High Frequency Vol Indices", "2 ticks per second"),
    ("Crash 150 Index", "Crash Boom Indices", "One drop every 150 ticks"),
    ("Boom 500 Index", "Crash Boom Indices", "One spike every 500 ticks"),
    ("Step Index 500", "Step Indices", "Fixed step size"),
    ("Jump 75 Index", "Jump Indices", "Jumps per hour"),
    ("Range Break 100 Index", "Range Break", "Range break"),
    ("DEX 600 UP Index", "DEX Indices", "Drops and spikes"),
    ("Drift Switch Index 10", "Drift Switching Indices", "Regime switching"),
    ("Multi Step 3 Index", "Multi Step Indices", "Different step sizes"),
    ("Skew Step Index 5 Up", "Skewed Step", "Gradual gains"),
    ("Trek Down Index", "Trek Indices", "Downward movements"),
    ("VolSwitch High Vol Index", "Volatility Switch Indices", "Regime-based volatility"),
    ("Snap 50 Index", "Snap Indices", "One jump every 10 ticks"),
    ("Ladder Volatility Up Index", "Laddered Volatility Indices", "Volatility increases"),
    ("Volatility Boom 400 Index", "Volatility Crash/Boom Indices", "Spike every 400 ticks"),
    ("Crash Boom Flip 150 Index", "Crash Boom Flip Indices", "Alternating large move"),
    ("Exponential Growth Index 1", "Exponential Growth Indices", "Moves by spot percentage"),
])
def test_accepts_broker_catalogue_deriv_synthetic_families(symbol, path, description):
    info = {"name": symbol, "path": f"{path}{chr(92)}{symbol}", "description": description}
    assert classify_tradable_symbol(symbol, info) == "DERIV_SYNTHETIC"


def test_rejects_synthetic_looking_name_outside_approved_deriv_path():
    info = {"name": "Volatility 75 Index", "path": f"CFD{chr(92)}Indices"}
    assert classify_tradable_symbol("Volatility 75 Index", info) is None


def test_rejects_non_synthetic_instrument_inside_other_deriv_category():
    info = {"name": "US 500", "path": f"Stock Indices{chr(92)}US 500"}
    assert classify_tradable_symbol("US 500", info) is None


def test_filter_returns_allowed_classes_and_rejected_symbols():
    rows = {
        "EURUSD": {"name": "EURUSD"},
        "XAUUSD": {"name": "XAUUSD"},
        "Volatility 75 Index": {
            "name": "Volatility 75 Index",
            "path": f"Volatility Indices{chr(92)}Volatility 75 Index",
        },
        "XTZUSD": {"name": "XTZUSD"},
    }
    allowed, classes, rejected = filter_tradable_symbols(list(rows), rows.get)
    assert allowed == ["EURUSD", "XAUUSD", "Volatility 75 Index"]
    assert classes == {
        "EURUSD": "FOREX_MAJOR",
        "XAUUSD": "GOLD",
        "Volatility 75 Index": "DERIV_SYNTHETIC",
    }
    assert rejected == ["XTZUSD"]
