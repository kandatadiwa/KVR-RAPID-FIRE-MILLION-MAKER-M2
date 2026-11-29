import pytest

from kvr_rapid_fire.config import Settings
from kvr_rapid_fire.safety import assert_read_only_demo


def test_demo_read_only_configuration_is_allowed():
    assert_read_only_demo(Settings(account_mode="DEMO", trading_enabled=False))


def test_real_account_mode_is_rejected():
    with pytest.raises(RuntimeError, match="DEMO"):
        assert_read_only_demo(Settings(account_mode="REAL", trading_enabled=False))


def test_trading_enabled_requires_explicit_execution_arm():
    with pytest.raises(RuntimeError, match="not armed"):
        assert_read_only_demo(Settings(
            account_mode="DEMO", trading_enabled=True, execution_armed=False
        ))


def test_demo_auto_execution_is_allowed_only_when_explicitly_armed():
    assert_read_only_demo(Settings(
        account_mode="DEMO", trading_enabled=True, execution_armed=True
    ))
