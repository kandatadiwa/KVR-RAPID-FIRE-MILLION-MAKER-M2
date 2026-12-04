from __future__ import annotations

import pytest

from kvr_rapid_fire.cross_asset import build_cross_asset_intelligence


def _trade(index: int, value: float, *, end_offset: int = 30) -> dict:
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
    assert report["test_period_redundancy"]["status"] == "COMPUTED"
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


def test_portfolio_drawdown_episodes_and_recovery_are_reported() -> None:
    first_loss = [
        {"time": 1_100, "label_end_time": 1_160, "net_forward_return": -0.10},
    ]
    second_loss = [
        {"time": 1_120, "label_end_time": 1_180, "net_forward_return": -0.05},
    ]
    recovery = [
        {"time": 1_200, "label_end_time": 1_260, "net_forward_return": 0.30},
    ]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, first_loss),
        _item("BBB", 0.001, second_loss),
        _item("CCC", 0.001, recovery),
    ], universe_count=3, virtual_capital=100.0)
    risk = report["portfolio_test"]["risk_diagnostics"]
    assert risk["drawdown_episode_count"] == 1
    assert risk["drawdown_episodes"][0]["recovered"] == 1
    assert risk["worst_drawdown_depth"] > 0
    assert risk["max_simultaneous_losing_positions"] == 2
    assert risk["unrecovered_drawdown_at_test_end"] is False


def test_portfolio_reports_unrecovered_drawdown_and_ignores_nonloss_overlap() -> None:
    loss = [
        {"time": 1_100, "label_end_time": 1_160, "net_forward_return": -0.10},
    ]
    gain = [
        {"time": 1_120, "label_end_time": 1_180, "net_forward_return": 0.05},
    ]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, loss),
        _item("BBB", 0.001, gain),
    ], universe_count=2, virtual_capital=100.0)
    risk = report["portfolio_test"]["risk_diagnostics"]
    assert risk["unrecovered_drawdown_at_test_end"] is True
    assert risk["max_simultaneous_losing_positions"] == 1


def test_portfolio_rejects_malformed_trade_rows_instead_of_dropping_them() -> None:
    malformed = [
        {"time": 1_100, "label_end_time": 1_160, "net_forward_return": 0.05},
        {"time": 1_200, "label_end_time": 1_260},
    ]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, malformed),
    ], universe_count=1)
    portfolio = report["portfolio_test"]
    assert portfolio["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert portfolio["invalid_evidence"][0]["reason"] == (
        "TRADE_RETURN_MUST_BE_FINITE_NUMERIC"
    )
    assert "final_virtual_equity" not in portfolio


@pytest.mark.parametrize("entry", [1_100.5, True])
def test_portfolio_rejects_fractional_and_boolean_timestamps(entry: object) -> None:
    trades = [
        {"time": entry, "label_end_time": 1_160, "net_forward_return": 0.05},
    ]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, trades),
    ], universe_count=1)
    assert report["portfolio_test"]["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert report["portfolio_test"]["invalid_evidence"][0]["reason"] == (
        "TRADE_TIMESTAMPS_MUST_BE_INTEGER"
    )


def test_portfolio_rejects_overlapping_same_symbol_trades() -> None:
    trades = [
        {"time": 1_100, "label_end_time": 1_200, "net_forward_return": 0.05},
        {"time": 1_150, "label_end_time": 1_250, "net_forward_return": 0.04},
    ]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, trades),
    ], universe_count=1)
    assert report["portfolio_test"]["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert report["portfolio_test"]["invalid_evidence"][0]["reason"] == (
        "TRADE_TIMES_NOT_CHRONOLOGICAL_OR_OVERLAPPING"
    )


def test_portfolio_rejects_malformed_completed_test_window() -> None:
    result = _item("AAA", 0.001, [])
    result["report"]["split"]["test_start_time"] = 1_000.5
    report = build_cross_asset_intelligence([result], universe_count=1)
    assert report["portfolio_test"]["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert report["portfolio_test"]["invalid_evidence"][0]["reason"] == (
        "TEST_WINDOW_TIMESTAMPS_MUST_BE_INTEGER"
    )


def test_portfolio_excludes_valid_trade_whose_forward_label_exits_after_common_window() -> None:
    trade = [
        {"time": 1_100, "label_end_time": 1_300, "net_forward_return": 0.05},
    ]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, trade, test_start=1_000, test_end=1_200),
    ], universe_count=1)
    portfolio = report["portfolio_test"]
    assert portfolio["status"] == "NO_TEST_TRADES"
    assert portfolio["trades_excluded_outside_common_window"] == 1
    assert "invalid_evidence" not in portfolio


def test_redundancy_is_withheld_when_any_completed_test_journal_is_invalid() -> None:
    valid = _item("AAA", 0.001, [_trade(i, 0.01) for i in range(1, 25)])
    malformed = _item("BBB", 0.002, [_trade(i, 0.02) for i in range(1, 25)])
    malformed["report"]["test"]["trades"][4]["net_forward_return"] = float("nan")

    report = build_cross_asset_intelligence(
        [valid, malformed],
        universe_count=2,
    )

    redundancy = report["test_period_redundancy"]
    assert report["portfolio_test"]["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert redundancy["status"] == "INVALID_TEST_EVIDENCE"
    assert redundancy["pairs"] == []
    assert redundancy["invalid_evidence"][0]["reason"] == (
        "TRADE_RETURN_MUST_BE_FINITE_NUMERIC"
    )


def test_redundancy_is_withheld_for_overlapping_same_symbol_trades() -> None:
    overlapping = _item("AAA", 0.001, [
        {"time": 1_100, "label_end_time": 1_200, "net_forward_return": 0.05},
        {"time": 1_150, "label_end_time": 1_250, "net_forward_return": 0.04},
    ])
    other = _item("BBB", 0.002, [
        {"time": 1_100, "label_end_time": 1_130, "net_forward_return": 0.03},
    ])

    report = build_cross_asset_intelligence(
        [overlapping, other],
        universe_count=2,
    )

    assert report["test_period_redundancy"]["status"] == "INVALID_TEST_EVIDENCE"
    assert report["test_period_redundancy"]["pairs"] == []
