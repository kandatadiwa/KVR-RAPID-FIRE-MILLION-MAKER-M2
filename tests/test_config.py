from kvr_rapid_fire.config import Settings


def test_virtual_capital_defaults_to_100():
    settings = Settings()
    assert settings.virtual_capital_usd == 100.0


def test_account_mode_is_normalized():
    assert Settings(account_mode="demo").account_mode == "DEMO"
