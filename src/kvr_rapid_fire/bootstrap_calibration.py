from __future__ import annotations

import random
from math import comb, floor, isfinite, sqrt
from typing import Any


def _hac_mean_standard_error(
    values: list[float], *, lag_count: int | None = None
) -> float:
    """Newey-West/Bartlett HAC standard error of the sample mean."""
    count = len(values)
    if count < 2:
        raise ValueError("at least two observations are required")
    mean = sum(values) / count
    centered = [value - mean for value in values]
    if lag_count is None:
        lag_count = min(count - 1, max(1, floor(4 * (count / 100) ** (2 / 9))))
    if not isinstance(lag_count, int) or isinstance(lag_count, bool):
        raise ValueError("lag_count must be an integer")
    if not 0 <= lag_count < count:
        raise ValueError("lag_count must be between zero and sample size minus one")
    long_run_variance = sum(value * value for value in centered) / count
    for lag in range(1, lag_count + 1):
        covariance = sum(
            centered[index] * centered[index - lag]
            for index in range(lag, count)
        ) / count
        weight = 1.0 - lag / (lag_count + 1)
        long_run_variance += 2.0 * weight * covariance
    return sqrt(max(long_run_variance, 0.0) / count)


def _hac_mean_standard_errors(
    values: list[float], *, lag_counts: tuple[int, ...]
) -> dict[int, float]:
    """Compute HAC standard errors for several bandwidths in one covariance pass."""
    count = len(values)
    if count < 2:
        raise ValueError("at least two observations are required")
    if not lag_counts:
        raise ValueError("lag_counts must not be empty")
    if any(
        not isinstance(lag, int)
        or isinstance(lag, bool)
        or not 0 <= lag < count
        for lag in lag_counts
    ):
        raise ValueError("lag_counts must be integers between zero and sample size minus one")
    mean = sum(values) / count
    centered = [value - mean for value in values]
    long_run_variance = sum(value * value for value in centered) / count
    maximum_lag = max(lag_counts)
    covariances = [0.0] * (maximum_lag + 1)
    for lag in range(1, maximum_lag + 1):
        covariances[lag] = sum(
            centered[index] * centered[index - lag]
            for index in range(lag, count)
        ) / count
    results: dict[int, float] = {}
    for lag_count in lag_counts:
        variance = long_run_variance
        for lag in range(1, lag_count + 1):
            weight = 1.0 - lag / (lag_count + 1)
            variance += 2.0 * weight * covariances[lag]
        results[lag_count] = sqrt(max(variance, 0.0) / count)
    return results


def _circular_block_sample(
    values: list[float], *, block_length: int, rng: random.Random
) -> list[float]:
    count = len(values)
    sample: list[float] = []
    while len(sample) < count:
        start = rng.randrange(count)
        for offset in range(block_length):
            sample.append(values[(start + offset) % count])
            if len(sample) == count:
                break
    return sample


def _studentized_block_bootstrap_p_value(
    returns: list[float],
    *,
    replicates: int,
    seed: int,
    block_length: int | None = None,
    hac_lag_count: int | None = None,
) -> tuple[float, float, int]:
    """One-sided, studentized circular moving-block bootstrap diagnostic."""
    if len(returns) < 20 or any(not isfinite(value) for value in returns):
        raise ValueError("returns must contain at least 20 finite observations")
    if replicates < 100:
        raise ValueError("replicates must be at least 100")
    count = len(returns)
    if block_length is None:
        block_length = min(count, max(2, round(count ** (1 / 3))))
    if not isinstance(block_length, int) or isinstance(block_length, bool):
        raise ValueError("block_length must be an integer")
    if not 1 <= block_length <= count:
        raise ValueError("block_length must be between one and sample size")

    observed_mean = sum(returns) / count
    observed_se = _hac_mean_standard_error(returns, lag_count=hac_lag_count)
    if observed_se <= 0:
        return observed_mean, 1.0, block_length
    observed_t = observed_mean / observed_se
    centered = [value - observed_mean for value in returns]
    rng = random.Random(seed)
    exceedances = 0
    for _ in range(replicates):
        sample = _circular_block_sample(
            centered, block_length=block_length, rng=rng
        )
        sample_se = _hac_mean_standard_error(sample, lag_count=hac_lag_count)
        if sample_se <= 0:
            bootstrap_t = 0.0
        else:
            bootstrap_t = (sum(sample) / count) / sample_se
        if bootstrap_t >= observed_t:
            exceedances += 1
    return observed_mean, (exceedances + 1) / (replicates + 1), block_length


