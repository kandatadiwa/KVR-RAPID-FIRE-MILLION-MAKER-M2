from __future__ import annotations

import re
from typing import Any

_FOREX_MAJORS = (
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF",
    "USDCAD", "AUDUSD", "NZDUSD",
)
_GOLD_SYMBOLS = ("XAUUSD", "GOLD")
_SYNTHETIC_PATH_MARKERS = (
    "SYNTHETIC", "DERIVED", "VOLATILITY", "CRASH BOOM",
    "STEP INDICES", "JUMP INDICES", "RANGE BREAK",
    "DAILY RESET", "HYBRID INDICES", "DEX",
)
_BOOM_NAME = re.compile(r"\\bBOOM\\b", re.IGNORECASE)
_CRASH_NAME = re.compile(r"\\bCRASH\\b", re.IGNORECASE)


def _compact(value: str) -> str:
    return re.sub(r"[^A-Z]", "", value.upper())


def classify_tradable_symbol(symbol: str, info: dict[str, Any] | None) -> str | None:
    """Classify Gold, seven FX majors and Deriv synthetic indices.

    Broker suffixes are allowed for known FX and Gold symbols. Synthetic
    instruments are recognised from their MT5 category/path metadata. Pure
    Boom and Crash products receive their own directional classes; other
    synthetic families are permitted in either direction.
    """
    if not symbol or info is None:
        return None

    compact = _compact(symbol)
    if any(compact.startswith(pair) for pair in _FOREX_MAJORS):
        return "FOREX_MAJOR"
    if any(compact.startswith(gold) for gold in _GOLD_SYMBOLS):
        return "GOLD"

    name = str(info.get("name") or symbol)
    path = str(info.get("path") or "")
    description = str(info.get("description") or "")
    metadata = " ".join((name, symbol, description))
    upper_path = path.upper()
    if not any(marker in upper_path for marker in _SYNTHETIC_PATH_MARKERS):
        return None

    has_boom = bool(_BOOM_NAME.search(metadata))
    has_crash = bool(_CRASH_NAME.search(metadata))
    # Mixed/flip products are not unambiguously Boom-only or Crash-only.
    if has_boom and has_crash:
        return None
    if has_boom:
        return "BOOM_INDEX"
    if has_crash:
        return "CRASH_INDEX"
    return "DERIV_SYNTHETIC"


def direction_permitted(asset_class: str | None, direction: str) -> bool:
    """Enforce Boom BUY-only and Crash SELL-only; other approved classes are two-way."""
    normalized = direction.strip().upper()
    if asset_class in {"FOREX_MAJOR", "GOLD", "DERIV_SYNTHETIC"}:
        return normalized in {"BUY", "SELL"}
    if asset_class == "BOOM_INDEX":
        return normalized == "BUY"
    if asset_class == "CRASH_INDEX":
        return normalized == "SELL"
    return False


def filter_tradable_symbols(
    symbols: list[str], symbol_info: Any,
) -> tuple[list[str], dict[str, str], list[str]]:
    """Return Gold/FX first, then Boom/Crash and other Deriv synthetics."""
    classes: dict[str, str] = {}
    rejected: list[str] = []
    for symbol in symbols:
        asset_class = classify_tradable_symbol(symbol, symbol_info(symbol))
        if asset_class is None:
            rejected.append(symbol)
        else:
            classes[symbol] = asset_class

    order = {
        "GOLD": 0, "FOREX_MAJOR": 1, "BOOM_INDEX": 2,
        "CRASH_INDEX": 3, "DERIV_SYNTHETIC": 4,
    }
    allowed = sorted(
        classes,
        key=lambda symbol: (order[classes[symbol]], symbols.index(symbol)),
    )
    return allowed, classes, rejected
