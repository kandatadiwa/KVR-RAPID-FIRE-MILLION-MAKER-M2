from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
from datetime import UTC, datetime
from math import sqrt
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np

from kvr_rapid_fire.portfolio_confidence_least_favourable_candidate import (
    BURN_IN,
    CALIBRATION_FAMILY_ALPHA,
    CALIBRATION_SEED,
    CALIBRATION_SIMULATIONS,
    DISTRIBUTIONS,
    GARCH_PARAMETERS,
    PROCESSES,
    SCREEN_SEED,
    SCREEN_SIMULATIONS,
    SUPPORTED_SAMPLE_SIZES,
    VOLATILITY,
    generate_null_log_return_matrix,
    hac_t_statistics,
    upper_order_statistic_rank,
)

FAMILY_ALPHA = 0.05
SCENARIOS_PER_SAMPLE_SIZE = len(DISTRIBUTIONS) * len(PROCESSES)


def _wilson_interval(successes: int, trials: int, z: float) -> tuple[float, float]:
    proportion = successes / trials
    denominator = 1.0 + z * z / trials
    center = (proportion + z * z / (2.0 * trials)) / denominator
    margin = z * sqrt(
        proportion * (1.0 - proportion) / trials
        + z * z / (4.0 * trials * trials)
    ) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)


def _scenario_list() -> list[tuple[str, str, int]]:
    return [
        (distribution, process, sample_size)
        for distribution in DISTRIBUTIONS
        for process in PROCESSES
        for sample_size in SUPPORTED_SAMPLE_SIZES
    ]


def _rng_seed(base: int, scenario_index: int) -> int:
    return base + 1_000_003 * scenario_index


