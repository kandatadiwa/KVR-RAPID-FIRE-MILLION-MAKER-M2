from __future__ import annotations

import pytest

from kvr_rapid_fire.portfolio_robustness import build_walk_forward_robustness


def _result(symbol: str, means: list[float], *, stress_mean: float = 0.001) -> dict:
    folds = [
        {
            "fold": index + 1,
            "status": "EVALUATED",
            "test_trade_count": 12,
            "test_net_metrics": {"mean_forward_return": value},
        }
        for index, value in enumerate(means)
    ]
    stress = [
        {
            "cost_multiplier": multiplier,
            "qualified_fold_count": len(means),
            "positive_net_fold_fraction": 1.0 if stress_mean > 0 else 0.0,
            "pooled_net_test_metrics": {"mean_forward_return": stress_mean},
        }
        for multiplier in (1.0, 1.5, 2.0, 3.0)
    ]
    return {
        "symbol": symbol,
        "status": "COMPLETED",
        "report": {"folds": folds, "cost_stress": stress},
    }


def test_ranks_consistent_symbols_above_inconsistent_symbols() -> None:
    report = build_walk_forward_robustness([
        _result("MIXED", [0.01, -0.01, 0.01, -0.01]),
        _result("ROBUST", [0.01, 0.02, 0.01, 0.03]),
    ])
    assert [row["symbol"] for row in report["ranking"]] == ["ROBUST", "MIXED"]
    assert report["ranking"][0]["robustness_tier"] == "REPEATED_AND_1_5X_COST_RESILIENT"


def test_insufficient_folds_are_not_promoted() -> None:
    report = build_walk_forward_robustness([_result("SHORT", [0.1, 0.2])])
    assert report["ranking"][0]["robustness_tier"] == "INSUFFICIENT_FOLD_EVIDENCE"


def test_cost_stress_failure_prevents_resilient_tier() -> None:
    report = build_walk_forward_robustness([
        _result("COST_FRAGILE", [0.01, 0.02, 0.03], stress_mean=-0.001),
    ])
    assert report["ranking"][0]["robustness_tier"] == "MIXED_OUT_OF_SAMPLE_EVIDENCE"
    assert report["ranking"][0]["cost_stress"][1]["survives_positive_net_mean"] is False


def test_skipped_and_failed_symbols_are_counted_not_ranked() -> None:
    report = build_walk_forward_robustness([
        {"symbol": "SKIP", "status": "SKIPPED"},
        {"symbol": "FAIL", "status": "FAILED"},
        _result("OK", [0.01, 0.02, 0.03]),
    ])
    assert report["skipped_count"] == 1
    assert report["failed_count"] == 1
    assert [row["symbol"] for row in report["ranking"]] == ["OK"]


def test_duplicate_symbols_are_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        build_walk_forward_robustness([
            _result("DUP", [0.1, 0.2, 0.3]),
            _result("DUP", [0.1, 0.2, 0.3]),
        ])


def test_non_finite_fold_metrics_are_ignored() -> None:
    result = _result("BAD", [0.1, 0.2, 0.3])
    result["report"]["folds"][1]["test_net_metrics"]["mean_forward_return"] = float("nan")
    report = build_walk_forward_robustness([result])
    assert report["ranking"][0]["qualified_fold_count"] == 2
    assert report["ranking"][0]["robustness_tier"] == "INSUFFICIENT_FOLD_EVIDENCE"


def _walk_forward_item(symbol: str, folds: list[dict]) -> dict:
    return {"symbol": symbol, "status": "COMPLETED", "report": {"folds": folds}}


def _portfolio_fold(number: int, start: int, end: int, trades: list[dict]) -> dict:
    return {
        "fold": number,
        "status": "EVALUATED",
        "test_start_time": start,
        "test_end_time": end - 1,
        "test_window_end_time": end,
        "test_trade_count": len(trades),
        "test_trades": trades,
    }


