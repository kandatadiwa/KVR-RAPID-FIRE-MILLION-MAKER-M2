from __future__ import annotations

import pytest

from kvr_rapid_fire.cross_asset import (
    build_cross_asset_intelligence,
    build_walk_forward_portfolio_intelligence,
)


def _trade(index: int, value: float, *, end_offset: int = 300) -> dict:
    timestamp = index * 60
    return {
        "time": timestamp,
        "label_end_time": timestamp + end_offset,
        "direction": "BUY",
        "net_forward_return": value,
    }


def _item(
    symbol: str,
    validation_return: float,
    trades: list[dict],
    *,
    test_start: int = 1,
    test_end: int = 100_000,
) -> dict:
    return {
        "symbol": symbol,
        "status": "COMPLETED",
        "report": {
            "status": "RESEARCH_CANDIDATE",
            "validation": {
                "threshold_candidates": [{
                    "confidence_threshold": 0.60,
                    "trade_count": 12,
                    "net_mean_return": validation_return,
                    "net_compounded_return": 0.1,
                    "net_win_rate": 0.6,
                }]
            },
            "test": {"trades": trades},
            "split": {
                "test_start_time": test_start,
                "test_end_time": test_end,
            },
        },
    }


def test_ranking_uses_validation_only_and_ignores_test_outcomes() -> None:
    positive = [_trade(i, 0.5) for i in range(1, 25)]
    negative = [_trade(i, -0.9) for i in range(1, 25)]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.002, positive), _item("BBB", 0.001, negative),
    ])
    assert [row["symbol"] for row in report["ranking"]] == ["AAA", "BBB"]
    assert report["ranking"][0]["ranking_basis"] == "VALIDATION_ONLY"
    assert report["portfolio_status"] == "RESEARCH_ONLY_NOT_EXECUTION_AUTHORIZED"


def test_redundancy_uses_actual_model_trade_time_field() -> None:
    a = [_trade(i, float(i)) for i in range(1, 25)]
    b = [_trade(i, float(i) * 2) for i in range(1, 25)]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, a), _item("BBB", 0.002, b),
    ])
    pair = report["test_period_redundancy"]["pairs"][0]
    assert pair["aligned_test_timestamps"] == 24
    assert pair["test_return_correlation"] == pytest.approx(1.0)
    assert pair["redundant_at_threshold"] is True


def test_insufficient_overlap_is_not_reported_as_zero_correlation() -> None:
    a = [_trade(i, 0.01) for i in range(1, 5)]
    b = [_trade(i, 0.02) for i in range(1, 5)]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, a), _item("BBB", 0.002, b),
    ], min_correlation_observations=20)
    pair = report["test_period_redundancy"]["pairs"][0]
    assert pair["test_return_correlation"] is None
    assert pair["redundant_at_threshold"] is None


def test_portfolio_replay_uses_common_window_and_fixed_equal_sleeves() -> None:
    first = [
        {"time": 1_100, "label_end_time": 1_160, "net_forward_return": 0.10},
        {"time": 1_300, "label_end_time": 1_360, "net_forward_return": 0.10},
    ]
    second = [
        {"time": 1_250, "label_end_time": 1_400, "net_forward_return": -0.05},
    ]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, first, test_start=1_000, test_end=2_000),
        _item("BBB", 0.002, second, test_start=1_200, test_end=1_900),
        {"symbol": "SKIPPED", "status": "SKIPPED"},
    ], universe_count=3, virtual_capital=100.0)
    portfolio = report["portfolio_test"]
    assert portfolio["status"] == "COMPLETED"
    assert portfolio["common_test_start"] == 1_200
    assert portfolio["common_test_end"] == 1_900
    assert portfolio["trade_count"] == 2
    assert portfolio["trades_excluded_outside_common_window"] == 1
    assert portfolio["per_symbol_sleeve_allocation"] == pytest.approx(100 / 3)
    assert portfolio["cash_reserved_for_excluded_symbols"] == pytest.approx(100 / 3)
    expected_equity = 100 + (100 / 3) * 0.10 - (100 / 3) * 0.05
    assert portfolio["final_virtual_equity"] == pytest.approx(expected_equity)
    assert portfolio["max_simultaneous_open_positions"] == 2


def test_portfolio_refuses_non_overlapping_symbol_test_windows() -> None:
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, [], test_start=100, test_end=200),
        _item("BBB", 0.002, [], test_start=300, test_end=400),
    ], universe_count=2)
    assert report["portfolio_test"]["status"] == "NO_OVERLAPPING_TEST_WINDOW"
    assert report["portfolio_test"]["trade_count"] == 0


def test_portfolio_refuses_net_loss_beyond_unlevered_capital() -> None:
    bad = [{"time": 1_100, "label_end_time": 1_160, "net_forward_return": -1.01}]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, bad),
    ], universe_count=1)
    assert report["portfolio_test"]["status"] == "INVALID_UNLEVERED_RETURN"
    assert "final_virtual_equity" not in report["portfolio_test"]


def test_skipped_and_failed_symbols_remain_cash() -> None:
    report = build_cross_asset_intelligence([
        {"symbol": "SKIP", "status": "SKIPPED"},
        {"symbol": "FAIL", "status": "FAILED"},
    ], universe_count=2)
    portfolio = report["portfolio_test"]
    assert portfolio["status"] == "INSUFFICIENT_COMMON_TEST_WINDOW"
    assert portfolio["trade_count"] == 0


