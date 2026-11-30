from __future__ import annotations

import pytest

from kvr_rapid_fire.portfolio_confidence import summarize_bootstrap_edge_confidence


def _curve(returns: list[float]) -> list[dict[str, float | int]]:
    equity = 100.0
    points: list[dict[str, float | int]] = [{"time": 100, "equity": equity}]
    for index, value in enumerate(returns, start=1):
        equity *= 1 + value
        points.append({"time": 100 + index, "equity": equity})
    return points


def _folds(count: int) -> list[dict[str, int]]:
    return [{"fold": index, "trade_count": 10} for index in range(count)]


def test_bootstrap_confidence_is_deterministic_and_reports_intervals() -> None:
    curve = _curve([0.01, 0.015, -0.002, 0.012, 0.008] * 24)
    first = summarize_bootstrap_edge_confidence(curve, _folds(5), bootstrap_replicates=500)
    second = summarize_bootstrap_edge_confidence(curve, _folds(5), bootstrap_replicates=500)
    assert first == second
    assert first["observation_count"] == 120
    assert first["net_return_ci_95"]["lower"] <= first["net_return_ci_95"]["upper"]
    assert 0 <= first["probability_positive_net_return"] <= 1
    assert first["bootstrap_max_drawdown_p95"] >= 0


def test_positive_observed_return_does_not_bypass_minimum_evidence() -> None:
    report = summarize_bootstrap_edge_confidence(
        _curve([0.02] * 20),
        _folds(2),
        bootstrap_replicates=300,
    )
    assert report["status"] == "NOT_QUALIFIED"
    assert "INSUFFICIENT_EXIT_EVENT_OBSERVATIONS" in report["qualification_reasons"]
    assert "INSUFFICIENT_QUALIFIED_FOLD_COUNT" in report["qualification_reasons"]


def test_confidence_gate_requires_positive_lower_interval() -> None:
    report = summarize_bootstrap_edge_confidence(
        _curve([0.02, -0.03, 0.01, -0.025, 0.015] * 24),
        _folds(5),
        bootstrap_replicates=500,
    )
    assert report["status"] == "NOT_QUALIFIED"
    assert report["net_return_ci_95"]["lower"] <= 0


def test_invalid_or_non_monotonic_equity_is_rejected() -> None:
    report = summarize_bootstrap_edge_confidence(
        [{"time": 100, "equity": 100.0}, {"time": 100, "equity": 101.0}],
        _folds(5),
    )
    assert report["status"] == "INVALID_EQUITY_SEQUENCE"


def test_bootstrap_configuration_is_validated() -> None:
    with pytest.raises(ValueError, match="at least 100"):
        summarize_bootstrap_edge_confidence(_curve([0.01] * 10), _folds(5), bootstrap_replicates=50)
