from __future__ import annotations

import math

import pytest

from kvr_rapid_fire.portfolio_confidence_hac_t_candidate import (
    CANDIDATE_ALPHA,
    _hac_mean_standard_error,
    _student_t_critical_975,
    summarize_hac_t_block_df_gate,
)


def _folds(count: int = 5) -> list[dict[str, int]]:
    return [{"trade_count": 20} for _ in range(count)]


def test_student_t_critical_values_match_reference_quantiles() -> None:
    assert _student_t_critical_975(10) == pytest.approx(2.22813885, abs=1e-5)
    assert _student_t_critical_975(26) == pytest.approx(2.05552944, abs=1e-6)


def test_student_t_critical_value_decreases_with_degrees_of_freedom() -> None:
    values = [_student_t_critical_975(df) for df in (10, 12, 20, 26, 50, 100)]
    assert values == sorted(values, reverse=True)


def test_hac_standard_error_matches_direct_bartlett_sum() -> None:
    values = [math.sin(index / 3.0) + 0.2 * math.cos(index / 5.0) for index in range(30)]
    lag_count = 3
    mean = sum(values) / len(values)
    centered = [value - mean for value in values]
    variance = sum(value * value for value in centered)
    for lag in range(1, lag_count + 1):
        weight = 1.0 - lag / (lag_count + 1)
        variance += 2.0 * weight * sum(
            centered[index] * centered[index - lag]
            for index in range(lag, len(values))
        )
    expected = math.sqrt(variance / (len(values) ** 2))

    assert _hac_mean_standard_error(values, lag_count=lag_count) == pytest.approx(
        expected, rel=1e-12, abs=1e-15
    )


def test_candidate_gate_reports_predeclared_block_degrees_of_freedom() -> None:
    returns = [
        0.01 + (index % 7 - 3) * 0.0001
        for index in range(100)
    ]
    report = summarize_hac_t_block_df_gate(returns, _folds())

    assert report["status"] == "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"
    assert report["hac_lag_count"] == 4
    assert report["dependence_block_width"] == 9
    assert report["effective_block_count"] == 11
    assert report["reference_degrees_of_freedom"] == 10
    assert report["alpha_one_sided"] == CANDIDATE_ALPHA == 0.025
    assert report["candidate_method"] == "HAC_T_BLOCK_COUNT_REFERENCE_ON_MEAN_LOG_RETURN"
    assert report["production_gate_changed"] is False
    assert report["execution_authorized"] is False


def test_candidate_gate_uses_larger_effective_block_count_at_250_observations() -> None:
    returns = [
        0.01 + (index % 7 - 3) * 0.0001
        for index in range(250)
    ]
    report = summarize_hac_t_block_df_gate(returns, _folds())

    assert report["hac_lag_count"] == 4
    assert report["effective_block_count"] == 27
    assert report["reference_degrees_of_freedom"] == 26


def test_candidate_gate_does_not_qualify_negative_mean_returns() -> None:
    returns = [
        -0.01 + (index % 7 - 3) * 0.0001
        for index in range(100)
    ]
    report = summarize_hac_t_block_df_gate(returns, _folds())

    assert report["status"] == "NOT_QUALIFIED"
    assert report["lower_mean_log_return"] < 0


def test_candidate_gate_rejects_invalid_simple_returns() -> None:
    report = summarize_hac_t_block_df_gate([0.01, -1.0, 0.02], _folds())
    assert report["status"] == "INVALID_RETURN_SEQUENCE"


def test_candidate_gate_requires_minimum_observations_and_folds() -> None:
    report = summarize_hac_t_block_df_gate(
        [0.001 + (index % 3) * 0.0001 for index in range(99)],
        _folds(4),
    )
    assert report["status"] == "INSUFFICIENT_EVIDENCE"


def test_candidate_gate_rejects_zero_variance() -> None:
    report = summarize_hac_t_block_df_gate([0.001] * 100, _folds())
    assert report["status"] == "INVALID_VARIANCE"
