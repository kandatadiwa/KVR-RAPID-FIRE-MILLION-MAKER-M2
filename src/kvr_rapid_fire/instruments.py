# KVR's restricted DEMO execution universe: the six explicitly approved symbols.
# Broker suffixes (for example EURUSD.a) are accepted after normalization.
APPROVED_SYMBOLS = {
    "XAUUSD": "GOLD",
    "XAUUSDMICRO": "GOLD",
    "EURUSD": "FOREX_MAJOR",
    "EURUSDMICRO": "FOREX_MAJOR",
    "GBPUSD": "FOREX_MAJOR",
    "GBPUSDMICRO": "FOREX_MAJOR",
}


def normalize_symbol(value: str) -> str:
    return "".join(character for character in value.upper() if character.isalnum())


def classify_approved_symbol(
    symbol: str, info: dict[str, object] | None = None
) -> str | None:
    """Classify the six approved Gold/Forex symbols and their broker suffixes."""
    normalized = normalize_symbol(symbol)
    metadata = info or {}
    name = normalize_symbol(str(metadata.get("name") or symbol))

    for approved, category in APPROVED_SYMBOLS.items():
        if normalized == approved or normalized.startswith(approved):
            return category
        if name == approved or name.startswith(approved):
            return category
    return None


def permitted_direction(symbol: str, direction: str) -> bool:
    """Both directions are permitted on approved Gold and Forex symbols."""
    return (
        classify_approved_symbol(symbol) is not None
        and direction in {"BUY", "SELL"}
    )