@pytest.mark.parametrize("kwargs", [
    {"redundancy_threshold": 0},
    {"redundancy_threshold": 1.1},
    {"min_correlation_observations": 2},
    {"virtual_capital": 0},
    {"universe_count": -1},
])
def test_invalid_configuration_is_rejected(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        build_cross_asset_intelligence([], **kwargs)


def _wf_item(
    symbol: str,
    validation_mean: float,
    trades: list[dict],
    *,
    start: int = 1_000,
    end: int = 10_000,
) -> dict:
    return {
        "symbol": symbol,
        "status": "COMPLETED",
        "report": {
            "folds": [{
                "fold": 1,
                "status": "EVALUATED",
                "test_start_time": start,
                "test_end_time": end,
                "selected_confidence_threshold": 0.60,
                "validation_selected_net_mean_return": validation_mean,
                "validation_selected_trade_count": 12,
                "test_trade_count": len(trades),
                "test_net_metrics": {
                    "mean_forward_return": (
                        sum(row["net_forward_return"] for row in trades) / len(trades)
                        if trades else 0.0
                    )
                },
                "test_trades": trades,
            }]
        },
    }


def test_walk_forward_ranking_is_validation_only_and_portfolio_uses_common_window():
    aaa = [
        {"time": 1_100, "label_end_time": 1_160, "net_forward_return": 0.50},
        {"time": 1_300, "label_end_time": 1_360, "net_forward_return": 0.10},
    ]
    bbb = [
        {"time": 1_250, "label_end_time": 1_400, "net_forward_return": -0.05},
    ]
    report = build_walk_forward_portfolio_intelligence([
        _wf_item("AAA", 0.002, aaa, start=1_000, end=2_000),
        _wf_item("BBB", 0.001, bbb, start=1_200, end=1_900),
        {"symbol": "SKIPPED", "status": "SKIPPED"},
    ], universe_count=3, virtual_capital=100.0)
    assert [row["symbol"] for row in report["ranking"]] == ["AAA", "BBB"]
    assert all(row["ranking_basis"] == "AGGREGATED_VALIDATION_FOLDS_ONLY" for row in report["ranking"])
    portfolio = report["portfolio_test"]
    assert portfolio["status"] == "COMPLETED"
    assert portfolio["common_test_start"] == 1_200
    assert portfolio["common_test_end"] == 1_900
    assert portfolio["trade_count"] == 2
    assert portfolio["trades_excluded_outside_common_window"] == 1
    assert portfolio["per_symbol_sleeve_allocation"] == pytest.approx(100 / 3)
    assert portfolio["cash_reserved_for_excluded_symbols"] == pytest.approx(100 / 3)
    expected = 100 + (100 / 3) * 0.10 - (100 / 3) * 0.05
    assert portfolio["final_virtual_equity"] == pytest.approx(expected)


def test_walk_forward_test_outcomes_cannot_change_validation_ranking():
    positive = [
        {"time": i * 60, "label_end_time": i * 60 + 30, "net_forward_return": 0.01}
        for i in range(1, 25)
    ]
    negative = [
        {"time": i * 60, "label_end_time": i * 60 + 30, "net_forward_return": -0.50}
        for i in range(1, 25)
    ]
    first = build_walk_forward_portfolio_intelligence([
        _wf_item("AAA", 0.002, positive, start=30, end=2_000),
        _wf_item("BBB", 0.001, negative, start=30, end=2_000),
    ], universe_count=2)
    second = build_walk_forward_portfolio_intelligence([
        _wf_item("AAA", 0.002, negative, start=30, end=2_000),
        _wf_item("BBB", 0.001, positive, start=30, end=2_000),
    ], universe_count=2)
    assert first["ranking"] == second["ranking"]
    pair = first["test_period_redundancy"]["pairs"][0]
    assert pair["aligned_test_timestamps"] == 24
    assert pair["test_return_correlation"] == pytest.approx(-1.0)
    assert pair["redundant_at_threshold"] is True


def test_walk_forward_portfolio_rejects_non_overlapping_windows_and_loss_over_100_percent():
    first = _wf_item("AAA", 0.001, [], start=100, end=200)
    second = _wf_item("BBB", 0.002, [], start=300, end=400)
    report = build_walk_forward_portfolio_intelligence(
        [first, second], universe_count=2
    )
    assert report["portfolio_test"]["status"] == "NO_COMMON_WALK_FORWARD_WINDOW"

    invalid = _wf_item("AAA", 0.001, [{
        "time": 1_100, "label_end_time": 1_160, "net_forward_return": -1.01,
    }])
    report = build_walk_forward_portfolio_intelligence(
        [invalid], universe_count=1
    )
    assert report["portfolio_test"]["status"] == "INVALID_UNLEVERED_RETURN"
    assert "final_virtual_equity" not in report["portfolio_test"]


@pytest.mark.parametrize("kwargs", [
    {"redundancy_threshold": 0},
    {"redundancy_threshold": 1.1},
    {"min_correlation_observations": 2},
    {"virtual_capital": 0},
    {"universe_count": -1},
])
def test_walk_forward_portfolio_rejects_invalid_configuration(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        build_walk_forward_portfolio_intelligence([], **kwargs)
