from kvr_rapid_fire.config import Settings


def test_default_demo_lot_size_is_explicit_and_conservative():
    assert Settings().default_lot_size == 0.01


def test_virtual_capital_defaults_to_100():
    settings = Settings()
    assert settings.virtual_capital_usd == 100.0


def test_account_mode_is_normalized():
    assert Settings(account_mode="demo").account_mode == "DEMO"


def test_demo_risk_budgets_default_to_four_per_position_and_fifteen_combined():
    settings = Settings()
    assert settings.risk_per_trade == 4.0
    assert settings.max_total_open_risk == 15.0
    assert settings.max_positions_per_asset == 2
    assert settings.max_total_open_positions == 6


def test_user_values_above_kvr_safety_ceilings_load_without_startup_failure():
    settings = Settings(
        _env_file=None,
        max_total_open_risk=30.0,
        max_positions_per_asset=3,
        max_total_open_positions=9,
    )

    assert settings.max_total_open_risk == 30.0
    assert settings.max_positions_per_asset == 3
    assert settings.max_total_open_positions == 9
    assert settings.effective_max_total_open_risk == 15.0
    assert settings.effective_max_positions_per_asset == 2
    assert settings.effective_max_total_open_positions == 6
    assert {item["setting"] for item in settings.configuration_warnings} == {
        "max_total_open_risk",
        "max_positions_per_asset",
        "max_total_open_positions",
    }


def test_user_values_within_safety_ceilings_are_preserved():
    settings = Settings(
        _env_file=None,
        max_total_open_risk=8.0,
        max_positions_per_asset=1,
        max_total_open_positions=4,
        scan_interval_seconds=3,
    )

    assert settings.effective_max_total_open_risk == 8.0
    assert settings.effective_max_positions_per_asset == 1
    assert settings.effective_max_total_open_positions == 4
    assert settings.scan_interval_seconds == 3
    assert settings.configuration_warnings == []
