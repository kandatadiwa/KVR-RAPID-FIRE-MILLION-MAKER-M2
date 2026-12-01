from __future__ import annotations

import random
from math import ceil, isfinite, sqrt
from typing import Any


def _bootstrap_null_p_value(
    returns: list[float],
    *,
    replicates: int,
    seed: int,
    block_length: int | None = None,
) -> tuple[float, float, int]:
    observed_mean = sum(returns) / len(returns)
    centered = [value - observed_mean for value in returns]
    if block_length is None:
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
    """Compute exploratory per-symbol bootstrap p-values and Holm diagnostics.

    The production raw-mean bootstrap is currently uncalibrated under tested
    synthetic nulls. Holm-adjusted values are therefore diagnostic only and
    family-wise significance is deliberately withheld until an independently
    validated inferential method is available.

    The family includes every completed result with a unique symbol, including
    invalid and underpowered results. Those results receive a conservative p=1
    placeholder for Holm adjustment only. Malformed evidence is reported as
    invalid, never silently removed from the family.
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
    family_p_values: dict[str, float] = {}
    family_key_by_symbol: dict[str, str] = {}
    candidates: list[dict[str, Any]] = []
    unassessed: list[dict[str, Any]] = []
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
            family_key = f"invalid_completed_result:{result_index}"
            family_p_values[family_key] = 1.0
            invalid.append({
                "result_index": result_index,
                "status": "INVALID_RESULT_DATA",
                "reason": "COMPLETED_RESULT_REQUIRES_SYMBOL",
                "_holm_family_key": family_key,
            })
            continue
        if symbol in seen:
            raise ValueError(f"duplicate multiple-testing symbol: {symbol}")
        seen.add(symbol)
        family_key = f"symbol:{symbol}"
        family_key_by_symbol[symbol] = family_key
        # Keep every completed hypothesis in the family. Replace this conservative
        # placeholder only after valid evidence produces an actual bootstrap p-value.
        family_p_values[family_key] = 1.0

        report = item.get("report")
        if not isinstance(report, dict) or not isinstance(report.get("folds"), list):
            invalid.append({
                "symbol": symbol,
                "status": "INVALID_EVIDENCE_DATA",
                "reason": "REPORT_FOLDS_MUST_BE_A_LIST",
                "_holm_family_key": family_key,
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
                "_holm_family_key": family_key,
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
                "_holm_family_key": family_key,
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
        sensitivity_replicates = min(500, bootstrap_replicates)
        sensitivity_blocks = {
            "HALF_BASE": max(2, block_length // 2),
            "BASE": block_length,
            "DOUBLE_BASE": min(len(values), block_length * 2),
        }
        sensitivity_p_values = {
            scenario: _bootstrap_null_p_value(
                values,
                replicates=sensitivity_replicates,
                seed=stable_seed + 1009 * (index + 1),
                block_length=sensitivity_block,
            )[1]
            for index, (scenario, sensitivity_block) in enumerate(
                sensitivity_blocks.items()
            )
        }
        family_p_values[family_key] = p_value
        candidates.append({
            "symbol": symbol,
            "observation_count": len(values),
            "active_fold_count": active_folds,
            "mean_net_test_return": observed_mean,
            "raw_one_sided_p_value": p_value,
            "block_length": block_length,
            "_block_sensitivity": {
                scenario: {
                    "block_length": sensitivity_blocks[scenario],
                    "raw_one_sided_p_value": sensitivity_p_values[scenario],
                }
                for scenario in sensitivity_blocks
            },
        })

    family_size = len(family_p_values)
    assessable_count = len(candidates)
    adjusted = _holm_adjust(family_p_values)
    sensitivity_replicates = min(500, bootstrap_replicates)
    sensitivity_adjusted: dict[str, dict[str, float]] = {}
    for scenario in ("HALF_BASE", "BASE", "DOUBLE_BASE"):
        scenario_family = dict(family_p_values)
        for row in candidates:
            scenario_family[f"symbol:{row['symbol']}"] = float(
                row["_block_sensitivity"][scenario]["raw_one_sided_p_value"]
            )
        sensitivity_adjusted[scenario] = _holm_adjust(scenario_family)
    for row in candidates:
        adjusted_p = adjusted[family_key_by_symbol[row["symbol"]]]
        row["holm_adjusted_p_value"] = adjusted_p
        row["nominal_holm_threshold_crossed"] = adjusted_p <= alpha
        row["family_wise_significant"] = None
        row["block_length_sensitivity"] = [
            {
                "scenario": scenario,
                "block_length": row["_block_sensitivity"][scenario]["block_length"],
                "raw_one_sided_p_value": row["_block_sensitivity"][scenario][
                    "raw_one_sided_p_value"
                ],
                "holm_adjusted_p_value": sensitivity_adjusted[scenario][
                    family_key_by_symbol[row["symbol"]]
                ],
                "nominal_holm_threshold_crossed": (
                    sensitivity_adjusted[scenario][family_key_by_symbol[row["symbol"]]]
                    <= alpha
                ),
                "family_wise_significant": None,
            }
            for scenario in ("HALF_BASE", "BASE", "DOUBLE_BASE")
        ]
        row.pop("_block_sensitivity", None)
        row["status"] = "INFERENCE_UNCALIBRATED"
    for group in (unassessed, invalid):
        for row in group:
            family_key = row.pop("_holm_family_key", None)
            if family_key is not None:
                row["holm_adjusted_p_value"] = adjusted[family_key]
                row["holm_placeholder_p_value"] = 1.0
                row["holm_p_value_is_placeholder"] = True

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
        "assessable_count": assessable_count,
        "unassessed_count": len(unassessed),
        "invalid_count": len(invalid),
        "alpha": alpha,
        "inference_enabled": False,
        "inference_status": "UNCALIBRATED_FOR_TESTED_SYNTHETIC_NULLS",
        "holm_adjusted_p_values_are_diagnostic_only": True,
        "bootstrap_replicates": bootstrap_replicates,
        "block_length_sensitivity_replicates": sensitivity_replicates,
        "block_length_sensitivity_method": (
            "HALF_BASE_BASE_DOUBLE_BASE_WITH_HOLM_RECALCULATION"
        ),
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
            "Malformed and underpowered completed symbols remain in the predeclared "
            "family with a conservative p=1 placeholder for Holm adjustment only; "
            "they are not assigned a measured raw p-value. Holm adjustment controls "
            "family-wise error across all completed hypotheses if the assessable "
            "individual p-values are valid. The "
            "plus-one bootstrap p-value has finite resolution; when the smallest "
            "attainable Holm-adjusted p-value exceeds alpha, significance cannot "
            "be reached at the current replicate count. Bootstrap p-values are "
            "approximate; this does not correct strategy-selection bias, regime "
            "changes, model misspecification, or repeated research cycles. "
            "Significance is not proof of a durable edge or authorization to trade."
        ),
    }



def _wilson_interval(successes: int, trials: int) -> tuple[float, float]:
    """Return a two-sided 95% Wilson score interval for a binomial rate."""
    if trials <= 0:
        raise ValueError("trials must be positive")
    z = 1.959963984540054
    proportion = successes / trials
    denominator = 1 + z * z / trials
    center = (proportion + z * z / (2 * trials)) / denominator
    margin = (
        z
        * sqrt(
            proportion * (1 - proportion) / trials
            + z * z / (4 * trials * trials)
        )
        / denominator
    )
    return max(0.0, center - margin), min(1.0, center + margin)


def calibrate_block_bootstrap_null(
    *,
    simulation_replicates: int = 250,
    bootstrap_replicates: int = 500,
    sample_size: int = 100,
    seed: int = 314159,
    alpha: float = 0.05,
    autocorrelation: float = 0.5,
    distribution: str = "GAUSSIAN",
) -> dict[str, Any]:
    """Estimate empirical type-I error for the production test under iid and AR(1) nulls.

    This is an explicit research diagnostic, separate from strategy qualification.
    It reuses the production p-value routine and reports Monte Carlo uncertainty;
    it does not modify any strategy result or qualification threshold.
    """
    if (
        not isinstance(simulation_replicates, int)
        or isinstance(simulation_replicates, bool)
        or simulation_replicates < 100
    ):
        raise ValueError("simulation_replicates must be an integer of at least 100")
    if (
        not isinstance(bootstrap_replicates, int)
        or isinstance(bootstrap_replicates, bool)
        or bootstrap_replicates < 100
    ):
        raise ValueError("bootstrap_replicates must be an integer of at least 100")
    if (
        not isinstance(sample_size, int)
        or isinstance(sample_size, bool)
        or sample_size < 20
    ):
        raise ValueError("sample_size must be an integer of at least 20")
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
        not isinstance(autocorrelation, (int, float))
        or isinstance(autocorrelation, bool)
        or not isfinite(float(autocorrelation))
        or not -0.95 <= float(autocorrelation) <= 0.95
    ):
        raise ValueError("autocorrelation must be finite and between -0.95 and 0.95")

    if distribution not in {"GAUSSIAN", "STUDENT_T5"}:
        raise ValueError("distribution must be GAUSSIAN or STUDENT_T5")

    def draw_innovation(rng: random.Random) -> float:
        if distribution == "GAUSSIAN":
            return rng.gauss(0.0, 1.0)
        numerator = rng.gauss(0.0, 1.0)
        chi_square = sum(rng.gauss(0.0, 1.0) ** 2 for _ in range(5))
        return numerator / sqrt(chi_square / 5.0) / sqrt(5.0 / 3.0)

    scenarios = (
        ("IID_GAUSSIAN", 0.0),
        ("STATIONARY_AR1", float(autocorrelation)),
    ) if distribution == "GAUSSIAN" else (
        ("IID_STUDENT_T5", 0.0),
        ("STATIONARY_AR1_STUDENT_T5", float(autocorrelation)),
    )
    scenario_results: list[dict[str, Any]] = []
    for scenario_index, (scenario_name, rho) in enumerate(scenarios):
        data_rng = random.Random(seed + 7919 * (scenario_index + 1))
        rejected = 0
        for simulation_index in range(simulation_replicates):
            if rho == 0.0:
                values = [draw_innovation(data_rng) for _ in range(sample_size)]
            else:
                innovation_scale = sqrt(1.0 - rho * rho)
                previous = draw_innovation(data_rng)
                ar1_burn_in_steps = 200 if distribution == "STUDENT_T5" else 0
                for _ in range(ar1_burn_in_steps):
                    previous = (
                        rho * previous
                        + innovation_scale * draw_innovation(data_rng)
                    )
                values = [previous]
                for _ in range(sample_size - 1):
                    previous = rho * previous + innovation_scale * draw_innovation(data_rng)
                    values.append(previous)
            _, p_value, _ = _bootstrap_null_p_value(
                values,
                replicates=bootstrap_replicates,
                seed=seed + 104729 * (scenario_index + 1) + simulation_index,
            )
            if p_value <= alpha:
                rejected += 1

        lower, upper = _wilson_interval(rejected, simulation_replicates)
        rejection_rate = rejected / simulation_replicates
        scenario_results.append({
            "scenario": scenario_name,
            "null_autocorrelation": rho,
            "rejections": rejected,
            "simulations": simulation_replicates,
            "empirical_type_i_error": rejection_rate,
            "monte_carlo_95_ci_lower": lower,
            "monte_carlo_95_ci_upper": upper,
            "monte_carlo_standard_error": sqrt(
                rejection_rate * (1.0 - rejection_rate) / simulation_replicates
            ),
            "nominal_alpha_within_monte_carlo_interval": lower <= alpha <= upper,
        })

    return {
        "method": "MONTE_CARLO_TYPE_I_ERROR_CALIBRATION",
        "bootstrap_method": "CENTERED_CIRCULAR_MOVING_BLOCK_BOOTSTRAP",
        "simulation_replicates": simulation_replicates,
        "bootstrap_replicates_per_simulation": bootstrap_replicates,
        "sample_size": sample_size,
        "distribution": distribution,
        "ar1_burn_in_steps": 200 if distribution == "STUDENT_T5" else 0,
        "production_block_length_rule": "ceil(sqrt(sample_size))",
        "alpha": float(alpha),
        "seed": seed,
        "scenarios": scenario_results,
        "interpretation": (
            "Empirical null rejection rates with Wilson Monte Carlo intervals. "
            f"The iid and stationary AR(1) {distribution} scenarios are controlled "
            "synthetic nulls, not a complete model of market returns. An interval "
            "that excludes nominal alpha is a calibration warning; an interval "
            "that includes alpha is not proof of validity. This diagnostic does "
            "not change qualification gates, correct strategy-selection bias, "
            "or establish profitability."
        ),
    }
