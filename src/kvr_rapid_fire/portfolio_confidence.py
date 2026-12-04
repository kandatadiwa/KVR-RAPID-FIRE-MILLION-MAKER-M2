from __future__ import annotations

import random
from math import ceil, isfinite
from typing import Any


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _path_metrics(returns: list[float]) -> tuple[float, float]:
    equity = 1.0
    peak = 1.0
    maximum_drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        maximum_drawdown = max(maximum_drawdown, 1 - equity / peak)
    return equity - 1, maximum_drawdown


def _bootstrap_sensitivity(
    returns: list[float],
    *,
    block_length: int,
    replicates: int,
    seed: int,
) -> dict[str, float | int]:
    rng = random.Random(seed)
    boot_returns: list[float] = []
    boot_drawdowns: list[float] = []
    while len(boot_returns) < replicates:
        sample: list[float] = []
        while len(sample) < len(returns):
            start = rng.randrange(len(returns))
            for offset in range(block_length):
                sample.append(returns[(start + offset) % len(returns)])
                if len(sample) == len(returns):
                    break
        total_return, maximum_drawdown = _path_metrics(sample)
        boot_returns.append(total_return)
        boot_drawdowns.append(maximum_drawdown)
    return {
        "block_length": block_length,
        "replicates": replicates,
        "net_return_ci_95_lower": _percentile(boot_returns, 0.025),
        "net_return_ci_95_upper": _percentile(boot_returns, 0.975),
        "probability_positive_net_return": (
            sum(value > 0 for value in boot_returns) / replicates
        ),
        "bootstrap_max_drawdown_p95": _percentile(boot_drawdowns, 0.95),
    }


