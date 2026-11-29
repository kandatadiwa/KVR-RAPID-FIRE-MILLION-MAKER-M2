import pytest

from kvr_rapid_fire.config import Settings
from kvr_rapid_fire.safety import assert_read_only_demo


def test_demo_read_only_configuration_is_allowed():
    assert_read_only_demo(Settings(account_mode="DEMO", trading_enabled=False))


def test_real_account_mode_is_rejected():
    with pytest.raises(RuntimeError, match="DEMO"):
        assert_read_only_demo(Settings(account_mode="REAL", trading_enabled=False))


def test_trading_enabled_is_rejected_in_m1():
    with pytest.raises(RuntimeError, match="disabled"):
        assert_read_only_demo(Settings(account_mode="DEMO", trading_enabled=True))
