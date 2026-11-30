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

    The test family is the set of completed symbols with sufficient valid held-out
    trades and active folds. Malformed evidence is reported as invalid, never
    silently removed from the resampling population. Raw p-values use a centered
    circular moving-block bootstrap null. Holm correction controls family-wise
    error only when the individual p-values are valid.
    """
    if not isinstance(results, list):
        raise ValueError("results must be a list")
    if (
        not isinstance(bootstrap_replicates, int)
        or isinstance(bootstrap_replicates, bool)
        or bootstrap_replicates < 100
    ):
        raise ValueError("bootstrap_replicates must be an integer of at least 100")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    if (
        not isinstance(alpha, (int, float))
        or isinstance(alpha, bool)
        or not isfinite(float(alpha))
        or not 0 < float(alpha) < 1
    ):
        raise ValueError("alpha must be finite and between zero and one")
    if (
        not isinstance(minimum_observations, int)
        or isinstance(minimum_observations, bool)
        or minimum_observations < 2
        or not isinstance(minimum_folds, int)
        or isinstance(minimum_folds, bool)
        or minimum_folds < 1
    ):
        raise ValueError("minimum evidence thresholds must be positive integers")

    seen: set[str] = set()
    candidates: list[dict[str, Any]] = []
    unassessed: list[dict[str, str]] = []
    invalid: list[dict[str, Any]] = []

    for result_index, item in enumerate(results):
        if not isinstance(item, dict):
            invalid.append({
                "result_index": result_index,
                "status": "INVALID_RESULT_DATA",
                "reason": "RESULT_MUST_BE_AN_OBJECT",
            })
            continue
        status = item.get("status")
        if not isinstance(status, str):
            invalid.append({
                "result_index": result_index,
                "status": "INVALID_RESULT_DATA",
                "reason": "RESULT_STATUS_MUST_BE_A_STRING",
            })
            continue
        if status.upper() != "COMPLETED":
            continue

        symbol_value = item.get("symbol")
        symbol = symbol_value.strip() if isinstance(symbol_value, str) else ""
        if not symbol:
            invalid.append({
                "result_index": result_index,
                "status": "INVALID_RESULT_DATA",
                "reason": "COMPLETED_RESULT_REQUIRES_SYMBOL",
            })
            continue
        if symbol in seen:
            raise ValueError(f"duplicate multiple-testing symbol: {symbol}")
        seen.add(symbol)

        report = item.get("report")
        if not isinstance(report, dict) or not isinstance(report.get("folds"), list):
            invalid.append({
                "symbol": symbol,
                "status": "INVALID_EVIDENCE_DATA",
                "reason": "REPORT_FOLDS_MUST_BE_A_LIST",
            })
            continue

        returns: list[tuple[int, float]] = []
        active_folds = 0
        invalid_reason: str | None = None
        previous_timestamp = 0
        for fold_index, fold in enumerate(report["folds"]):
            if not isinstance(fold, dict):
                invalid_reason = f"FOLD_{fold_index}_MUST_BE_AN_OBJECT"
                break
            trades = fold.get("test_trades")
            if not isinstance(trades, list):
                invalid_reason = f"FOLD_{fold_index}_TEST_TRADES_MUST_BE_A_LIST"
                break

            valid_fold = 0
            for trade_index, trade in enumerate(trades):
                if not isinstance(trade, dict):
                    invalid_reason = (
                        f"FOLD_{fold_index}_TRADE_{trade_index}_MUST_BE_AN_OBJECT"
                    )
                    break
                timestamp = trade.get("time")
                value = trade.get("net_forward_return")
                if (
                    not isinstance(timestamp, (int, float))
                    or isinstance(timestamp, bool)
                    or not isfinite(float(timestamp))
                    or not float(timestamp).is_integer()
                    or int(timestamp) <= 0
                ):
                    invalid_reason = (
                        f"FOLD_{fold_index}_TRADE_{trade_index}_HAS_INVALID_TIMESTAMP"
                    )
                    break
                if (
                    not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or not isfinite(float(value))
                    or float(value) <= -1.0
                ):
                    invalid_reason = (
                        f"FOLD_{fold_index}_TRADE_{trade_index}_HAS_INVALID_RETURN"
                    )
                    break

                timestamp = int(timestamp)
                if timestamp < previous_timestamp:
                    invalid_reason = "HELD_OUT_TRADE_TIMESTAMPS_NOT_CHRONOLOGICAL"
                    break
                previous_timestamp = timestamp
                returns.append((timestamp, float(value)))
                valid_fold += 1
            if invalid_reason is not None:
                break
            if valid_fold:
                active_folds += 1

        if invalid_reason is not None:
            invalid.append({
                "symbol": symbol,
                "status": "INVALID_EVIDENCE_DATA",
                "reason": invalid_reason,
            })
            continue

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

        stable_seed = seed + sum(
            (index + 1) * ord(char) for index, char in enumerate(symbol)
        )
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

    family_size = len(candidates)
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

    minimum_raw_p_value = 1 / (bootstrap_replicates + 1)
    minimum_holm_p_value = (
        min(1.0, family_size * minimum_raw_p_value)
        if family_size
        else None
    )
    minimum_replicates_for_holm_alpha = (
        max(0, ceil(family_size / alpha) - 1)
        if family_size
        else 0
    )
    holm_resolution_limited = (
        family_size > 0
        and minimum_holm_p_value is not None
        and minimum_holm_p_value > alpha
    )

    return {
        "method": "CENTERED_CIRCULAR_MOVING_BLOCK_BOOTSTRAP_WITH_HOLM_FWER_CORRECTION",
        "family_size": family_size,
        "unassessed_count": len(unassessed),
        "invalid_count": len(invalid),
        "alpha": alpha,
        "bootstrap_replicates": bootstrap_replicates,
        "minimum_observations": minimum_observations,
        "minimum_folds": minimum_folds,
        "minimum_attainable_raw_p_value": minimum_raw_p_value,
        "minimum_attainable_holm_adjusted_p_value": minimum_holm_p_value,
        "minimum_bootstrap_replicates_for_holm_alpha": (
            minimum_replicates_for_holm_alpha
        ),
        "holm_resolution_limited": holm_resolution_limited,
        "results": candidates,
        "unassessed": unassessed,
        "invalid": invalid,
        "interpretation": (
            "Per-symbol one-sided tests compare the held-out mean net return with "
            "a zero-mean null using centered circular moving-block resampling. "
            "Malformed observations invalidate that symbol's evidence rather than "
            "being dropped. Holm adjustment controls family-wise error across the "
            "assessable symbol family if the individual p-values are valid. The "
            "plus-one bootstrap p-value has finite resolution; when the smallest "
            "attainable Holm-adjusted p-value exceeds alpha, significance cannot "
            "be reached at the current replicate count. Bootstrap p-values are "
            "approximate; this does not correct strategy-selection bias, regime "
            "changes, model misspecification, or repeated research cycles. "
            "Significance is not proof of a durable edge or authorization to trade."
        ),
    }