def summarize_bootstrap_edge_confidence(
    equity_curve: list[dict[str, Any]],
    folds: list[dict[str, Any]],
    *,
    bootstrap_replicates: int = 2000,
    minimum_observations: int = 100,
    minimum_folds: int = 5,
    seed: int = 42,
    sensitivity_replicates: int | None = None,
) -> dict[str, Any]:
    """Estimate held-out portfolio return uncertainty with a moving-block bootstrap.

    The resampling unit is the chronological portfolio exit-event return. Circular
    blocks preserve local serial dependence. Results are descriptive research
    evidence, not a p-value, proof of a tradable edge, or execution authorization.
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
    if sensitivity_replicates is not None and (
        not isinstance(sensitivity_replicates, int)
        or isinstance(sensitivity_replicates, bool)
        or sensitivity_replicates < 0
    ):
        raise ValueError("sensitivity_replicates must be a non-negative integer or None")
    if not isinstance(equity_curve, list) or not isinstance(folds, list):
        raise ValueError("equity_curve and folds must be lists")

    points: list[tuple[int, float]] = []
    for index, point in enumerate(equity_curve):
        if not isinstance(point, dict):
            return {
                "status": "INVALID_EQUITY_SEQUENCE",
                "observation_count": 0,
                "fold_count": 0,
                "invalid_point_index": index,
                "interpretation": "Every equity observation must be an object.",
            }
        timestamp = point.get("time")
        equity = point.get("equity")
        if (
            not isinstance(timestamp, (int, float))
            or isinstance(timestamp, bool)
            or not isfinite(float(timestamp))
            or not float(timestamp).is_integer()
            or not isinstance(equity, (int, float))
            or isinstance(equity, bool)
            or not isfinite(float(equity))
            or float(equity) <= 0
        ):
            return {
                "status": "INVALID_EQUITY_SEQUENCE",
                "observation_count": 0,
                "fold_count": 0,
                "invalid_point_index": index,
                "interpretation": (
                    "Equity observations require an integer timestamp and finite "
                    "positive numeric equity; malformed points are not skipped."
                ),
            }
        timestamp = int(timestamp)
        equity = float(equity)
        if timestamp <= 0 or (points and timestamp <= points[-1][0]):
            return {
                "status": "INVALID_EQUITY_SEQUENCE",
                "observation_count": 0,
                "fold_count": 0,
                "invalid_point_index": index,
                "interpretation": "Portfolio equity timestamps must be strictly increasing.",
            }
        points.append((timestamp, equity))

    active_fold_count = 0
    for index, fold in enumerate(folds):
        if not isinstance(fold, dict):
            return {
                "status": "INVALID_FOLD_DATA",
                "observation_count": max(0, len(points) - 1),
                "fold_count": 0,
                "invalid_fold_index": index,
                "interpretation": "Every fold summary must be an object.",
            }
        trade_count = fold.get("trade_count")
        if (
            not isinstance(trade_count, int)
            or isinstance(trade_count, bool)
            or trade_count < 0
        ):
            return {
                "status": "INVALID_FOLD_DATA",
                "observation_count": max(0, len(points) - 1),
                "fold_count": 0,
                "invalid_fold_index": index,
                "interpretation": "Fold trade_count must be a non-negative integer.",
            }
        active_fold_count += trade_count > 0

    event_returns = [
        current[1] / previous[1] - 1.0
        for previous, current in zip(points, points[1:], strict=False)
    ]
    if any(not isfinite(value) or value <= -1.0 for value in event_returns):
        return {
            "status": "INVALID_EQUITY_RETURNS",
            "observation_count": len(event_returns),
            "fold_count": active_fold_count,
            "interpretation": "Equity-event returns must be finite and greater than -100%.",
        }

    observation_count = len(event_returns)
    if observation_count < 2:
        return {
            "status": "INSUFFICIENT_SAMPLE",
            "observation_count": observation_count,
            "fold_count": active_fold_count,
            "minimum_observations": minimum_observations,
            "minimum_folds": minimum_folds,
            "interpretation": "At least two valid portfolio exit-event returns are required.",
        }

    observed_return, observed_drawdown = _path_metrics(event_returns)
    block_length = min(observation_count, max(2, ceil(observation_count**0.5)))
    rng = random.Random(seed)
    boot_returns: list[float] = []
    boot_drawdowns: list[float] = []
    while len(boot_returns) < bootstrap_replicates:
        sample: list[float] = []
        while len(sample) < observation_count:
            start = rng.randrange(observation_count)
            for offset in range(block_length):
                sample.append(event_returns[(start + offset) % observation_count])
                if len(sample) == observation_count:
                    break
        total_return, maximum_drawdown = _path_metrics(sample)
        boot_returns.append(total_return)
        boot_drawdowns.append(maximum_drawdown)

    lower_return = _percentile(boot_returns, 0.025)
    upper_return = _percentile(boot_returns, 0.975)
    positive_probability = sum(value > 0 for value in boot_returns) / bootstrap_replicates
    drawdown_upper = _percentile(boot_drawdowns, 0.95)
    effective_sensitivity_replicates = (
        min(500, bootstrap_replicates)
        if sensitivity_replicates is None
        else sensitivity_replicates
    )
    sensitivity_lengths = sorted({
        max(2, block_length // 2),
        block_length,
        min(observation_count, block_length * 2),
    })
    block_length_sensitivity = [
        _bootstrap_sensitivity(
            event_returns,
            block_length=sensitivity_length,
            replicates=effective_sensitivity_replicates,
            seed=seed + 1009 * (index + 1),
        )
        for index, sensitivity_length in enumerate(sensitivity_lengths)
    ] if effective_sensitivity_replicates > 0 else []
    sensitivity_lower_bounds = [
        float(row["net_return_ci_95_lower"]) for row in block_length_sensitivity
    ]
    sensitivity_gate_stable = (
        all(value > 0 for value in sensitivity_lower_bounds)
        or all(value <= 0 for value in sensitivity_lower_bounds)
    ) if block_length_sensitivity else None
    reasons: list[str] = []
    if observation_count < minimum_observations:
        reasons.append("INSUFFICIENT_EXIT_EVENT_OBSERVATIONS")
    if active_fold_count < minimum_folds:
        reasons.append("INSUFFICIENT_QUALIFIED_FOLD_COUNT")
    if lower_return <= 0:
        reasons.append("95_PERCENT_RETURN_INTERVAL_INCLUDES_NON_POSITIVE_OUTCOMES")
    if positive_probability < 0.95:
        reasons.append("BOOTSTRAP_POSITIVE_RETURN_PROBABILITY_BELOW_95_PERCENT")

    qualified = not reasons
    return {
        "status": "QUALIFIED_FOR_FURTHER_DEMO_RESEARCH" if qualified else "NOT_QUALIFIED",
        "observation_count": observation_count,
        "fold_count": active_fold_count,
        "minimum_observations": minimum_observations,
        "minimum_folds": minimum_folds,
        "bootstrap_replicates": bootstrap_replicates,
        "block_length": block_length,
        "block_length_sensitivity": {
            "method": "HALF_BASE_DOUBLE_BASE_BLOCK_LENGTHS",
            "replicates_per_length": effective_sensitivity_replicates,
            "results": block_length_sensitivity,
            "lower_interval_sign_consistent": sensitivity_gate_stable,
            "interpretation": (
                "Descriptive sensitivity analysis only. It does not change the "
                "qualification gate, select a preferred block length, or correct "
                "for regime change and model-selection bias."
            ),
        },
        "seed": seed,
        "observed_net_return": observed_return,
        "observed_max_drawdown": observed_drawdown,
        "net_return_ci_95": {
            "lower": lower_return,
            "upper": upper_return,
        },
        "probability_positive_net_return": positive_probability,
        "bootstrap_max_drawdown_p95": drawdown_upper,
        "bootstrap_max_drawdown_median": _percentile(boot_drawdowns, 0.50),
        "qualification_reasons": reasons,
        "method": "CIRCULAR_MOVING_BLOCK_BOOTSTRAP_OF_CHRONOLOGICAL_PORTFOLIO_EXIT_EVENT_RETURNS",
        "interpretation": (
            "Percentile intervals are bootstrap uncertainty estimates over the "
            "observed held-out exit-event return sequence. Block resampling preserves "
            "local ordering within blocks but cannot eliminate regime change, "
            "multiple-testing, selection, or model misspecification. Qualification "
            "means only eligible for further DEMO research; it does not establish "
            "a durable edge or authorize live trading."
        ),
    }
