from kvr_rapid_fire.config import Settings


def assert_read_only_demo(settings: Settings) -> None:
    """Validate mode and explicit local arming before any broker execution."""
    if settings.account_mode != "DEMO":
        raise RuntimeError("ACCOUNT_MODE must be DEMO.")
    if settings.trading_enabled and not settings.execution_armed:
        raise RuntimeError(
            "Trading is enabled but execution is not armed. Set EXECUTION_ARMED=true explicitly."
        )
