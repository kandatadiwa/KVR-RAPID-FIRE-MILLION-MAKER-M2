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
