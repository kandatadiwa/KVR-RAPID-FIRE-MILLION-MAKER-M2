from __future__ import annotations

from math import ceil, exp, expm1, floor, fsum, isfinite, lgamma, log, log1p, sqrt
from typing import Any

import numpy as np

CANDIDATE_ALPHA = 0.025
SUPPORTED_SAMPLE_SIZES = (100, 250, 500)
DISTRIBUTIONS = ("GAUSSIAN", "STUDENT_T5", "STUDENT_T3")
PROCESSES = (
    "IID",
    "AR1_RHO_05",
    "AR1_RHO_075",
    "GARCH11",
    "AR1_RHO_05_GARCH11",
    "AR1_RHO_075_GARCH11",
)
AR1_RHO = {"AR1_RHO_05": 0.5, "AR1_RHO_075": 0.75}
GARCH_PARAMETERS = {"omega": 0.04, "alpha": 0.08, "beta": 0.88}
VOLATILITY = 0.005
BURN_IN = 500
CALIBRATION_SIMULATIONS = 3000
SCREEN_SIMULATIONS = 2000
CALIBRATION_SEED = 1010101
SCREEN_SEED = 2020202
CONFIRMATION_SEED = 3030303
CALIBRATION_FAMILY_ALPHA = 0.01


def _innovations(
    rng: np.random.Generator, shape: tuple[int, int], distribution: str
) -> np.ndarray:
    if distribution == "GAUSSIAN":
        return rng.standard_normal(shape)
    if distribution == "STUDENT_T5":
        return rng.standard_t(5, size=shape) * sqrt(3.0 / 5.0)
    if distribution == "STUDENT_T3":
        return rng.standard_t(3, size=shape) * sqrt(1.0 / 3.0)
    raise ValueError(f"unsupported innovation distribution: {distribution}")


def generate_null_log_return_matrix(
    rng: np.random.Generator,
    *,
    simulations: int,
    sample_size: int,
    distribution: str,
    process: str,
    volatility: float = VOLATILITY,
    burn_in: int = BURN_IN,
) -> np.ndarray:
    """Generate zero-mean IID, AR(1), GARCH, and combined log-return paths."""
    if (
        not isinstance(simulations, int)
        or isinstance(simulations, bool)
        or simulations < 1
    ):
        raise ValueError("simulations must be a positive integer")
    if sample_size not in SUPPORTED_SAMPLE_SIZES:
        raise ValueError("sample_size is outside the predeclared candidate grid")
    if not isinstance(burn_in, int) or isinstance(burn_in, bool) or burn_in < 0:
        raise ValueError("burn_in must be a non-negative integer")
    if not isfinite(volatility) or volatility <= 0:
        raise ValueError("volatility must be finite and positive")
    if process not in PROCESSES:
        raise ValueError(f"unsupported null process: {process}")

    total = sample_size + burn_in
    innovations = _innovations(rng, (simulations, total), distribution)
    if process == "IID":
        values = innovations
    elif process in AR1_RHO:
        rho = AR1_RHO[process]
        values = np.empty_like(innovations)
        values[:, 0] = innovations[:, 0]
        scale = sqrt(1.0 - rho * rho)
        for index in range(1, total):
            values[:, index] = (
                rho * values[:, index - 1] + scale * innovations[:, index]
            )
    elif process == "GARCH11":
        values = np.empty_like(innovations)
        variance = np.ones(simulations, dtype=np.float64)
        omega = GARCH_PARAMETERS["omega"]
        alpha = GARCH_PARAMETERS["alpha"]
        beta = GARCH_PARAMETERS["beta"]
        for index in range(total):
            current = np.sqrt(variance) * innovations[:, index]
            values[:, index] = current
            variance = omega + alpha * current * current + beta * variance
    else:
        rho = 0.5 if process == "AR1_RHO_05_GARCH11" else 0.75
        garch = np.empty_like(innovations)
        variance = np.ones(simulations, dtype=np.float64)
        omega = GARCH_PARAMETERS["omega"]
        alpha = GARCH_PARAMETERS["alpha"]
        beta = GARCH_PARAMETERS["beta"]
        for index in range(total):
            current = np.sqrt(variance) * innovations[:, index]
            garch[:, index] = current
            variance = omega + alpha * current * current + beta * variance
        values = np.empty_like(garch)
        values[:, 0] = garch[:, 0]
        scale = sqrt(1.0 - rho * rho)
        for index in range(1, total):
            values[:, index] = rho * values[:, index - 1] + scale * garch[:, index]

    return np.asarray(values[:, burn_in:] * volatility, dtype=np.float64)


