from __future__ import annotations

import math
import random

import pytest

from kvr_rapid_fire.portfolio_confidence_candidate import (
    CANDIDATE_ALPHA,
    _hac_mean_standard_error,
    generate_null_log_returns,
    summarize_studentized_log_return_gate,
)


def _folds(count: int = 5) -> list[dict[str, int]]:
    return [{"trade_count": 20} for _ in range(count)]


def test_candidate_uses_two_point_five_percent_one_sided_tail() -> None:
    assert CANDIDATE_ALPHA == 0.025


@pytest.mark.parametrize("process", ["IID", "AR1", "GARCH11", "AR1_GARCH11"])
@pytest.mark.parametrize("distribution", ["GAUSSIAN", "STUDENT_T5"])
def test_null_generator_is_deterministic_finite_and_above_minus_one(
    process: str, distribution: str
) -> None:
    first = generate_null_log_returns(
        random.Random(1234),
        sample_size=500,
        distribution=distribution,
        process=process,
        autocorrelation=0.5,
    )
    second = generate_null_log_returns(
        random.Random(1234),
        sample_size=500,
        distribution=distribution,
        process=process,
        autocorrelation=0.5,
    )
    assert first == second
    assert len(first) == 500
    assert all(math.isfinite(value) for value in first)
    assert all(math.expm1(value) > -1.0 for value in first)


def test_ar1_generator_has_expected_positive_serial_dependence() -> None:
    values = generate_null_log_returns(
        random.Random(31415),
        sample_size=20_000,
        distribution="GAUSSIAN",
        process="AR1",
        autocorrelation=0.5,
    )
    mean = sum(values) / len(values)
    centered = [value - mean for value in values]
    numerator = sum(centered[index] * centered[index - 1] for index in range(1, len(values)))
    denominator = sum(value * value for value in centered[:-1])
    assert numerator / denominator == pytest.approx(0.5, abs=0.035)


def test_garch_generator_has_volatility_clustering() -> None:
    values = generate_null_log_returns(
        random.Random(27182),
        sample_size=20_000,
        distribution="STUDENT_T5",
        process="GARCH11",
    )
    squares = [value * value for value in values]
    mean = sum(squares) / len(squares)
    centered = [value - mean for value in squares]
    numerator = sum(centered[index] * centered[index - 1] for index in range(1, len(values)))
    denominator = sum(value * value for value in centered[:-1])
    assert numerator / denominator > 0.05


def test_hac_standard_error_is_positive_for_nonconstant_series() -> None:
    values = [math.sin(index / 7.0) for index in range(200)]
    assert _hac_mean_standard_error(values, lag_count=4) > 0


def test_candidate_gate_is_reproducible_and_diagnostic_only() -> None:
    returns = [0.001 + (index % 7 - 3) * 0.0001 for index in range(100)]
    first = summarize_studentized_log_return_gate(
        returns, _folds(), bootstrap_replicates=199, seed=77
    )
    second = summarize_studentized_log_return_gate(
        returns, _folds(), bootstrap_replicates=199, seed=77
    )
    assert first == second
    assert first["observation_count"] == 100
    assert first["alpha_one_sided"] == 0.025
    assert first["production_gate_changed"] is False
    assert first["execution_authorized"] is False


def test_candidate_rejects_invalid_simple_returns() -> None:
    report = summarize_studentized_log_return_gate(
        [0.01, -1.0, 0.02], _folds(), bootstrap_replicates=100
    )
    assert report["status"] == "INVALID_RETURN_SEQUENCE"


def test_candidate_requires_minimum_observations_and_folds() -> None:
    report = summarize_studentized_log_return_gate(
        [0.001] * 99 + [0.002],
        _folds(4),
        bootstrap_replicates=100,
    )
    assert report["status"] == "INSUFFICIENT_EVIDENCE"


def test_candidate_rejects_zero_variance() -> None:
    report = summarize_studentized_log_return_gate(
        [0.001] * 100, _folds(), bootstrap_replicates=100
    )
    assert report["status"] == "INVALID_VARIANCE"