def test_synchronized_walk_forward_portfolio_replays_common_fold_windows() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    aaa = [
        _portfolio_fold(1, 100, 200, [
            {"time": 130, "label_end_time": 140, "net_forward_return": 0.10},
        ]),
        _portfolio_fold(2, 300, 400, [
            {"time": 330, "label_end_time": 340, "net_forward_return": -0.05},
        ]),
    ]
    bbb = [
        _portfolio_fold(1, 120, 190, [
            {"time": 145, "label_end_time": 155, "net_forward_return": -0.10},
        ]),
        _portfolio_fold(2, 320, 390, [
            {"time": 350, "label_end_time": 360, "net_forward_return": 0.20},
        ]),
    ]
    report = build_walk_forward_portfolio_replay([
        _walk_forward_item("AAA", aaa),
        _walk_forward_item("BBB", bbb),
        {"symbol": "SKIPPED", "status": "SKIPPED"},
    ], universe_count=3, virtual_capital=100.0)
    assert report["status"] == "COMPLETED"
    assert report["trade_count"] == 4
    assert report["folds"][0]["common_start"] == 120
    assert report["folds"][0]["common_end"] == 190
    assert report["folds"][1]["common_start"] == 320
    assert report["folds"][1]["common_end"] == 390
    assert report["per_symbol_sleeve_allocation"] == pytest.approx(100 / 3)
    assert report["cash_reserved_for_excluded_symbols"] == pytest.approx(100 / 3)
    assert report["max_simultaneous_open_positions"] == 1


def test_synchronized_walk_forward_rejects_overlapping_fold_windows() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    folds = [
        _portfolio_fold(1, 100, 250, []),
        _portfolio_fold(2, 200, 350, []),
    ]
    report = build_walk_forward_portfolio_replay(
        [_walk_forward_item("AAA", folds)],
        universe_count=1,
    )
    assert report["status"] == "OVERLAPPING_COMMON_FOLD_WINDOWS"
    assert "final_virtual_equity" not in report


def test_synchronized_walk_forward_refuses_loss_beyond_unlevered_capital() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    folds = [_portfolio_fold(1, 100, 200, [
        {"time": 120, "label_end_time": 130, "net_forward_return": -1.01},
    ])]
    report = build_walk_forward_portfolio_replay(
        [_walk_forward_item("AAA", folds)],
        universe_count=1,
    )
    assert report["status"] == "INVALID_UNLEVERED_RETURN"
    assert "final_virtual_equity" not in report