def hac_mean_and_standard_error(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized Newey-West/Bartlett mean and standard error for each row."""
    matrix = np.asarray(values, dtype=np.float64)
    if matrix.ndim != 2 or matrix.shape[1] < 2:
        raise ValueError("values must be a two-dimensional matrix with at least two columns")
    if not np.isfinite(matrix).all():
        raise ValueError("values must contain only finite numbers")
    count = matrix.shape[1]
    lag_count = min(
        count - 1,
        max(1, floor(4.0 * (count / 100.0) ** (2.0 / 9.0))),
    )
    means = matrix.mean(axis=1)
    centered = matrix - means[:, None]
    long_run_variance = np.sum(centered * centered, axis=1) / count
    for lag in range(1, lag_count + 1):
        covariance = np.sum(
            centered[:, lag:] * centered[:, :-lag], axis=1
        ) / count
        long_run_variance += 2.0 * (1.0 - lag / (lag_count + 1)) * covariance
    standard_errors = np.sqrt(np.maximum(long_run_variance, 0.0) / count)
    return means, standard_errors


def hac_t_statistics(values: np.ndarray) -> np.ndarray:
    means, standard_errors = hac_mean_and_standard_error(values)
    if np.any(standard_errors <= 0.0):
        raise ValueError("HAC standard errors must be positive")
    return means / standard_errors


def upper_order_statistic_rank(
    simulations: int,
    *,
    quantile: float = 0.975,
    family_alpha: float = CALIBRATION_FAMILY_ALPHA,
    family_size: int,
) -> int:
    """Exact-binomial rank for a family-wise upper quantile bound."""
    if (
        not isinstance(simulations, int)
        or isinstance(simulations, bool)
        or simulations < 100
    ):
        raise ValueError("simulations must be an integer of at least 100")
    if not 0.0 < quantile < 1.0:
        raise ValueError("quantile must be between zero and one")
    if not 0.0 < family_alpha < 1.0:
        raise ValueError("family_alpha must be between zero and one")
    if not isinstance(family_size, int) or isinstance(family_size, bool) or family_size < 1:
        raise ValueError("family_size must be a positive integer")
    tail_probability = family_alpha / family_size
    mode = min(simulations, floor((simulations + 1) * quantile))
    log_mass = (
        lgamma(simulations + 1)
        - lgamma(mode + 1)
        - lgamma(simulations - mode + 1)
        + mode * log(quantile)
        + (simulations - mode) * log1p(-quantile)
    )
    masses = [0.0] * (simulations + 1)
    masses[mode] = exp(log_mass)
    for index in range(mode, simulations):
        masses[index + 1] = (
            masses[index]
            * (simulations - index)
            / (index + 1)
            * quantile
            / (1.0 - quantile)
        )
    upper_tail = 0.0
    for index in range(simulations, mode - 1, -1):
        upper_tail = fsum((upper_tail, masses[index]))
        if upper_tail > tail_probability:
            return min(simulations, max(1, index + 1))
    return max(1, mode)


def summarize_least_favourable_hac_gate(
    returns: list[float],
    folds: list[dict[str, Any]],
    *,
    critical_values: dict[int, float],
    minimum_observations: int = 100,
    minimum_folds: int = 5,
) -> dict[str, Any]:
    """Diagnostic-only finite-sample HAC gate using frozen least-favourable criticals."""
    if (
        not isinstance(minimum_observations, int)
        or isinstance(minimum_observations, bool)
        or minimum_observations < 2
        or not isinstance(minimum_folds, int)
        or isinstance(minimum_folds, bool)
        or minimum_folds < 1
    ):
        raise ValueError("minimum evidence thresholds must be positive integers")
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
    if observation_count not in SUPPORTED_SAMPLE_SIZES:
        return {
            "status": "UNVALIDATED_SAMPLE_SIZE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "supported_sample_sizes": list(SUPPORTED_SAMPLE_SIZES),
            "interpretation": "The candidate is restricted to its predeclared sample sizes.",
        }
    if observation_count < minimum_observations or fold_count < minimum_folds:
        return {
            "status": "INSUFFICIENT_EVIDENCE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "minimum_observations": minimum_observations,
            "minimum_folds": minimum_folds,
            "interpretation": "The candidate retains minimum observation and fold requirements.",
        }
    critical = critical_values.get(observation_count)
    if (
        not isinstance(critical, (int, float))
        or isinstance(critical, bool)
        or not isfinite(float(critical))
        or float(critical) <= 0.0
    ):
        return {
            "status": "MISSING_CALIBRATED_CRITICAL_VALUE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "interpretation": (
                "No frozen least-favourable critical value exists for this sample size."
            ),
        }

    log_returns = np.asarray([log1p(float(value)) for value in returns], dtype=np.float64)
    means, standard_errors = hac_mean_and_standard_error(log_returns.reshape(1, -1))
    mean = float(means[0])
    standard_error = float(standard_errors[0])
    if standard_error <= 0.0:
        return {
            "status": "INVALID_VARIANCE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "interpretation": "The observed HAC standard error is not positive.",
        }
    lower_mean = mean - float(critical) * standard_error
    try:
        lower_compounded_return = expm1(observation_count * lower_mean)
    except OverflowError:
        return {
            "status": "NUMERIC_OVERFLOW",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "interpretation": "The lower compounded-return bound exceeded numeric range.",
        }
    return {
        "status": (
            "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"
            if lower_mean > 0.0 else "NOT_QUALIFIED"
        ),
        "observation_count": observation_count,
        "fold_count": fold_count,
        "alpha_one_sided": CANDIDATE_ALPHA,
        "candidate_method": "LEAST_FAVOURABLE_FINITE_SAMPLE_HAC_T_ON_MEAN_LOG_RETURN",
        "hac_lag_count": min(
            observation_count - 1,
            max(1, floor(4.0 * (observation_count / 100.0) ** (2.0 / 9.0))),
        ),
        "critical_value_97_5_percent": float(critical),
        "observed_mean_log_return": mean,
        "observed_hac_standard_error": standard_error,
        "lower_mean_log_return": lower_mean,
        "lower_compounded_return": lower_compounded_return,
        "production_gate_changed": False,
        "execution_authorized": False,
        "interpretation": (
            "Exploratory least-favourable finite-sample HAC candidate only. Its fixed "
            "critical value is the maximum family-wise upper order-statistic bound "
            "across the predeclared synthetic null grid for this sample size. It is "
            "not a production inference method or a market-edge claim."
        ),
    }
