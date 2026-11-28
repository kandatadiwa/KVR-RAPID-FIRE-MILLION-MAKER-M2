from kvr_rapid_fire.config import Settings


def assert_read_only_demo(settings: Settings) -> None:
    if settings.account_mode != "DEMO":
        raise RuntimeError("ACCOUNT_MODE must be DEMO.")
    if settings.trading_enabled:
        raise RuntimeError("Trading is disabled in M1. TRADING_ENABLED must be false.")
