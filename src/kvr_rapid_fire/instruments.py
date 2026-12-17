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


def _is_gold_symbol(value: str) -> bool:
    """Recognise XAUUSD and broker aliases such as GOLD / GOLDmicro."""
    normalized = normalize_symbol(value)
    return (
        normalized.startswith("XAUUSD")
        or normalized == "GOLD"
        or normalized == "GOLDM"
        or normalized.startswith("GOLDMICRO")
    )


def classify_approved_symbol(symbol: str, info: dict[str, Any] | None = None) -> str | None:
    """Return GOLD, FOREX_MAJOR, or DERIV_SYNTHETIC; reject everything else."""
    normalized = normalize_symbol(symbol)
    metadata = info or {}
    name = str(metadata.get("name") or symbol)

    # MT5 brokers use both XAUUSD* and GOLD* naming conventions. Gold Micro
    # is commonly exposed as GOLDmicro, which must not be silently excluded.
    if _is_gold_symbol(symbol) or _is_gold_symbol(name):
        return "GOLD"

    # Broker suffixes are accepted, but only the seven conventional major pairs.
    for pair in FOREX_MAJORS:
        if normalized.startswith(pair) or normalize_symbol(name).startswith(pair):
            return "FOREX_MAJOR"

    normalized_name = normalize_symbol(name)
    if any(
        marker in normalized_name or marker in normalized
        for marker in SYNTHETIC_MARKERS
    ):
        return "DERIV_SYNTHETIC"
    return None


def permitted_direction(symbol: str, direction: str) -> bool:
    normalized = normalize_symbol(symbol)
    if "BOOM" in normalized:
        return direction == "BUY"
    if "CRASH" in normalized:
        return direction == "SELL"
    return direction in {"BUY", "SELL"}
