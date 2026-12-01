from __future__ import annotations

from math import expm1, fsum, isfinite, log1p, sqrt
from typing import Any

CANDIDATE_ALPHA = 0.025
SUPPORTED_SAMPLE_SIZES = (100, 250)
SELF_NORMALIZED_CRITICAL = 6.82
REFERENCE_PATHS_PER_SAMPLE_SIZE = 500_000
REFERENCE_SEED_N100 = 8_675_409
REFERENCE_SEED_N250 = 8_675_559
REFERENCE_UPPER_ORDER_STATISTIC = 487_756


def _self_normalized_mean_statistic(
    log_returns: list[float],
) -> tuple[float, float, float]:
    """Return mean, self-normalizer, and one-sided self-normalized statistic."""
    count = len(log_returns)
    if count < 2:
        raise ValueError("at least two log returns are required")
    total = fsum(log_returns)
    cumulative = 0.0
    bridge_squares: list[float] = []
    for index, value in enumerate(log_returns, start=1):
        cumulative += value
        bridge = cumulative - (index / count) * total
        bridge_squares.append(bridge * bridge)
    denominator = sqrt(fsum(bridge_squares))
    scale = sqrt(fsum(value * value for value in log_returns))
    if denominator <= max(1e-15, scale * 1e-12):
        return total / count, 0.0, 0.0
    statistic = sqrt(count) * total / denominator
    return total / count, denominator, statistic


def summarize_self_normalized_log_return_gate(
    returns: list[float],
    folds: list[dict[str, Any]],
    *,
    minimum_observations: int = 100,
    minimum_folds: int = 5,
) -> dict[str, Any]:
    """Diagnostic-only self-normalized lower-bound test for mean log return.

    The partial-sum bridge denominator self-normalizes the mean statistic for
    unknown long-run scale. The fixed 6.82 critical value is rounded above the
    99% Monte Carlo upper confidence bounds of the 97.5th-percentile Gaussian
    random-walk reference at n=100 and n=250.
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
    if observation_count not in SUPPORTED_SAMPLE_SIZES:
        return {
            "status": "UNVALIDATED_SAMPLE_SIZE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "supported_sample_sizes": list(SUPPORTED_SAMPLE_SIZES),
            "interpretation": (
                "The candidate is restricted to sample sizes covered by its "
                "predeclared Gaussian reference simulation."
            ),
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

    log_returns = [log1p(float(value)) for value in returns]
    observed_mean, denominator, observed_statistic = (
        _self_normalized_mean_statistic(log_returns)
    )
    if denominator <= 0.0:
        return {
            "status": "INVALID_VARIANCE",
            "observation_count": observation_count,
            "fold_count": fold_count,
            "interpretation": "The self-normalizing partial-sum bridge is not positive.",
        }

    lower_mean = observed_mean - (
        SELF_NORMALIZED_CRITICAL * denominator / observation_count**1.5
    )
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
        "reference_distribution": "GAUSSIAN_RANDOM_WALK_SELF_NORMALIZED",
        "self_normalized_critical_value": SELF_NORMALIZED_CRITICAL,
        "observed_mean_log_return": observed_mean,
        "self_normalizing_denominator": denominator,
        "observed_self_normalized_statistic": observed_statistic,
        "lower_mean_log_return": lower_mean,
        "lower_compounded_return": lower_compounded_return,
        "candidate_method": "SELF_NORMALIZED_PARTIAL_SUM_BRIDGE_ON_MEAN_LOG_RETURN",
        "reference_simulation": {
            "paths_per_sample_size": REFERENCE_PATHS_PER_SAMPLE_SIZE,
            "sample_sizes": [100, 250],
            "seed_n100": REFERENCE_SEED_N100,
            "seed_n250": REFERENCE_SEED_N250,
            "upper_order_statistic_index": REFERENCE_UPPER_ORDER_STATISTIC,
            "critical_value_97_5_point_estimates": {
                "100": 6.7612656682,
                "250": 6.7352973404,
            },
            "critical_value_99_percent_upper_bounds": {
                "100": 6.8051273189,
                "250": 6.7804728218,
            },
        },
        "production_gate_changed": False,
        "execution_authorized": False,
        "interpretation": (
            "Exploratory self-normalized mean-log-return candidate only. The partial-sum "
            "bridge denominator avoids estimating a separate HAC bandwidth. The fixed "
            "critical value is conservative relative to the simulated Gaussian "
            "reference quantiles but still requires the predeclared IID, dependence, "
            "heavy-tail, and combined null grid. A candidate pass is eligibility for "
            "further DEMO research only; it is not a durable-edge or live-trading "
            "authorization."
        ),
    }
