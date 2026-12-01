from __future__ import annotations

import math
import random

import pytest

from kvr_rapid_fire.portfolio_confidence_candidate import generate_null_log_returns
from kvr_rapid_fire.portfolio_confidence_dwb_candidate import (
    CANDIDATE_ALPHA,
    _dependent_mammen_multipliers,
    _hac_mean_standard_error,
    summarize_dependent_wild_log_return_gate,
)


def _folds(count: int = 5) -> list[dict[str, int]]:
    return [{"trade_count": 20} for _ in range(count)]


def _lag_correlation(values: list[float], lag: int) -> float:
    mean = sum(values) / len(values)
    centered = [value - mean for value in values]
    denominator = sum(value * value for value in centered)
    numerator = sum(
        centered[index] * centered[index - lag]
        for index in range(lag, len(values))
    )
    return numerator / denominator


def test_mammen_innovations_have_declared_first_three_moments() -> None:
    values = _dependent_mammen_multipliers(
        random.Random(20261201), sample_size=60_000, lag_count=0
    )
    mean = sum(values) / len(values)
    centered = [value - mean for value in values]
    variance = sum(value * value for value in centered) / len(centered)
    third_moment = sum(value**3 for value in centered) / len(centered)

    assert mean == pytest.approx(0.0, abs=0.015)
    assert variance == pytest.approx(1.0, abs=0.025)
    assert third_moment == pytest.approx(1.0, abs=0.04)


def test_dependent_mammen_kernel_matches_bartlett_covariance() -> None:
    values = _dependent_mammen_multipliers(
        random.Random(2026), sample_size=60_000, lag_count=4
    )

    assert _lag_correlation(values, 1) == pytest.approx(0.8, abs=0.025)
    assert _lag_correlation(values, 2) == pytest.approx(0.6, abs=0.025)
    assert _lag_correlation(values, 3) == pytest.approx(0.4, abs=0.025)
    assert _lag_correlation(values, 4) == pytest.approx(0.2, abs=0.025)
    assert _lag_correlation(values, 5) == pytest.approx(0.0, abs=0.025)


def test_dependent_mammen_conditional_variance_matches_hac_estimator() -> None:
    residuals = [
        math.sin(index / 4.0) + 0.3 * math.cos(index / 9.0)
        for index in range(40)
    ]
    mean = sum(residuals) / len(residuals)
    residuals = [value - mean for value in residuals]
    lag_count = 4
    hac_variance = _hac_mean_standard_error(
        residuals, lag_count=lag_count
    ) ** 2
    sample_size = len(residuals)
    direct_variance = sum(value * value for value in residuals)
    for lag in range(1, lag_count + 1):
        weight = 1.0 - lag / (lag_count + 1)
        direct_variance += 2.0 * weight * sum(
            residuals[index] * residuals[index - lag]
            for index in range(lag, sample_size)
        )
    direct_variance /= sample_size * sample_size

    assert direct_variance == pytest.approx(hac_variance, rel=1e-12, abs=1e-15)


def test_dependent_wild_mammen_variance_is_hac_consistent() -> None:
    residuals = [
        math.sin(index / 3.0) + 0.2 * math.cos(index / 5.0)
        for index in range(30)
    ]
    mean = sum(residuals) / len(residuals)
    residuals = [value - mean for value in residuals]
    lag_count = 3
    expected_variance = _hac_mean_standard_error(
        residuals, lag_count=lag_count
    ) ** 2
    rng = random.Random(99173)
    bootstrap_means = []
    for _ in range(4_000):
        multipliers = _dependent_mammen_multipliers(
            rng, sample_size=len(residuals), lag_count=lag_count
        )
        bootstrap_means.append(
            sum(
                value * multiplier
                for value, multiplier in zip(residuals, multipliers, strict=True)
            )
            / len(residuals)
        )
    mean = sum(bootstrap_means) / len(bootstrap_means)
    empirical_variance = sum(
        (value - mean) ** 2 for value in bootstrap_means
    ) / (len(bootstrap_means) - 1)

    assert empirical_variance == pytest.approx(expected_variance, rel=0.08)


def test_candidate_null_generator_covers_all_declared_processes() -> None:
    for process in ("IID", "AR1", "GARCH11", "AR1_GARCH11"):
        for distribution in ("GAUSSIAN", "STUDENT_T5"):
            first = generate_null_log_returns(
                random.Random(123456),
                sample_size=500,
                distribution=distribution,
                process=process,
                autocorrelation=0.5,
                volatility=0.005,
            )
            second = generate_null_log_returns(
                random.Random(123456),
                sample_size=500,
                distribution=distribution,
                process=process,
                autocorrelation=0.5,
                volatility=0.005,
            )
            assert first == second
            assert len(first) == 500
            assert all(math.isfinite(value) for value in first)
            assert all(math.expm1(value) > -1.0 for value in first)


def test_candidate_gate_is_reproducible_and_diagnostic_only() -> None:
    returns = [0.001 + (index % 7 - 3) * 0.0001 for index in range(100)]
    first = summarize_dependent_wild_log_return_gate(
        returns, _folds(), bootstrap_replicates=199, seed=77
    )
    second = summarize_dependent_wild_log_return_gate(
        returns, _folds(), bootstrap_replicates=199, seed=77
    )

    assert first == second
    assert first["observation_count"] == 100
    assert first["alpha_one_sided"] == CANDIDATE_ALPHA == 0.025
    assert first["candidate_method"] == "DEPENDENT_WILD_BOOTSTRAP_HAC_T_ON_MEAN_LOG_RETURN"
    assert first["production_gate_changed"] is False
    assert first["execution_authorized"] is False


def test_candidate_rejects_invalid_simple_returns() -> None:
    report = summarize_dependent_wild_log_return_gate(
        [0.01, -1.0, 0.02], _folds(), bootstrap_replicates=100
    )
    assert report["status"] == "INVALID_RETURN_SEQUENCE"


def test_candidate_requires_minimum_observations_and_folds() -> None:
    report = summarize_dependent_wild_log_return_gate(
        [0.001] * 99 + [0.002],
        _folds(4),
        bootstrap_replicates=100,
    )
    assert report["status"] == "INSUFFICIENT_EVIDENCE"


def test_candidate_rejects_zero_variance() -> None:
    report = summarize_dependent_wild_log_return_gate(
        [0.001] * 100, _folds(), bootstrap_replicates=100
    )
    assert report["status"] == "INVALID_VARIANCE"
