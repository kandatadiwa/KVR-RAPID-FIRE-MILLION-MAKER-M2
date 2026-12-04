from __future__ import annotations

import numpy as np
import pytest

from kvr_rapid_fire.portfolio_confidence_hac_t_candidate import (
    _hac_mean_standard_error as reference_hac_standard_error,
)
from kvr_rapid_fire.portfolio_confidence_least_favourable_candidate import (
    generate_null_log_return_matrix,
    hac_mean_and_standard_error,
    hac_t_statistics,
    summarize_least_favourable_hac_gate,
    upper_order_statistic_rank,
)


def _folds(count: int = 5) -> list[dict[str, int]]:
    return [{"trade_count": 20} for _ in range(count)]


def test_null_matrix_generation_is_reproducible_and_strictly_above_minus_one() -> None:
    first = generate_null_log_return_matrix(
        np.random.default_rng(12345),
        simulations=20,
        sample_size=100,
        distribution="STUDENT_T5",
        process="AR1_RHO_05_GARCH11",
    )
    second = generate_null_log_return_matrix(
        np.random.default_rng(12345),
        simulations=20,
        sample_size=100,
        distribution="STUDENT_T5",
        process="AR1_RHO_05_GARCH11",
    )
    assert np.array_equal(first, second)
    assert first.shape == (20, 100)
    assert np.isfinite(first).all()
    assert (np.expm1(first) > -1.0).all()


def test_ar1_generator_recovers_predeclared_serial_dependence() -> None:
    values = generate_null_log_return_matrix(
        np.random.default_rng(67890),
        simulations=500,
        sample_size=250,
        distribution="GAUSSIAN",
        process="AR1_RHO_075",
    )
    centered = values - values.mean(axis=1, keepdims=True)
    correlations = np.sum(centered[:, 1:] * centered[:, :-1], axis=1) / np.sum(
        centered[:, :-1] ** 2, axis=1
    )
    assert float(np.mean(correlations)) == pytest.approx(0.75, abs=0.04)


def test_vectorized_hac_standard_error_matches_scalar_reference() -> None:
    rng = np.random.default_rng(98765)
    values = rng.standard_t(5, size=250) * np.sqrt(3.0 / 5.0) * 0.005
    means, errors = hac_mean_and_standard_error(values.reshape(1, -1))
    assert float(means[0]) == pytest.approx(float(np.mean(values)), abs=1e-14)
    assert float(errors[0]) == pytest.approx(
        reference_hac_standard_error(values.tolist(), lag_count=4),
        rel=1e-12,
    )
    assert float(hac_t_statistics(values.reshape(1, -1))[0]) == pytest.approx(
        float(means[0] / errors[0])
    )


def test_upper_order_rank_is_conservative_and_monotone() -> None:
    rank_small = upper_order_statistic_rank(
        3000, quantile=0.975, family_alpha=0.01, family_size=18
    )
    rank_large = upper_order_statistic_rank(
        6000, quantile=0.975, family_alpha=0.01, family_size=18
    )
    assert 2925 < rank_small < 3000
    assert rank_large > rank_small
    assert upper_order_statistic_rank(
        3000, quantile=0.975, family_alpha=0.01, family_size=54
    ) == 2954
    assert upper_order_statistic_rank(
        3000, quantile=0.975, family_alpha=0.01, family_size=36
    ) >= rank_small


def test_least_favourable_gate_uses_frozen_sample_size_critical_value() -> None:
    returns = [0.02 + (index % 7 - 3) * 0.0001 for index in range(100)]
    report = summarize_least_favourable_hac_gate(
        returns, _folds(), critical_values={100: 1.0, 250: 2.0, 500: 3.0}
    )
    assert report["status"] == "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"
    assert report["critical_value_97_5_percent"] == 1.0
    assert report["production_gate_changed"] is False
    assert report["execution_authorized"] is False


def test_least_favourable_gate_does_not_qualify_negative_returns() -> None:
    returns = [-0.01 + (index % 7 - 3) * 0.0001 for index in range(100)]
    report = summarize_least_favourable_hac_gate(
        returns, _folds(), critical_values={100: 1.0}
    )
    assert report["status"] == "NOT_QUALIFIED"
    assert report["lower_mean_log_return"] < 0.0


def test_least_favourable_gate_rejects_unsupported_sample_size_and_missing_critical() -> None:
    unsupported = summarize_least_favourable_hac_gate(
        [0.001] * 150, _folds(), critical_values={100: 1.0}
    )
    missing = summarize_least_favourable_hac_gate(
        [0.001 + (index % 3) * 0.0001 for index in range(250)],
        _folds(),
        critical_values={100: 1.0},
    )
    assert unsupported["status"] == "UNVALIDATED_SAMPLE_SIZE"
    assert missing["status"] == "MISSING_CALIBRATED_CRITICAL_VALUE"


def test_least_favourable_gate_rejects_invalid_simple_returns() -> None:
    report = summarize_least_favourable_hac_gate(
        [0.01, -1.0, 0.02], _folds(), critical_values={100: 1.0}
    )
    assert report["status"] == "INVALID_RETURN_SEQUENCE"
