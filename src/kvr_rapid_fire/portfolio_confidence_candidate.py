from __future__ import annotations

import random
from math import ceil, expm1, floor, fsum, isfinite, log1p, sqrt
from typing import Any

CANDIDATE_ALPHA = 0.025
GARCH_OMEGA = 0.04
GARCH_ALPHA = 0.08
GARCH_BETA = 0.88
NULL_BURN_IN = 500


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


def _circular_block_sample(
    values: list[float], *, block_length: int, rng: random.Random
) -> list[float]:
    count = len(values)
    if count < 1 or not 1 <= block_length <= count:
        raise ValueError("block_length must be between one and sample size")
    sample: list[float] = []
    while len(sample) < count:
        start = rng.randrange(count)
        for offset in range(block_length):
            sample.append(values[(start + offset) % count])
            if len(sample) == count:
                break
    return sample


def _standardized_innovation(rng: random.Random, distribution: str) -> float:
    if distribution == "GAUSSIAN":
        return rng.gauss(0.0, 1.0)
    if distribution == "STUDENT_T5":
        numerator = rng.gauss(0.0, 1.0)
        chi_square = fsum(rng.gauss(0.0, 1.0) ** 2 for _ in range(5))
        return numerator / sqrt(chi_square / 5.0) / sqrt(5.0 / 3.0)
    raise ValueError("distribution must be GAUSSIAN or STUDENT_T5")


def generate_null_log_returns(
    rng: random.Random,
    *,
    sample_size: int,
    distribution: str,
    process: str,
    autocorrelation: float = 0.5,
    volatility: float = 0.005,
) -> list[float]:
    """Generate zero-mean log-return nulls for independent candidate calibration."""
    if (
        not isinstance(sample_size, int)
        or isinstance(sample_size, bool)
        or sample_size < 2
    ):
        raise ValueError("sample_size must be an integer of at least two")
    if distribution not in {"GAUSSIAN", "STUDENT_T5"}:
        raise ValueError("unsupported innovation distribution")
    if process not in {"IID", "AR1", "GARCH11", "AR1_GARCH11"}:
        raise ValueError("unsupported null process")
    if not isfinite(autocorrelation) or not 0 <= autocorrelation < 0.95:
        raise ValueError("autocorrelation must be finite and in [0, 0.95)")
    if not isfinite(volatility) or not 0 < volatility < 0.1:
        raise ValueError("volatility must be finite and in (0, 0.1)")
    total = sample_size + NULL_BURN_IN
    innovations: list[float] = []
    if process in {"GARCH11", "AR1_GARCH11"}:
        conditional_variance = 1.0
        previous_innovation = 0.0
        for _ in range(total):
            shock = _standardized_innovation(rng, distribution)
            innovation = sqrt(conditional_variance) * shock
            innovations.append(innovation)
            conditional_variance = (
                GARCH_OMEGA
                + GARCH_ALPHA * innovation * innovation
                + GARCH_BETA * conditional_variance
            )
    else:
        innovations = [
            _standardized_innovation(rng, distribution) for _ in range(total)
        ]

    if process in {"AR1", "AR1_GARCH11"}:
        scale = sqrt(1.0 - autocorrelation * autocorrelation)
        previous = 0.0
        filtered: list[float] = []
        for innovation in innovations:
            previous = autocorrelation * previous + scale * innovation
            filtered.append(previous)
        path = filtered[-sample_size:]
    else:
        path = innovations[-sample_size:]
    return [value * volatility for value in path]


def summarize_studentized_log_return_gate(
    returns: list[float],
    folds: list[dict[str, Any]],
    *,
    bootstrap_replicates: int = 999,
    seed: int = 42,
    minimum_observations: int = 100,
    minimum_folds: int = 5,
) -> dict[str, Any]:
    """Diagnostic-only one-sided studentized block-bootstrap gate on log returns.

    H0 is E[log(1 + simple_return)] <= 0. A 97.5th-percentile bootstrap-t
    critical value preserves the existing gate's effective 2.5% one-sided tail.
    This candidate is not connected to the production gate or execution path.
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

    log_returns = [float(value) for value in returns]
    # log1p is numerically stable for small simple returns.
    log_returns = [log1p(value) for value in log_returns]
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
    block_length = min(
        observation_count, max(2, ceil(observation_count ** (1.0 / 3.0)))
    )
    centered = [value - observed_mean for value in log_returns]
    rng = random.Random(seed)
    bootstrap_t_statistics: list[float] = []
    exceedances = 0
    for _ in range(bootstrap_replicates):
        sample = _circular_block_sample(
            centered, block_length=block_length, rng=rng
        )
        sample_mean = fsum(sample) / observation_count
        sample_se = _hac_mean_standard_error(
            sample, lag_count=hac_lag_count
        )
        statistic = sample_mean / sample_se if sample_se > 0 else 0.0
        bootstrap_t_statistics.append(statistic)
        exceedances += statistic >= observed_t

    critical_value = _percentile(bootstrap_t_statistics, 1.0 - CANDIDATE_ALPHA)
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
        "block_length": block_length,
        "hac_lag_count": hac_lag_count,
        "alpha_one_sided": CANDIDATE_ALPHA,
        "observed_mean_log_return": observed_mean,
        "observed_hac_standard_error": observed_se,
        "observed_t_statistic": observed_t,
        "bootstrap_t_97_5_percentile": critical_value,
        "lower_mean_log_return": lower_mean,
        "lower_compounded_return": lower_compounded_return,
        "bootstrap_p_value": p_value,
        "candidate_method": "CIRCULAR_BLOCK_BOOTSTRAP_T_ON_MEAN_LOG_RETURN_WITH_HAC_STUDENTIZATION",
        "production_gate_changed": False,
        "execution_authorized": False,
        "interpretation": (
            "Exploratory candidate only. The null is non-positive mean log return; "
            "the 97.5th bootstrap-t critical value preserves a 2.5% one-sided tail. "
            "A candidate pass means only eligibility for further DEMO research. "
            "It does not alter production qualification, strategy, risk, or execution."
        ),
    }