def run_development(output: Path) -> dict[str, Any]:
    scenarios = _scenario_list()
    calibration: dict[int, list[dict[str, Any]]] = {
        sample_size: [] for sample_size in SUPPORTED_SAMPLE_SIZES
    }
    calibration_ranks: dict[int, int] = {}
    for sample_size in SUPPORTED_SAMPLE_SIZES:
        calibration_ranks[sample_size] = upper_order_statistic_rank(
            CALIBRATION_SIMULATIONS,
            quantile=0.975,
            family_alpha=CALIBRATION_FAMILY_ALPHA,
            family_size=SCENARIOS_PER_SAMPLE_SIZE,
        )

    for scenario_index, (distribution, process, sample_size) in enumerate(scenarios):
        rng = np.random.default_rng(_rng_seed(CALIBRATION_SEED, scenario_index))
        paths = generate_null_log_return_matrix(
            rng,
            simulations=CALIBRATION_SIMULATIONS,
            sample_size=sample_size,
            distribution=distribution,
            process=process,
        )
        statistics = hac_t_statistics(paths)
        rank = calibration_ranks[sample_size]
        critical = float(np.partition(statistics, rank - 1)[rank - 1])
        calibration[sample_size].append({
            "distribution": distribution,
            "process": process,
            "sample_size": sample_size,
            "simulations": CALIBRATION_SIMULATIONS,
            "upper_order_rank": rank,
            "upper_order_probability": rank / CALIBRATION_SIMULATIONS,
            "critical_value_upper_bound": critical,
        })

    critical_values = {
        sample_size: max(row["critical_value_upper_bound"] for row in rows)
        for sample_size, rows in calibration.items()
    }
    scenario_family_size = len(scenarios)
    pointwise_z = NormalDist().inv_cdf(0.975)
    simultaneous_z = NormalDist().inv_cdf(
        1.0 - FAMILY_ALPHA / (2.0 * scenario_family_size)
    )
    screen_rows: list[dict[str, Any]] = []
    for scenario_index, (distribution, process, sample_size) in enumerate(scenarios):
        rng = np.random.default_rng(_rng_seed(SCREEN_SEED, scenario_index))
        paths = generate_null_log_return_matrix(
            rng,
            simulations=SCREEN_SIMULATIONS,
            sample_size=sample_size,
            distribution=distribution,
            process=process,
        )
        statistics = hac_t_statistics(paths)
        false_qualifications = int(
            np.count_nonzero(statistics > critical_values[sample_size])
        )
        rate = false_qualifications / SCREEN_SIMULATIONS
        point_lower, point_upper = _wilson_interval(
            false_qualifications, SCREEN_SIMULATIONS, pointwise_z
        )
        simultaneous_lower, simultaneous_upper = _wilson_interval(
            false_qualifications, SCREEN_SIMULATIONS, simultaneous_z
        )
        screen_rows.append({
            "distribution": distribution,
            "process": process,
            "sample_size": sample_size,
            "simulations": SCREEN_SIMULATIONS,
            "false_qualification_count": false_qualifications,
            "false_qualification_rate": rate,
            "pointwise_wilson_95_ci_lower": point_lower,
            "pointwise_wilson_95_ci_upper": point_upper,
            "bonferroni_simultaneous_wilson_ci_lower": simultaneous_lower,
            "bonferroni_simultaneous_wilson_ci_upper": simultaneous_upper,
            "critical_value": critical_values[sample_size],
        })

    anti_conservative = [
        row for row in screen_rows
        if (
            row["bonferroni_simultaneous_wilson_ci_lower"] > 0.025
            or row["false_qualification_rate"] > 0.05
        )
    ]
    screen_status = (
        "CALIBRATION_SCREEN_FAIL"
        if anti_conservative else "NO_FAMILYWISE_EVIDENCE_OF_INFLATION"
    )
    metadata = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "python_version": sys.version,
        "platform": platform.platform(),
        "profile": "development",
        "design": {
            "candidate_method": "LEAST_FAVOURABLE_FINITE_SAMPLE_HAC_T_ON_MEAN_LOG_RETURN",
            "null_hypothesis": "E[log(1 + simple_return)] <= 0",
            "one_sided_alpha": 0.025,
            "distributions": list(DISTRIBUTIONS),
            "processes": list(PROCESSES),
            "sample_sizes": list(SUPPORTED_SAMPLE_SIZES),
            "scenario_count": len(scenarios),
            "ar1_rho_values": [0.5, 0.75],
            "garch11_parameters": GARCH_PARAMETERS,
            "volatility_per_log_event": VOLATILITY,
            "burn_in": BURN_IN,
            "hac_bandwidth_rule": "floor(4 * (n / 100)^(2/9)), bounded to [1, n-1]",
            "critical_value_method": (
                "For each n, take the maximum across all 18 distribution/process cells "
                "of the upper order statistic bounding the 97.5th percentile with "
                "99% family-wise confidence using a conservative normal approximation."
            ),
            "calibration_simulations_per_scenario": CALIBRATION_SIMULATIONS,
            "calibration_seed": CALIBRATION_SEED,
            "calibration_order_ranks": calibration_ranks,
            "critical_values": critical_values,
            "screen_simulations_per_scenario": SCREEN_SIMULATIONS,
            "screen_seed": SCREEN_SEED,
            "familywise_interval": (
                "Bonferroni-adjusted two-sided Wilson intervals across all 54 cells"
            ),
            "predeclared_screen": (
                "Fail if any simultaneous Wilson lower bound exceeds 0.025 or any "
                "observed false-qualification rate exceeds 0.05. A non-failing screen "
                "is not proof of calibration or market edge."
            ),
            "confirmation_seed_reserved": 3030303,
            "confirmation_profile": (
                "Not launched by development workflow; requires a passing screen."
            ),
        },
        "calibration_results": [
            row for sample_size in SUPPORTED_SAMPLE_SIZES
            for row in calibration[sample_size]
        ],
        "screen_status": screen_status,
        "anti_conservative_scenarios": [
            {
                "distribution": row["distribution"],
                "process": row["process"],
                "sample_size": row["sample_size"],
                "rate": row["false_qualification_rate"],
                "simultaneous_lower": row["bonferroni_simultaneous_wilson_ci_lower"],
            }
            for row in anti_conservative
        ],
        "production_gate_changed": False,
        "execution_authorized": False,
        "strategy_qualification_authorized": False,
        "warning": (
            "Synthetic zero-mean log-return nulls only. This development screen does "
            "not establish power, market validity, profitability, or authorization to trade."
        ),
        "results": screen_rows,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "portfolio_gate_least_favourable_candidate_calibration.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with (output / "portfolio_gate_least_favourable_candidate_calibration.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(screen_rows[0]))
        writer.writeheader()
        writer.writerows(screen_rows)
    with (output / "portfolio_gate_least_favourable_candidate_critical_values.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        rows = metadata["calibration_results"]
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Scenario rows: {len(screen_rows)}")
    print(f"Screen status: {screen_status}")
    print(f"Critical values: {critical_values}")
    print("Production gate changed: NO")
    print("Execution authorized: NO")
    return metadata


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Predeclared least-favourable HAC candidate development screen."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/portfolio-gate-least-favourable-candidate"),
    )
    args = parser.parse_args()
    run_development(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
