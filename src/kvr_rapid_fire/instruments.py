# ruff: noqa: I001
from __future__ import annotations

import re
from typing import Any


FOREX_MAJORS = frozenset({
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF",
    "USDCAD", "AUDUSD", "NZDUSD",
})
SYNTHETIC_MARKERS = (
    "BOOM", "CRASH", "VOLATILITY", "HIGHFREQUENCYVOL",
    "STEP", "RANGE", "JUMP", "DRIFT", "HYBRID", "DEX", "SKEW",
)


def normalize_symbol(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def classify_approved_symbol(symbol: str, info: dict[str, Any] | None = None) -> str | None:
    """Return GOLD, FOREX_MAJOR, or DERIV_SYNTHETIC; reject everything else."""
    normalized = normalize_symbol(symbol)
    metadata = info or {}
    name = normalize_symbol(str(metadata.get("name") or symbol))

    if normalized.startswith("XAUUSD") or name.startswith("XAUUSD"):
        return "GOLD"

    # Broker suffixes are accepted, but only the seven conventional major pairs.
    for pair in FOREX_MAJORS:
        if normalized.startswith(pair) or name.startswith(pair):
            return "FOREX_MAJOR"

    if any(marker in name or marker in normalized for marker in SYNTHETIC_MARKERS):
        return "DERIV_SYNTHETIC"
    return None


def permitted_direction(symbol: str, direction: str) -> bool:
    normalized = normalize_symbol(symbol)
    if "BOOM" in normalized:
        return direction == "BUY"
    if "CRASH" in normalized:
        return direction == "SELL"
    return direction in {"BUY", "SELL"}
