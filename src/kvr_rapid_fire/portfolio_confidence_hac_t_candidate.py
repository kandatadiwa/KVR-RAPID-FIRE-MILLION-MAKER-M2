from __future__ import annotations

from math import expm1, floor, fsum, isfinite, log1p, sqrt
from statistics import NormalDist
from typing import Any

CANDIDATE_ALPHA = 0.025


def _student_t_critical_975(degrees_freedom: int) -> float:
    """Cornish-Fisher t quantile through O(df^-4), accurate for df >= 10."""
    if (
        not isinstance(degrees_freedom, int)
        or isinstance(degrees_freedom, bool)
        or degrees_freedom < 10
    ):
        raise ValueError("degrees_freedom must be an integer of at least ten")
    z = NormalDist().inv_cdf(1.0 - CANDIDATE_ALPHA)
    df = float(degrees_freedom)
    return (
        z
        + (z**3 + z) / (4.0 * df)
        + (5.0 * z**5 + 16.0 * z**3 + 3.0 * z) / (96.0 * df**2)
        + (3.0 * z**7 + 19.0 * z**5 + 17.0 * z**3 - 15.0 * z)
        / (384.0 * df**3)
        + (
            79.0 * z**9
            + 776.0 * z**7
            + 1482.0 * z**5
            - 1920.0 * z**3
            - 945.0 * z
        )
        / (92160.0 * df**4)
    )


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


def summarize_hac_t_block_df_gate(
    returns: list[float],
    folds: list[dict[str, Any]],
    *,
    minimum_observations: int = 100,
    minimum_folds: int = 5,
) -> dict[str, Any]:
    """Diagnostic-only HAC t gate with conservative dependence-block degrees of freedom.

    The reference degrees of freedom are the number of non-overlapping blocks of
    width 2 * HAC_lag + 1, minus one. This is a predeclared small-sample reference
    rule, not a production inference method.
    """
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
    if observed_se <= 0.0:
        return {
            "status": "INVALID_VARIANCE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "interpretation": "The observed HAC standard error is not positive.",
        }

    dependence_block_width = 2 * hac_lag_count + 1
    effective_block_count = observation_count // dependence_block_width
    degrees_freedom = max(1, effective_block_count - 1)
    if degrees_freedom < 10:
        return {
            "status": "INSUFFICIENT_REFERENCE_DEGREES_OF_FREEDOM",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "hac_lag_count": hac_lag_count,
            "effective_block_count": effective_block_count,
            "reference_degrees_of_freedom": degrees_freedom,
            "interpretation": (
                "The predeclared t-reference approximation requires at least ten "
                "dependence-block degrees of freedom."
            ),
        }

    critical_value = _student_t_critical_975(degrees_freedom)
    observed_t = observed_mean / observed_se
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

    qualified = lower_mean > 0.0
    return {
        "status": (
            "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"
            if qualified
            else "NOT_QUALIFIED"
        ),
        "observation_count": observation_count,
        "fold_count": fold_count,
        "alpha_one_sided": CANDIDATE_ALPHA,
        "hac_lag_count": hac_lag_count,
        "dependence_block_width": dependence_block_width,
        "effective_block_count": effective_block_count,
        "reference_degrees_of_freedom": degrees_freedom,
        "reference_distribution": "STUDENT_T",
        "critical_value_97_5_percent": critical_value,
        "observed_mean_log_return": observed_mean,
        "observed_hac_standard_error": observed_se,
        "observed_t_statistic": observed_t,
        "lower_mean_log_return": lower_mean,
        "lower_compounded_return": lower_compounded_return,
        "candidate_method": "HAC_T_BLOCK_COUNT_REFERENCE_ON_MEAN_LOG_RETURN",
        "production_gate_changed": False,
        "execution_authorized": False,
        "interpretation": (
            "Exploratory HAC t-reference candidate only. The one-sided 2.5% tail "
            "preserves the existing portfolio gate's effective lower-tail requirement. "
            "The dependence-block degrees-of-freedom rule is predeclared and is not "
            "estimated from candidate confirmation outcomes. A candidate pass means "
            "eligibility for further DEMO research only; it is not a durable-edge or "
            "live-trading authorization."
        ),
    }
