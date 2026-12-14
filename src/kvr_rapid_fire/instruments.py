from __future__ import annotations

import re
from typing import Any


# KVR's deliberately restricted execution universe: exactly three instruments.
# Broker suffixes (for example EURUSD.a) are accepted after normalization.
APPROVED_SYMBOLS = {
    "XAUUSD": "GOLD",
    "EURUSD": "FOREX_MAJOR",
    "GBPUSD": "FOREX_MAJOR",
}


def normalize_symbol(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def classify_approved_symbol(symbol: str, info: dict[str, Any] | None = None) -> str | None:
    """Classify only XAUUSD, EURUSD and GBPUSD; reject every other instrument."""
    normalized = normalize_symbol(symbol)
    metadata = info or {}
    name = normalize_symbol(str(metadata.get("name") or symbol))

    for approved, category in APPROVED_SYMBOLS.items():
        if normalized.startswith(approved) or name.startswith(approved):
            return category
    return None


def permitted_direction(symbol: str, direction: str) -> bool:
    """Both directions are permitted on the three approved instruments."""
    return (
        classify_approved_symbol(symbol) is not None
        and direction in {"BUY", "SELL"}
    )