def test_synchronized_walk_forward_rejects_malformed_trade_instead_of_dropping_it() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    folds = [_portfolio_fold(1, 100, 200, [
        {"time": 120, "label_end_time": 130, "net_forward_return": 0.05},
        {"time": 140, "label_end_time": 150},
    ])]
    report = build_walk_forward_portfolio_replay(
        [_walk_forward_item("AAA", folds)],
        universe_count=1,
    )
    assert report["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert report["invalid_evidence_count"] == 1
    assert report["invalid_evidence"][0]["reason"] == (
        "TRADE_RETURN_MUST_BE_FINITE_NUMERIC"
    )
    assert "final_virtual_equity" not in report


def test_synchronized_walk_forward_rejects_fractional_and_boolean_timestamps() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    for entry in (120.5, True):
        folds = [_portfolio_fold(1, 100, 200, [
            {"time": entry, "label_end_time": 130, "net_forward_return": 0.05},
        ])]
        report = build_walk_forward_portfolio_replay(
            [_walk_forward_item("AAA", folds)],
            universe_count=1,
        )
        assert report["status"] == "INVALID_PORTFOLIO_EVIDENCE"
        assert report["invalid_evidence"][0]["reason"] == (
            "TRADE_TIMESTAMPS_MUST_BE_INTEGER"
        )


def test_synchronized_walk_forward_rejects_overlapping_or_out_of_order_trades() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    folds = [_portfolio_fold(1, 100, 200, [
        {"time": 130, "label_end_time": 150, "net_forward_return": 0.05},
        {"time": 140, "label_end_time": 160, "net_forward_return": 0.04},
    ])]
    report = build_walk_forward_portfolio_replay(
        [_walk_forward_item("AAA", folds)],
        universe_count=1,
    )
    assert report["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert report["invalid_evidence"][0]["reason"] == (
        "TRADE_TIMES_NOT_CHRONOLOGICAL_OR_OVERLAPPING"
    )


def test_synchronized_walk_forward_rejects_malformed_fold_instead_of_skipping_it() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    report = build_walk_forward_portfolio_replay(
        [_walk_forward_item("AAA", [{"fold": 1, "test_trades": None}])],
        universe_count=1,
    )
    assert report["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert report["invalid_evidence"][0]["reason"] == (
        "TEST_START_TIME_MUST_BE_AN_INTEGER"
    )


def test_synchronized_walk_forward_rejects_duplicate_fold_numbers() -> None:
    from kvr_rapid_fire.portfolio_robustness import build_walk_forward_portfolio_replay

    folds = [
        _portfolio_fold(1, 100, 200, []),
        _portfolio_fold(1, 300, 400, []),
    ]
    report = build_walk_forward_portfolio_replay(
        [_walk_forward_item("AAA", folds)],
        universe_count=1,
    )
    assert report["status"] == "INVALID_PORTFOLIO_EVIDENCE"
    assert report["invalid_evidence"][0]["reason"] == "DUPLICATE_FOLD_NUMBER"


def test_drawdown_risk_rejects_non_monotonic_equity_timestamps() -> None:
    from kvr_rapid_fire.portfolio_risk import summarize_drawdown_risk

    with pytest.raises(ValueError, match="strictly increasing positive integer"):
        summarize_drawdown_risk(
            [{"time": 100, "equity": 100.0}, {"time": 100, "equity": 95.0}],
            [],
        )


@pytest.mark.parametrize("timestamp", [100.5, True])
def test_drawdown_risk_rejects_fractional_and_boolean_equity_timestamps(
    timestamp: object,
) -> None:
    from kvr_rapid_fire.portfolio_risk import summarize_drawdown_risk

    with pytest.raises(ValueError, match="strictly increasing positive integer"):
        summarize_drawdown_risk(
            [{"time": timestamp, "equity": 100.0}],
            [],
        )


def test_drawdown_risk_rejects_malformed_trade_rows_instead_of_skipping() -> None:
    from kvr_rapid_fire.portfolio_risk import summarize_drawdown_risk

    with pytest.raises(ValueError, match="net_forward_return"):
        summarize_drawdown_risk(
            [{"time": 100, "equity": 100.0}],
            [("AAA", {"time": 110, "label_end_time": 120})],
        )


def test_drawdown_risk_rejects_overlapping_same_symbol_intervals() -> None:
    from kvr_rapid_fire.portfolio_risk import summarize_drawdown_risk

    with pytest.raises(ValueError, match="overlap"):
        summarize_drawdown_risk(
            [{"time": 100, "equity": 100.0}],
            [
                ("AAA", {
                    "time": 110,
                    "label_end_time": 140,
                    "net_forward_return": -0.05,
                }),
                ("AAA", {
                    "time": 130,
                    "label_end_time": 150,
                    "net_forward_return": -0.02,
                }),
            ],
        )


def test_drawdown_risk_counts_overlapping_losses_across_distinct_symbols() -> None:
    from kvr_rapid_fire.portfolio_risk import summarize_drawdown_risk

    report = summarize_drawdown_risk(
        [{"time": 100, "equity": 100.0}, {"time": 200, "equity": 95.0}],
        [
            ("AAA", {
                "time": 110,
                "label_end_time": 160,
                "net_forward_return": -0.05,
            }),
            ("BBB", {
                "time": 120,
                "label_end_time": 170,
                "net_forward_return": -0.03,
            }),
        ],
    )
    assert report["max_simultaneous_losing_positions"] == 2
    assert report["max_simultaneous_losing_positions_at"] == 120
