from __future__ import annotations

import re
from typing import Any

_FOREX_MAJORS = frozenset({
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF",
    "USDCAD", "AUDUSD", "NZDUSD",
})
_METALS_AND_CRYPTO = ("XAUUSD", "BTCUSD")

# Deriv MT5 exposes synthetics under product-family paths, not a universal
# "Derived" folder. Keep this an explicit category allow-list: do not accept
# arbitrary CFDs merely because their names contain words such as "Index".
_DERIV_SYNTHETIC_PATHS = frozenset({
    "VOLATILITY INDICES",
    "HIGH FREQUENCY VOL INDICES",
    "CRASH BOOM INDICES",
    "STEP INDICES",
    "JUMP INDICES",
    "RANGE BREAK",
    "DEX INDICES",
    "DRIFT SWITCHING INDICES",
    "MULTI STEP INDICES",
    "SKEWED STEP",
    "TREK INDICES",
    "VOLATILITY SWITCH INDICES",
    "SNAP INDICES",
    "LADDERED VOLATILITY INDICES",
    "VOLATILITY CRASH/BOOM INDICES",
    "CRASH BOOM FLIP INDICES",
    "EXPONENTIAL GROWTH INDICES",
})
_SYNTHETIC_NAME = re.compile(
    r"(?:VOLATILITY|HIGH\s*FREQUENCY\s*VOL|VOL\s*SWITCH|BOOM|CRASH|STEP|JUMP|RANGE\s*BREAK|"
    r"DRIFT\s*SWITCH|DEX|TREK|SNAP|LADDER|EXPONENTIAL\s*GROWTH)",
    re.IGNORECASE,
)


def _compact(value: str) -> str:
    return re.sub(r"[^A-Z]", "", value.upper())


def classify_tradable_symbol(symbol: str, info: dict[str, Any] | None) -> str | None:
    """Return the permitted asset class, or None for anything outside KVR's universe.

    Forex/Gold/Bitcoin allow broker suffixes but require an exact instrument prefix.
    Deriv synthetics require both an explicitly approved Deriv product-family path
    and a recognised synthetic-index name; arbitrary crypto/CFD symbols are rejected.
    """
    if not symbol or info is None:
        return None

    compact = _compact(symbol)
    for instrument in _FOREX_MAJORS:
        if compact.startswith(instrument):
            return "FOREX_MAJOR"
    for instrument in _METALS_AND_CRYPTO:
        if compact.startswith(instrument):
            return "GOLD" if instrument == "XAUUSD" else "BITCOIN"

    name = str(info.get("name") or symbol)
    path = str(info.get("path") or "")
    description = str(info.get("description") or "")
    category = path.partition(chr(92))[0].strip().upper()
    metadata = " ".join((name, symbol, description))
    if category in _DERIV_SYNTHETIC_PATHS and _SYNTHETIC_NAME.search(metadata):
        return "DERIV_SYNTHETIC"
    return None


def filter_tradable_symbols(
    symbols: list[str], symbol_info: Any,
) -> tuple[list[str], dict[str, str], list[str]]:
    """Return allowed symbols, their classes, and rejected visible symbols."""
    allowed: list[str] = []
    classes: dict[str, str] = {}
    rejected: list[str] = []
    for symbol in symbols:
        asset_class = classify_tradable_symbol(symbol, symbol_info(symbol))
        if asset_class is None:
            rejected.append(symbol)
        else:
            allowed.append(symbol)
            classes[symbol] = asset_class
    return allowed, classes, rejected
