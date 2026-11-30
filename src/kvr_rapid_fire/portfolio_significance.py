from __future__ import annotations

import random
from math import ceil, isfinite
from typing import Any


def _bootstrap_null_p_value(
    returns: list[float],
    *,
    replicates: int,
    seed: int,
) -> tuple[float, float, int]:
    observed_mean = sum(returns) / len(returns)
    centered = [value - observed_mean for value in returns]
    block_length = min(len(centered), max(2, ceil(len(centered) ** 0.5)))
    rng = random.Random(seed)
    exceedances = 0
    for _ in range(replicates):
        sample: list[float] = []
        while len(sample) < len(centered):
            start = rng.randrange(len(centered))
            for offset in range(block_length):
                sample.append(centered[(start + offset) % len(centered)])
                if len(sample) == len(centered):
                    break
        null_mean = sum(sample) / len(sample)
        if null_mean >= observed_mean:
            exceedances += 1
    p_value = (exceedances + 1) / (replicates + 1)
    return observed_mean, p_value, block_length


def _holm_adjust(p_values: dict[str, float]) -> dict[str, float]:
    ordered = sorted(p_values.items(), key=lambda item: (item[1], item[0]))
    family_size = len(ordered)
    adjusted: dict[str, float] = {}
    running_max = 0.0
    for index, (symbol, p_value) in enumerate(ordered):
        candidate = min(1.0, (family_size - index) * p_value)
        running_max = max(running_max, candidate)
        adjusted[symbol] = running_max
    return adjusted


def summarize_multiple_testing_edge_significance(
    results: list[dict[str, Any]],
    *,
    bootstrap_replicates: int = 2000,
    seed: int = 271828,
    alpha: float = 0.05,
    minimum_observations: int = 100,
    minimum_folds: int = 5,
) -> dict[str, Any]:
    """Apply per-symbol block-bootstrap mean tests and Holm family-wise correction.

    The test family is defined before inspecting returns as all completed symbols
    meeting the declared minimum held-out trade and fold counts. Raw p-values use
    a centered circular moving-block bootstrap null. Holm correction controls the
    family-wise error rate when individual p-values are valid; the bootstrap
    approximation and strategy-selection process remain important limitations.
    """
    if bootstrap_replicates < 100:
        raise ValueError("bootstrap_replicates must be at least 100")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between zero and one")
    if minimum_observations < 2 or minimum_folds < 1:
        raise ValueError("minimum evidence thresholds must be positive")

    seen: set[str] = set()
    candidates: list[dict[str, Any]] = []
    unassessed: list[dict[str, str]] = []
    for item in results:
        if str(item.get("status", "")).upper() != "COMPLETED":
            continue
        symbol = str(item.get("symbol", "")).strip()
        if not symbol:
            continue
        if symbol in seen:
            raise ValueError(f"duplicate multiple-testing symbol: {symbol}")
        seen.add(symbol)
        report = item.get("report")
        folds = report.get("folds", []) if isinstance(report, dict) else []
        if not isinstance(folds, list):
            folds = []
        returns: list[tuple[int, float]] = []
        active_folds = 0
        for fold in folds:
            if not isinstance(fold, dict):
                continue
            trades = fold.get("test_trades", [])
            if not isinstance(trades, list):
                continue
            valid_fold = 0
            for trade in trades:
                if not isinstance(trade, dict):
                    continue
                try:
                    timestamp = int(trade["time"])
                    value = float(trade["net_forward_return"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if timestamp <= 0 or not isfinite(value) or value <= -1.0:
                    continue
                returns.append((timestamp, value))
                valid_fold += 1
            if valid_fold:
                active_folds += 1
        returns.sort(key=lambda row: row[0])
        values = [value for _, value in returns]
        if len(values) < minimum_observations or active_folds < minimum_folds:
            reasons = []
            if len(values) < minimum_observations:
                reasons.append("INSUFFICIENT_HELD_OUT_TRADES")
            if active_folds < minimum_folds:
                reasons.append("INSUFFICIENT_ACTIVE_FOLDS")
            unassessed.append({
                "symbol": symbol,
                "status": "INSUFFICIENT_EVIDENCE",
                "reason": ";".join(reasons),
            })
            continue
        stable_seed = seed + sum((index + 1) * ord(char) for index, char in enumerate(symbol))
        observed_mean, p_value, block_length = _bootstrap_null_p_value(
            values,
            replicates=bootstrap_replicates,
            seed=stable_seed,
        )
        candidates.append({
            "symbol": symbol,
            "observation_count": len(values),
            "active_fold_count": active_folds,
            "mean_net_test_return": observed_mean,
            "raw_one_sided_p_value": p_value,
            "block_length": block_length,
        })

    raw_p_values = {
        row["symbol"]: float(row["raw_one_sided_p_value"])
        for row in candidates
    }
    adjusted = _holm_adjust(raw_p_values)
    for row in candidates:
        adjusted_p = adjusted[row["symbol"]]
        row["holm_adjusted_p_value"] = adjusted_p
        row["family_wise_significant"] = adjusted_p <= alpha
        row["status"] = (
            "FAMILY_WISE_SIGNIFICANT"
            if adjusted_p <= alpha
            else "NOT_SIGNIFICANT_AFTER_HOLM"
        )
    candidates.sort(
        key=lambda row: (
            bool(row["family_wise_significant"]),
            -float(row["holm_adjusted_p_value"]),
            str(row["symbol"]),
        ),
        reverse=True,
    )
    return {
        "method": "CENTERED_CIRCULAR_MOVING_BLOCK_BOOTSTRAP_WITH_HOLM_FWER_CORRECTION",
        "family_size": len(candidates),
        "unassessed_count": len(unassessed),
        "alpha": alpha,
        "bootstrap_replicates": bootstrap_replicates,
        "minimum_observations": minimum_observations,
        "minimum_folds": minimum_folds,
        "results": candidates,
        "unassessed": unassessed,
        "interpretation": (
            "Per-symbol one-sided tests compare the held-out mean net return with "
            "a zero-mean null using centered circular moving-block resampling. "
            "Holm adjustment controls family-wise error across the assessable "
            "symbol family if the individual p-values are valid. Bootstrap p-values "
            "are approximate; this does not correct strategy-selection bias, "
            "regime changes, model misspecification, or repeated research cycles. "
            "Significance is not proof of a durable edge or authorization to trade."
        ),
    }