def _wilson_interval(successes: int, trials: int) -> tuple[float, float]:
    z = 1.959963984540054
    proportion = successes / trials
    denominator = 1 + z * z / trials
    center = (proportion + z * z / (2 * trials)) / denominator
    margin = z * sqrt(
        proportion * (1 - proportion) / trials
        + z * z / (4 * trials * trials)
    ) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)




def _paired_rejection_difference_interval(
    raw_only: int, studentized_only: int, simulations: int
) -> tuple[float, float, float, float]:
    """Paired Monte Carlo difference and normal 95% interval.

    Each simulation contributes +1 (raw only), -1 (studentized only), or
    zero (concordant). The interval uses the sample variance of these paired
    per-simulation differences, preserving covariance between methods.
    """
    if (
        not isinstance(simulations, int)
        or isinstance(simulations, bool)
        or simulations < 2
    ):
        raise ValueError("simulations must be an integer of at least two")
    for value, name in ((raw_only, "raw_only"), (studentized_only, "studentized_only")):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if raw_only + studentized_only > simulations:
        raise ValueError("discordant pairs cannot exceed simulations")

    difference = (raw_only - studentized_only) / simulations
    sum_squared = raw_only + studentized_only
    sample_variance = max(
        0.0,
        (sum_squared - simulations * difference * difference) / (simulations - 1),
    )
    standard_error = sqrt(sample_variance / simulations)
    margin = 1.959963984540054 * standard_error
    return (
        difference,
        standard_error,
        max(-1.0, difference - margin),
        min(1.0, difference + margin),
    )

def _exact_mcnemar_p_value(raw_only: int, studentized_only: int) -> float:
    """Two-sided exact McNemar/binomial p-value for paired rejection flags."""
    discordant = raw_only + studentized_only
    if discordant == 0:
        return 1.0
    tail = min(raw_only, studentized_only)
    probability = sum(comb(discordant, index) for index in range(tail + 1)) / (2 ** discordant)
    return min(1.0, 2.0 * probability)


def _null_sample(
    rng: random.Random, *, sample_size: int, rho: float, distribution: str
) -> list[float]:
    def innovation() -> float:
        if distribution == "GAUSSIAN":
            return rng.gauss(0.0, 1.0)
        if distribution == "STUDENT_T5":
            numerator = rng.gauss(0.0, 1.0)
            chi_square = sum(rng.gauss(0.0, 1.0) ** 2 for _ in range(5))
            return numerator / sqrt(chi_square / 5) / sqrt(5 / 3)
        raise ValueError("unsupported null distribution")

    scale = sqrt(1.0 - rho * rho)
    previous = innovation()
    if distribution == "STUDENT_T5" and rho != 0.0:
        for _ in range(200):
            previous = rho * previous + scale * innovation()
    values = [previous]
    for _ in range(sample_size - 1):
        previous = rho * previous + scale * innovation()
        values.append(previous)
    return values


