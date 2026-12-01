from __future__ import annotations

import random
from math import expm1, floor, fsum, isfinite, log1p, sqrt
from typing import Any

from kvr_rapid_fire.portfolio_confidence_candidate import (
    generate_null_log_returns,
)

CANDIDATE_ALPHA = 0.025


def _percentile(values: list[float], probability: float) -> float:
    if not values or not 0 <= probability <= 1:
        raise ValueError("percentile requires values and a probability in [0, 1]")
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _hac_mean_standard_error(values: list[float], *, lag_count: int) -> float:
    """Newey-West/Bartlett HAC standard error for a sample mean."""
    count = len(values)
    if count < 2:
        raise ValueError("at least two observations are required")
    if (
        not isinstance(lag_count, int)
        or isinstance(lag_count, bool)
        or not 0 <= lag_count < count
    ):
        raise ValueError("lag_count must be an integer in [0, n-1]")
    mean = fsum(values) / count
    centered = [value - mean for value in values]
    long_run_variance = fsum(value * value for value in centered) / count
    for lag in range(1, lag_count + 1):
        covariance = fsum(
            centered[index] * centered[index - lag]
            for index in range(lag, count)
        ) / count
        weight = 1.0 - lag / (lag_count + 1)
        long_run_variance += 2.0 * weight * covariance
    return sqrt(max(long_run_variance, 0.0) / count)


def _dependent_gaussian_multipliers(
    rng: random.Random, *, sample_size: int, lag_count: int
) -> list[float]:
    """Generate Mammen multipliers with Bartlett autocorrelation through lag_count.

    A moving average of lag_count + 1 independent standard normals has covariance
    K(h) = 1 - |h| / (lag_count + 1) for |h| <= lag_count and zero thereafter.
    This is the dependent-wild multiplier kernel paired with the HAC estimator.
    """
    if (
        not isinstance(sample_size, int)
        or isinstance(sample_size, bool)
        or sample_size < 2
    ):
        raise ValueError("sample_size must be an integer of at least two")
    if (
        not isinstance(lag_count, int)
        or isinstance(lag_count, bool)
        or not 0 <= lag_count < sample_size
    ):
        raise ValueError("lag_count must be an integer in [0, n-1]")

    window = lag_count + 1
    root_five = sqrt(5.0)
    low_value = (1.0 - root_five) / 2.0
    high_value = (1.0 + root_five) / 2.0
    low_probability = (root_five + 1.0) / (2.0 * root_five)
    innovations = [
        low_value if rng.random() < low_probability else high_value
        for _ in range(sample_size + lag_count)
    ]
    prefix = [0.0]
    for value in innovations:
        prefix.append(prefix[-1] + value)
    scale = sqrt(window)
    return [
        (prefix[index + window] - prefix[index]) / scale
        for index in range(sample_size)
    ]


