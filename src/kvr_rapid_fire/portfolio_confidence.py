from __future__ import annotations

import random
from math import ceil, isfinite
from typing import Any


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile requires at least one value")
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _path_metrics(returns: list[float]) -> tuple[float, float]:
    equity = 1.0
    peak = 1.0
    maximum_drawdown = 0.0
    for value in returns:
        equity *= 1.0 + value
        peak = max(peak, equity)
        if peak > 0:
            maximum_drawdown = max(maximum_drawdown, (peak - equity) / peak)
    return equity - 1.0, maximum_drawdown


def summarize_bootstrap_edge_confidence(
    equity_curve: list[dict[str, float | int]],
    folds: list[dict[str, Any]],
    *,
    bootstrap_replicates: int = 2000,
    seed: int = 1729,
    minimum_observations: int = 100,
    minimum_folds: int = 5,
) -> dict[str, Any]:
    """Estimate uncertainty in held-out portfolio returns with circular block bootstrap.

    The resampling unit is the chronological portfolio exit-event return, not an
    individual instrument trade. Circular contiguous blocks preserve some local
    serial dependence. Results are descriptive research evidence, not a p-value,
    proof of a tradable edge, or an execution authorization.
    """
    if bootstrap_replicates < 100:
        raise ValueError("bootstrap_replicates must be at least 100")
    if minimum_observations < 2 or minimum_folds < 1:
        raise ValueError("minimum evidence thresholds must be positive")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")

    points: list[tuple[int, float]] = []
    for point in equity_curve:
        try:
            timestamp = int(point["time"])
            equity = float(point["equity"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if timestamp <= 0 or not isfinite(equity) or equity <= 0:
            continue
        if points and timestamp <= points[-1][0]:
            return {
                "status": "INVALID_EQUITY_SEQUENCE",
                "observation_count": 0,
                "fold_count": len(folds),
                "interpretation": "Portfolio equity timestamps must be strictly increasing.",
            }
        points.append((timestamp, equity))

    event_returns = [
        current[1] / previous[1] - 1.0
        for previous, current in zip(points, points[1:], strict=False)
    ]
    if any(not isfinite(value) or value <= -1.0 for value in event_returns):
        return {
            "status": "INVALID_EQUITY_RETURNS",
            "observation_count": len(event_returns),
            "fold_count": len(folds),
            "interpretation": "Equity-event returns must be finite and greater than -100%.",
        }

    observation_count = len(event_returns)
    fold_count = sum(int(item.get("trade_count", 0)) > 0 for item in folds)
    if observation_count < 2:
        return {
            "status": "INSUFFICIENT_SAMPLE",
            "observation_count": observation_count,
            "fold_count": fold_count,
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
    reasons: list[str] = []
    if observation_count < minimum_observations:
        reasons.append("INSUFFICIENT_EXIT_EVENT_OBSERVATIONS")
    if fold_count < minimum_folds:
        reasons.append("INSUFFICIENT_QUALIFIED_FOLD_COUNT")
    if lower_return <= 0:
        reasons.append("95_PERCENT_RETURN_INTERVAL_INCLUDES_NON_POSITIVE_OUTCOMES")
    if positive_probability < 0.95:
        reasons.append("BOOTSTRAP_POSITIVE_RETURN_PROBABILITY_BELOW_95_PERCENT")

    qualified = not reasons
    return {
        "status": "QUALIFIED_FOR_FURTHER_DEMO_RESEARCH" if qualified else "NOT_QUALIFIED",
        "observation_count": observation_count,
        "fold_count": fold_count,
        "minimum_observations": minimum_observations,
        "minimum_folds": minimum_folds,
        "bootstrap_replicates": bootstrap_replicates,
        "block_length": block_length,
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