def calibrate_studentized_bootstrap_null(
    *,
    simulation_replicates: int = 100,
    bootstrap_replicates: int = 199,
    sample_sizes: tuple[int, ...] = (50, 100, 250),
    autocorrelations: tuple[float, ...] = (0.0, 0.3, 0.5, 0.7),
    distributions: tuple[str, ...] = ("GAUSSIAN", "STUDENT_T5"),
    seed: int = 161803,
    alpha: float = 0.05,
    block_lengths: tuple[int, ...] | None = None,
    hac_lag_counts: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Compare raw-mean and HAC-studentized block-bootstrap Type-I error.

    Optional block lengths and HAC bandwidths expose sensitivity to the two
    tuning choices. The function is synthetic diagnostics only and does not
    replace the production significance test or modify qualification.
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
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    if (
        not isinstance(alpha, (int, float))
        or isinstance(alpha, bool)
        or not isfinite(float(alpha))
        or not 0 < alpha < 1
    ):
        raise ValueError("alpha must be finite and between zero and one")
    if not sample_sizes or any(
        not isinstance(size, int) or isinstance(size, bool) or size < 20
        for size in sample_sizes
    ):
        raise ValueError("sample_sizes must contain integers of at least 20")
    if not autocorrelations or any(
        not isfinite(rho) or not -0.95 <= rho <= 0.95
        for rho in autocorrelations
    ):
        raise ValueError("autocorrelations must be finite and between -0.95 and 0.95")
    if not distributions or any(
        name not in {"GAUSSIAN", "STUDENT_T5"} for name in distributions
    ):
        raise ValueError("distributions must contain GAUSSIAN and/or STUDENT_T5")
    if block_lengths is not None and (
        not block_lengths
        or any(
            not isinstance(length, int)
            or isinstance(length, bool)
            or length < 1
            or length > min(sample_sizes)
            for length in block_lengths
        )
    ):
        raise ValueError("block_lengths must contain valid positive block lengths")
    if hac_lag_counts is not None and (
        not hac_lag_counts
        or any(
            not isinstance(lag, int)
            or isinstance(lag, bool)
            or lag < 0
            or lag >= min(sample_sizes)
            for lag in hac_lag_counts
        )
    ):
        raise ValueError("hac_lag_counts must contain valid non-negative bandwidths")

    rows: list[dict[str, Any]] = []
    paired_rows: list[dict[str, Any]] = []
    scenario_index = 0
    for distribution in distributions:
        for sample_size in sample_sizes:
            for rho in autocorrelations:
                scenario_index += 1
                data_rng = random.Random(seed + 7919 * scenario_index)
                null_samples = [
                    _null_sample(
                        data_rng,
                        sample_size=sample_size,
                        rho=float(rho),
                        distribution=distribution,
                    )
                    for _ in range(simulation_replicates)
                ]
                selected_blocks = block_lengths or (
                    min(sample_size, max(2, round(sample_size ** (1 / 3)))),
                )
                selected_lags: tuple[int, ...] = (
                    hac_lag_counts
                    if hac_lag_counts is not None
                    else (
                        min(
                            sample_size - 1,
                            max(1, floor(4 * (sample_size / 100) ** (2 / 9))),
                        ),
                    )
                )
                for block_index, block_length in enumerate(selected_blocks):
                    config_index = block_index
                    if block_length > sample_size:
                        raise ValueError("block_lengths cannot exceed any sample size")
                    raw_rejections_by_lag = {lag: 0 for lag in selected_lags}
                    studentized_rejections_by_lag = {lag: 0 for lag in selected_lags}
                    paired_counts_by_lag = {
                        lag: {
                            "both_reject": 0,
                            "raw_only": 0,
                            "studentized_only": 0,
                            "neither_reject": 0,
                        }
                        for lag in selected_lags
                    }
                    for simulation_index, values in enumerate(null_samples):
                        observed_mean = sum(values) / sample_size
                        centered = [value - observed_mean for value in values]
                        observed_ses = _hac_mean_standard_errors(
                            values, lag_counts=tuple(selected_lags)
                        )
                        observed_ts = {
                            lag: (observed_mean / observed_ses[lag]
                                  if observed_ses[lag] > 0 else 0.0)
                            for lag in selected_lags
                        }
                        bootstrap_rng = random.Random(
                            seed
                            + 104729 * scenario_index
                            + 1009 * config_index
                            + simulation_index
                        )
                        # The former implementation regenerated the same seeded
                        # bootstrap samples once per HAC bandwidth. Generate them
                        # once, preserving the exact draw sequence for every method.
                        raw_exceedances = 0
                        studentized_exceedances = {lag: 0 for lag in selected_lags}
                        for _ in range(bootstrap_replicates):
                            sample = _circular_block_sample(
                                centered, block_length=block_length, rng=bootstrap_rng
                            )
                            sample_mean = sum(sample) / sample_size
                            if sample_mean >= observed_mean:
                                raw_exceedances += 1
                            sample_ses = _hac_mean_standard_errors(
                                sample, lag_counts=tuple(selected_lags)
                            )
                            for lag in selected_lags:
                                sample_t = (
                                    sample_mean / sample_ses[lag]
                                    if sample_ses[lag] > 0 else 0.0
                                )
                                if sample_t >= observed_ts[lag]:
                                    studentized_exceedances[lag] += 1

                        raw_p = (raw_exceedances + 1) / (bootstrap_replicates + 1)
                        raw_reject = raw_p <= alpha
                        for lag in selected_lags:
                            studentized_p = (
                                studentized_exceedances[lag] + 1
                            ) / (bootstrap_replicates + 1)
                            studentized_reject = studentized_p <= alpha
                            raw_rejections_by_lag[lag] += raw_reject
                            studentized_rejections_by_lag[lag] += studentized_reject
                            counts = paired_counts_by_lag[lag]
                            if raw_reject and studentized_reject:
                                counts["both_reject"] += 1
                            elif raw_reject:
                                counts["raw_only"] += 1
                            elif studentized_reject:
                                counts["studentized_only"] += 1
                            else:
                                counts["neither_reject"] += 1

                    for hac_lag_count in selected_lags:
                        raw_rejections = raw_rejections_by_lag[hac_lag_count]
                        studentized_rejections = studentized_rejections_by_lag[hac_lag_count]
                        paired = paired_counts_by_lag[hac_lag_count]
                        raw_only = paired["raw_only"]
                        studentized_only = paired["studentized_only"]
                        (
                            paired_difference,
                            paired_difference_se,
                            paired_difference_ci_lower,
                            paired_difference_ci_upper,
                        ) = _paired_rejection_difference_interval(
                            raw_only, studentized_only, simulation_replicates
                        )
                        paired_rows.append({
                            "distribution": distribution,
                            "sample_size": sample_size,
                            "null_autocorrelation": float(rho),
                            "block_length": block_length,
                            "hac_lag_count": hac_lag_count,
                            "simulations": simulation_replicates,
                            "both_reject": paired["both_reject"],
                            "raw_only_reject": raw_only,
                            "studentized_only_reject": studentized_only,
                            "neither_reject": paired["neither_reject"],
                            "raw_minus_studentized_rejection_rate": (
                                raw_rejections - studentized_rejections
                            ) / simulation_replicates,
                            "paired_difference_mc_standard_error": paired_difference_se,
                            "paired_difference_mc_95_ci_lower": paired_difference_ci_lower,
                            "paired_difference_mc_95_ci_upper": paired_difference_ci_upper,
                            "exact_mcnemar_p_value": _exact_mcnemar_p_value(
                                raw_only, studentized_only
                            ),
                        })
                        for method, rejected in (
                            ("CENTERED_RAW_MEAN", raw_rejections),
                            ("HAC_STUDENTIZED", studentized_rejections),
                        ):
                            rate = rejected / simulation_replicates
                            lower, upper = _wilson_interval(
                                rejected, simulation_replicates
                            )
                            rows.append({
                                "distribution": distribution,
                                "sample_size": sample_size,
                                "null_autocorrelation": float(rho),
                                "method": method,
                                "block_length": block_length,
                                "hac_lag_count": hac_lag_count,
                                "rejections": rejected,
                                "simulations": simulation_replicates,
                                "empirical_type_i_error": rate,
                                "monte_carlo_95_ci_lower": lower,
                                "monte_carlo_95_ci_upper": upper,
                                "monte_carlo_standard_error": sqrt(
                                    rate * (1 - rate) / simulation_replicates
                                ),
                                "nominal_alpha_within_monte_carlo_interval": (
                                    lower <= alpha <= upper
                                ),
                            })

    return {
        "method": "STUDENTIZED_BOOTSTRAP_NULL_CALIBRATION_COMPARISON",
        "production_method_changed": False,
        "simulation_replicates_per_scenario": simulation_replicates,
        "bootstrap_replicates_per_simulation": bootstrap_replicates,
        "alpha": float(alpha),
        "seed": seed,
        "block_lengths": (
            list(block_lengths) if block_lengths is not None else "n^(1/3)"
        ),
        "hac_lag_counts": (
            list(hac_lag_counts) if hac_lag_counts is not None else "automatic"
        ),
        "student_t5_ar1_burn_in_steps": 200,
        "scenarios": rows,
        "paired_comparisons": paired_rows,
        "interpretation": (
            "Synthetic Type-I error comparison between the existing centered raw-mean "
            "block bootstrap and an exploratory HAC-studentized block bootstrap. "
            "Wilson intervals quantify Monte Carlo uncertainty only. Inclusion of "
            "nominal alpha is not proof of calibration; exclusion is a warning. "
            "Block-length and HAC-bandwidth settings are sensitivity dimensions, not "
            "a data-driven optimization rule. Gaussian and standardized Student-t(5) "
            "AR(1) processes are not a complete model of market returns. This "
            "diagnostic does not alter production p-values, qualification gates, or "
            "execution permissions."
        ),
    }