def summarize_dependent_wild_log_return_gate(
    returns: list[float],
    folds: list[dict[str, Any]],
    *,
    bootstrap_replicates: int = 999,
    seed: int = 42,
    minimum_observations: int = 100,
    minimum_folds: int = 5,
) -> dict[str, Any]:
    """Diagnostic-only dependent-wild bootstrap test for mean log return.

    The observed statistic is the mean log return divided by its Bartlett HAC
    standard error. Mammen dependent multipliers use the same Bartlett kernel;
    their conditional covariance therefore matches the HAC long-run variance
    estimator for the centered observations. This is a research candidate only.
    """
    if (
        not isinstance(bootstrap_replicates, int)
        or isinstance(bootstrap_replicates, bool)
        or bootstrap_replicates < 100
    ):
        raise ValueError("bootstrap_replicates must be an integer of at least 100")
    if (
        not isinstance(minimum_observations, int)
        or isinstance(minimum_observations, bool)
        or minimum_observations < 2
        or not isinstance(minimum_folds, int)
        or isinstance(minimum_folds, bool)
        or minimum_folds < 1
    ):
        raise ValueError("minimum evidence thresholds must be positive integers")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    if not isinstance(returns, list) or not isinstance(folds, list):
        raise ValueError("returns and folds must be lists")
    if any(
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not isfinite(float(value))
        or float(value) <= -1.0
        for value in returns
    ):
        return {
            "status": "INVALID_RETURN_SEQUENCE",
            "observation_count": 0,
            "fold_count": 0,
            "interpretation": "Every simple return must be finite and greater than -100%.",
        }
    if any(not isinstance(fold, dict) for fold in folds):
        return {
            "status": "INVALID_FOLD_DATA",
            "observation_count": len(returns),
            "fold_count": 0,
            "interpretation": "Every fold summary must be an object.",
        }

    fold_count = 0
    for fold in folds:
        trade_count = fold.get("trade_count")
        if (
            not isinstance(trade_count, int)
            or isinstance(trade_count, bool)
            or trade_count < 0
        ):
            return {
                "status": "INVALID_FOLD_DATA",
                "observation_count": len(returns),
                "fold_count": 0,
                "interpretation": "Fold trade_count must be a non-negative integer.",
            }
        fold_count += trade_count > 0

    observation_count = len(returns)
    if observation_count < minimum_observations or fold_count < minimum_folds:
        return {
            "status": "INSUFFICIENT_EVIDENCE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "minimum_observations": minimum_observations,
            "minimum_folds": minimum_folds,
            "interpretation": "The candidate retains minimum observation and fold requirements.",
        }

    log_returns = [log1p(float(value)) for value in returns]
    observed_mean = fsum(log_returns) / observation_count
    hac_lag_count = min(
        observation_count - 1,
        max(1, floor(4.0 * (observation_count / 100.0) ** (2.0 / 9.0))),
    )
    observed_se = _hac_mean_standard_error(
        log_returns, lag_count=hac_lag_count
    )
    if observed_se <= 0:
        return {
            "status": "INVALID_VARIANCE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "interpretation": "The observed HAC standard error is not positive.",
        }

    observed_t = observed_mean / observed_se
    centered = [value - observed_mean for value in log_returns]
    rng = random.Random(seed)
    exceedances = 0
    bootstrap_statistics: list[float] = []
    for _ in range(bootstrap_replicates):
        multipliers = _dependent_gaussian_multipliers(
            rng, sample_size=observation_count, lag_count=hac_lag_count
        )
        bootstrap_mean = fsum(
            value * multiplier
            for value, multiplier in zip(centered, multipliers, strict=True)
        ) / observation_count
        statistic = bootstrap_mean / observed_se
        bootstrap_statistics.append(statistic)
        exceedances += statistic >= observed_t

    critical_value = _percentile(
        bootstrap_statistics, 1.0 - CANDIDATE_ALPHA
    )
    lower_mean = observed_mean - critical_value * observed_se
    try:
        lower_compounded_return = expm1(observation_count * lower_mean)
    except OverflowError:
        return {
            "status": "NUMERIC_OVERFLOW",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "interpretation": "The lower compounded-return bound exceeded numeric range.",
        }
    p_value = (exceedances + 1) / (bootstrap_replicates + 1)
    qualified = lower_mean > 0.0 and p_value <= CANDIDATE_ALPHA

    return {
        "status": (
            "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"
            if qualified
            else "NOT_QUALIFIED"
        ),
        "observation_count": observation_count,
        "fold_count": fold_count,
        "bootstrap_replicates": bootstrap_replicates,
        "alpha_one_sided": CANDIDATE_ALPHA,
        "hac_lag_count": hac_lag_count,
        "multiplier_kernel": "BARTLETT_DEPENDENT_MAMMEN",
        "observed_mean_log_return": observed_mean,
        "observed_hac_standard_error": observed_se,
        "observed_t_statistic": observed_t,
        "bootstrap_t_97_5_percentile": critical_value,
        "lower_mean_log_return": lower_mean,
        "lower_compounded_return": lower_compounded_return,
        "bootstrap_p_value": p_value,
        "candidate_method": "DEPENDENT_WILD_BOOTSTRAP_HAC_T_ON_MEAN_LOG_RETURN",
        "production_gate_changed": False,
        "execution_authorized": False,
        "interpretation": (
            "Exploratory dependent-wild-bootstrap candidate only. The 2.5% "
            "one-sided tail preserves the existing gate's effective lower-tail "
            "confidence requirement. A candidate pass means only eligibility for "
            "further DEMO research; it does not establish a durable edge or "
            "authorize live trading."
        ),
    }
