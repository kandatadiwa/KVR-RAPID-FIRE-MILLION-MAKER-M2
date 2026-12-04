from __future__ import annotations

import pytest

from kvr_rapid_fire.tick_dynamics import TickDynamicsMonitor


def quote(time_msc: int, midpoint: float, spread: float = 0.01) -> dict[str, float | int]:
    return {
        "time_msc": time_msc,
        "bid": midpoint - spread / 2,
        "ask": midpoint + spread / 2,
    }


def test_tick_dynamics_measures_upward_quote_velocity_and_activity():
    monitor = TickDynamicsMonitor()
    monitor.update("XAUUSD", quote(1_700_000_000_000, 100.0))
    monitor.update("XAUUSD", quote(1_700_000_000_500, 100.01))
    result = monitor.update("XAUUSD", quote(1_700_000_001_000, 100.03))

    assert result is not None
    assert result["status"] == "READY"
    assert result["quote_direction"] == "UP"
    assert result["price_change_bps"] == pytest.approx(3.0)
    assert result["tick_rate_per_second"] == pytest.approx(2.0)
    assert result["mid_velocity_bps_per_second"] > 0
    assert result["mid_range_bps"] > 0
    assert result["sample_count"] == 3
    assert result["measurement"] == (
        "QUOTE_MIDPOINT_DYNAMICS_NOT_AGGRESSOR_SIDE_ORDER_FLOW"
    )


def test_tick_dynamics_measures_downward_quote_velocity():
    monitor = TickDynamicsMonitor()
    monitor.update("XAUUSD", quote(1_700_000_000_000, 100.0))
    monitor.update("XAUUSD", quote(1_700_000_000_500, 99.99))
    result = monitor.update("XAUUSD", quote(1_700_000_001_000, 99.97))

    assert result is not None
    assert result["status"] == "READY"
    assert result["quote_direction"] == "DOWN"
    assert result["price_change_bps"] < 0
    assert result["mid_velocity_bps_per_second"] < 0


def test_tick_dynamics_reports_spread_expansion_against_window_median():
    monitor = TickDynamicsMonitor()
    monitor.update("EURUSD", quote(1_700_000_000_000, 1.1, 0.0001))
    monitor.update("EURUSD", quote(1_700_000_000_500, 1.1001, 0.0001))
    result = monitor.update("EURUSD", quote(1_700_000_001_000, 1.1002, 0.0002))

    assert result is not None
    assert result["spread_expansion_ratio"] == pytest.approx(2.0)


def test_tick_dynamics_warms_up_until_three_points_and_one_second():
    monitor = TickDynamicsMonitor()
    first = monitor.update("XAUUSD", quote(1_700_000_000_000, 100.0))
    second = monitor.update("XAUUSD", quote(1_700_000_000_500, 100.01))

    assert first is not None and first["status"] == "WARMING_UP"
    assert second is not None and second["status"] == "WARMING_UP"


def test_tick_dynamics_keeps_each_symbol_window_independent():
    monitor = TickDynamicsMonitor()
    monitor.update("XAUUSD", quote(1_700_000_000_000, 100.0))
    monitor.update("XAUUSD", quote(1_700_000_000_500, 100.1))
    gold = monitor.update("XAUUSD", quote(1_700_000_001_000, 100.2))
    silver = monitor.update("XAGUSD", quote(1_700_000_001_000, 30.0))

    assert gold is not None and gold["sample_count"] == 3
    assert silver is not None and silver["sample_count"] == 1
    assert silver["status"] == "WARMING_UP"


def test_tick_dynamics_ignores_duplicate_and_out_of_order_quotes():
    monitor = TickDynamicsMonitor()
    monitor.update("XAUUSD", quote(1_700_000_000_000, 100.0))
    monitor.update("XAUUSD", quote(1_700_000_000_500, 100.1))
    latest = monitor.update("XAUUSD", quote(1_700_000_001_000, 100.2))
    duplicate = monitor.update("XAUUSD", quote(1_700_000_001_000, 100.2))
    stale = monitor.update("XAUUSD", quote(1_700_000_000_750, 100.15))

    assert latest is not None
    assert duplicate == latest
    assert stale == latest
    assert monitor.snapshot("XAUUSD") == latest


def test_tick_dynamics_prunes_samples_outside_lookback_window():
    monitor = TickDynamicsMonitor(lookback_seconds=2)
    monitor.update("XAUUSD", quote(1_700_000_000_000, 100.0))
    monitor.update("XAUUSD", quote(1_700_000_001_000, 100.1))
    result = monitor.update("XAUUSD", quote(1_700_000_003_000, 100.2))

    assert result is not None
    assert result["sample_count"] == 2
    assert result["window_seconds"] == pytest.approx(2.0)


def test_tick_dynamics_caps_memory_to_max_samples():
    monitor = TickDynamicsMonitor(lookback_seconds=30, max_samples=3)
    for index in range(5):
        result = monitor.update(
            "XAUUSD",
            quote(1_700_000_000_000 + index * 500, 100.0 + index * 0.01),
        )

    assert result is not None
    assert result["sample_count"] == 3


@pytest.mark.parametrize(
    "tick",
    [
        {"time_msc": 1_700_000_000_000, "bid": 0, "ask": 1},
        {"time_msc": 1_700_000_000_000, "bid": 1, "ask": 1},
        {"time_msc": 0, "bid": 1, "ask": 2},
        {"time_msc": 1_700_000_000_000, "bid": float("nan"), "ask": 2},
    ],
)
def test_tick_dynamics_rejects_invalid_quotes(tick):
    monitor = TickDynamicsMonitor()
    assert monitor.update("XAUUSD", tick) is None


@pytest.mark.parametrize(
    ("lookback_seconds", "max_samples"),
    [(1, 10), (30, 2)],
)
def test_tick_dynamics_rejects_too_small_windows(lookback_seconds, max_samples):
    with pytest.raises(ValueError, match="too small"):
        TickDynamicsMonitor(
            lookback_seconds=lookback_seconds,
            max_samples=max_samples,
        )
