from kvr_rapid_fire.config import Settings


def test_virtual_capital_defaults_to_100():
    settings = Settings()
    assert settings.virtual_capital_usd == 100.0


def test_account_mode_is_normalized():
    assert Settings(account_mode="demo").account_mode == "DEMO"


def test_demo_risk_budgets_default_to_four_per_position_and_fifteen_combined():
    settings = Settings()
    assert settings.risk_per_trade == 4.0
    assert settings.max_total_open_risk == 15.0
    assert settings.max_positions_per_asset == 3


def test_demo_execution_is_armed_by_default():
    settings = Settings()
    assert settings.account_mode == "DEMO"
    assert settings.trading_enabled is True
    assert settings.execution_armed is True
    assert settings.scan_interval_seconds == 5
