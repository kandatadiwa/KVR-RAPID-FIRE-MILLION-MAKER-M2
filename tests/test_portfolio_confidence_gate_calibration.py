from __future__ import annotations

from math import sqrt

import pytest

from scripts.run_portfolio_confidence_gate_calibration import _null_returns


def _sample_moments(values: list[float]) -> tuple[float, float, float]:
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    lag_covariance = sum(
        (values[index] - mean) * (values[index - 1] - mean)
        for index in range(1, len(values))
    ) / (len(values) - 1)
    return mean, sqrt(variance), lag_covariance / variance


@pytest.mark.parametrize("distribution", ["GAUSSIAN", "STUDENT_T5"])
@pytest.mark.parametrize("rho", [0.0, 0.5])
def test_portfolio_null_generator_has_declared_marginal_scale_and_dependence(
    distribution: str, rho: float
) -> None:
    import random

    values = _null_returns(
        random.Random(814_721),
        sample_size=40_000,
        distribution=distribution,
        autocorrelation=rho,
        volatility=0.005,
    )

    mean, standard_deviation, lag_one_correlation = _sample_moments(values)

    assert all(value > -1.0 for value in values)
    assert abs(mean) < 0.00003
    assert standard_deviation == pytest.approx(0.005, rel=0.08)
    assert lag_one_correlation == pytest.approx(rho, abs=0.06)


def test_portfolio_null_generator_is_reproducible() -> None:
    import random

    first = _null_returns(
        random.Random(271_828),
        sample_size=500,
        distribution="STUDENT_T5",
        autocorrelation=0.5,
        volatility=0.005,
    )
    second = _null_returns(
        random.Random(271_828),
        sample_size=500,
        distribution="STUDENT_T5",
        autocorrelation=0.5,
        volatility=0.005,
    )

    assert first == second
