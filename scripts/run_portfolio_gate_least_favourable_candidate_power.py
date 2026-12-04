from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
from collections import defaultdict
from datetime import UTC, datetime
from math import sqrt
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np

from kvr_rapid_fire.portfolio_confidence_least_favourable_candidate import (
    DISTRIBUTIONS,
    PROCESSES,
    SUPPORTED_SAMPLE_SIZES,
    generate_null_log_return_matrix,
    hac_t_statistics,
)

POWER_EFFECTS = (0.00025, 0.0005, 0.001, 0.002)
POWER_SIMULATIONS = 2000
POWER_SEED = 4040404
CONFIG_PATH = Path("config/portfolio_gate_least_favourable_candidate_v5_critical_values.json")
EXPECTED_SOURCE_SHA256 = (
    "23e51f33bfab4629bcb071129242cac522d8729be920e3c9edbdddda2e6f9ebf"
)
EXPECTED_CRITICAL_VALUES = {
    100: 3.7748544542915323,
    250: 3.372077837920979,
    500: 3.1692089484085564,
}


def _wilson_interval(successes: int, trials: int) -> tuple[float, float]:
    z = NormalDist().inv_cdf(0.975)
    proportion = successes / trials
    denominator = 1.0 + z * z / trials
    center = (proportion + z * z / (2.0 * trials)) / denominator
    margin = z * sqrt(
        proportion * (1.0 - proportion) / trials
        + z * z / (4.0 * trials * trials)
    ) / denominator
    lower = max(0.0, min(proportion, center - margin))
    upper = min(1.0, max(proportion, center + margin))
    return lower, upper


def _load_frozen_critical_values() -> dict[int, float]:
    config: dict[str, Any] = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if config.get("source_json_sha256") != EXPECTED_SOURCE_SHA256:
        raise ValueError("power study configuration provenance does not match v5 confirmation")
    values = {int(key): float(value) for key, value in config["critical_values"].items()}
    if values != EXPECTED_CRITICAL_VALUES:
        raise ValueError("power study must use the frozen v5 critical values")
    return values


def _scenario_list() -> list[tuple[str, str, int, float]]:
    return [
        (distribution, process, sample_size, effect)
        for distribution in DISTRIBUTIONS
        for process in PROCESSES
        for sample_size in SUPPORTED_SAMPLE_SIZES
        for effect in POWER_EFFECTS
    ]


def _rng_seed(index: int) -> int:
    return POWER_SEED + 1_000_003 * index


def run_power_study(output: Path) -> dict[str, Any]:
    critical_values = _load_frozen_critical_values()
    scenarios = _scenario_list()
    rows: list[dict[str, Any]] = []
    for scenario_index, (distribution, process, sample_size, effect) in enumerate(scenarios):
        rng = np.random.default_rng(_rng_seed(scenario_index))
        paths = generate_null_log_return_matrix(
            rng,
            simulations=POWER_SIMULATIONS,
            sample_size=sample_size,
            distribution=distribution,
            process=process,
        )
        paths += effect
        statistics = hac_t_statistics(paths)
        detections = int(np.count_nonzero(statistics > critical_values[sample_size]))
        rate = detections / POWER_SIMULATIONS
        lower, upper = _wilson_interval(detections, POWER_SIMULATIONS)
        rows.append({
            "distribution": distribution,
            "process": process,
            "sample_size": sample_size,
            "mean_log_return_drift_per_observation": effect,
            "simulations": POWER_SIMULATIONS,
            "detections": detections,
            "estimated_power": rate,
            "pointwise_wilson_95_ci_lower": lower,
            "pointwise_wilson_95_ci_upper": upper,
            "critical_value": critical_values[sample_size],
        })

    grouped: dict[tuple[int, float], list[float]] = defaultdict(list)
    for row in rows:
        grouped[
            (row["sample_size"], row["mean_log_return_drift_per_observation"])
        ].append(row["estimated_power"])
    summary = [
        {
            "sample_size": sample_size,
            "mean_log_return_drift_per_observation": effect,
            "process_distribution_cells": len(values),
            "mean_estimated_power": sum(values) / len(values),
            "minimum_cell_power": min(values),
            "maximum_cell_power": max(values),
        }
        for (sample_size, effect), values in sorted(grouped.items())
    ]
    report = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "python_version": sys.version,
        "platform": platform.platform(),
        "status": "DESCRIPTIVE_SYNTHETIC_POWER_STUDY",
        "design": {
            "candidate_method": "LEAST_FAVOURABLE_FINITE_SAMPLE_HAC_T_ON_MEAN_LOG_RETURN",
            "source_confirmation_run_id": 46738504887,
            "source_confirmation_artifact_id": 15535284262,
            "source_development_json_sha256": EXPECTED_SOURCE_SHA256,
            "critical_values": critical_values,
            "distributions": list(DISTRIBUTIONS),
            "processes": list(PROCESSES),
            "sample_sizes": list(SUPPORTED_SAMPLE_SIZES),
            "positive_mean_log_return_drifts_per_observation": list(POWER_EFFECTS),
            "scenario_count": len(scenarios),
            "simulations_per_scenario": POWER_SIMULATIONS,
            "seed": POWER_SEED,
            "intervals": "Pointwise 95% Wilson intervals; descriptive, no selection rule.",
            "interpretation": (
                "Power is estimated under synthetic positive-drift alternatives with "
                "the same volatility/dependence generators. Drift values are hypothetical "
                "per-observation effects, not observed strategy returns or a profitability claim."
            ),
        },
        "production_gate_changed": False,
        "execution_authorized": False,
        "strategy_qualification_authorized": False,
        "summary_by_sample_size_and_effect": summary,
        "results": rows,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "portfolio_gate_least_favourable_candidate_power.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with (output / "portfolio_gate_least_favourable_candidate_power.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with (output / "portfolio_gate_least_favourable_candidate_power_summary.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    print(f"Scenario rows: {len(rows)}")
    print("Production gate changed: NO")
    print("Execution authorized: NO")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Predeclared descriptive power study for the frozen v5 HAC candidate."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/portfolio-gate-least-favourable-candidate-power"),
    )
    args = parser.parse_args()
    run_power_study(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
