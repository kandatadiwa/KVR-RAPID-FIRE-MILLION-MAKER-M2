from __future__ import annotations

import pytest

from kvr_rapid_fire.cross_asset import (
    build_cross_asset_intelligence,
    build_walk_forward_portfolio,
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


def _walk_forward_item(symbol: str, folds: list[dict]) -> dict:
    return {
        "symbol": symbol,
        "status": "COMPLETED",
        "report": {"folds": folds},
    }


def _wf_fold(number: int, start: int, end: int, trades: list[dict]) -> dict:
    return {
        "fold": number,
        "test_start_time": start,
        "test_end_time": end,
        "test_trades": trades,
    }


def test_walk_forward_portfolio_replays_only_common_fold_window():
    first = [
        {"time": 1_100, "label_end_time": 1_160, "net_forward_return": 0.20},
        {"time": 1_300, "label_end_time": 1_400, "net_forward_return": 0.10},
    ]
    second = [
        {"time": 1_350, "label_end_time": 1_450, "net_forward_return": -0.05},
    ]
    report = build_walk_forward_portfolio([
        _walk_forward_item("AAA", [_wf_fold(1, 1_000, 2_000, first)]),
        _walk_forward_item("BBB", [_wf_fold(1, 1_200, 1_900, second)]),
        {"symbol": "SKIPPED", "status": "SKIPPED"},
    ], universe_count=3, virtual_capital=100.0)
    fold = report["folds"][0]
    assert report["status"] == "COMPLETED"
    assert fold["common_test_start"] == 1_200
    assert fold["common_test_end"] == 1_900
    assert fold["trade_count"] == 2
    assert fold["trades_excluded_outside_common_window"] == 1
    assert fold["per_symbol_sleeve_allocation"] == pytest.approx(100 / 3)
    assert fold["cash_reserved_for_excluded_symbols"] == pytest.approx(100 / 3)
    expected_equity = 100 + (100 / 3) * 0.10 - (100 / 3) * 0.05
    assert fold["final_virtual_equity"] == pytest.approx(expected_equity)
    assert fold["max_simultaneous_open_positions"] == 2
    assert report["positive_net_fold_fraction"] == 1.0


def test_walk_forward_portfolio_refuses_non_overlapping_symbol_windows():
    report = build_walk_forward_portfolio([
        _walk_forward_item("AAA", [_wf_fold(1, 100, 200, [])]),
        _walk_forward_item("BBB", [_wf_fold(1, 300, 400, [])]),
    ], universe_count=2)
    assert report["folds"][0]["status"] == "NO_COMMON_TEST_WINDOW"
    assert report["status"] == "NO_COMPLETED_PORTFOLIO_FOLDS"


def test_walk_forward_portfolio_withholds_aggregate_for_overlapping_fold_windows():
    report = build_walk_forward_portfolio([
        _walk_forward_item("AAA", [_wf_fold(1, 100, 300, [])]),
        _walk_forward_item("BBB", [_wf_fold(2, 200, 400, [])]),
    ], universe_count=2)
    assert report["status"] == "OVERLAPPING_COMMON_TEST_FOLDS"
    assert "mean_fold_net_return" not in report


def test_walk_forward_portfolio_rejects_loss_beyond_unlevered_capital():
    bad = [{"time": 1_100, "label_end_time": 1_200, "net_forward_return": -1.01}]
    report = build_walk_forward_portfolio([
        _walk_forward_item("AAA", [_wf_fold(1, 1_000, 2_000, bad)]),
    ], universe_count=1)
    assert report["folds"][0]["status"] == "INVALID_UNLEVERED_RETURN"
    assert report["status"] == "NO_COMPLETED_PORTFOLIO_FOLDS"
