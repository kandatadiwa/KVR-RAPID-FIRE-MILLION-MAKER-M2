from __future__ import annotations

import re
from typing import Any

_FOREX_MAJORS = (
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF",
    "USDCAD", "AUDUSD", "NZDUSD",
)
_CRASH_BOOM_PATHS = frozenset({
    "CRASH BOOM INDICES",
    "VOLATILITY CRASH/BOOM INDICES",
    "CRASH BOOM FLIP INDICES",
})
_BOOM_NAME = re.compile(r"\\bBOOM\\b", re.IGNORECASE)
_CRASH_NAME = re.compile(r"\\bCRASH\\b", re.IGNORECASE)


def _compact(value: str) -> str:
    return re.sub(r"[^A-Z]", "", value.upper())


def classify_tradable_symbol(symbol: str, info: dict[str, Any] | None) -> str | None:
    """Classify only the seven FX majors and Deriv Boom/Crash indices.

    Forex symbols allow broker suffixes but must begin with an exact major pair.
    Boom/Crash symbols require a recognised Deriv Crash/Boom product path and
    matching instrument name. Gold, crypto, other synthetics, CFDs and crosses
    are intentionally outside this execution universe.
    """
    if not symbol or info is None:
        return None

    compact = _compact(symbol)
    if any(compact.startswith(pair) for pair in _FOREX_MAJORS):
        return "FOREX_MAJOR"

    name = str(info.get("name") or symbol)
    path = str(info.get("path") or "")
    description = str(info.get("description") or "")
    category = path.partition(chr(92))[0].strip().upper()
    if category not in _CRASH_BOOM_PATHS:
        return None

    metadata = " ".join((name, symbol, description))
    has_boom = bool(_BOOM_NAME.search(metadata))
    has_crash = bool(_CRASH_NAME.search(metadata))
    if has_boom == has_crash:
        return None
    return "BOOM_INDEX" if has_boom else "CRASH_INDEX"


def direction_permitted(asset_class: str | None, direction: str) -> bool:
    """Enforce the one-way Boom/Crash rules; forex majors permit both sides."""
    normalized = direction.strip().upper()
    if asset_class == "FOREX_MAJOR":
        return normalized in {"BUY", "SELL"}
    if asset_class == "BOOM_INDEX":
        return normalized == "BUY"
    if asset_class == "CRASH_INDEX":
        return normalized == "SELL"
    return False


def filter_tradable_symbols(
    symbols: list[str], symbol_info: Any,
) -> tuple[list[str], dict[str, str], list[str]]:
    """Return the approved universe in FX-major then Boom/Crash order."""
    classes: dict[str, str] = {}
    rejected: list[str] = []
    for symbol in symbols:
        asset_class = classify_tradable_symbol(symbol, symbol_info(symbol))
        if asset_class is None:
            rejected.append(symbol)
        else:
            classes[symbol] = asset_class

    order = {"FOREX_MAJOR": 0, "BOOM_INDEX": 1, "CRASH_INDEX": 2}
    allowed = sorted(
        classes,
        key=lambda symbol: (order[classes[symbol]], symbols.index(symbol)),
    )
    return allowed, classes, rejected
