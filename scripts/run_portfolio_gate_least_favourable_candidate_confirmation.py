from __future__ import annotations

import argparse
import csv
import hashlib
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
    CONFIRMATION_SEED,
    DISTRIBUTIONS,
    PROCESSES,
    SUPPORTED_SAMPLE_SIZES,
    generate_null_log_return_matrix,
    hac_t_statistics,
)

CONFIRMATION_FAMILY_ALPHA = 0.05
CONFIRMATION_SIMULATIONS = 5000
EXPECTED_CRITICAL_VALUES = {
    100: 3.7748544542915323,
    250: 3.372077837920979,
    500: 3.1692089484085564,
}
EXPECTED_DEVELOPMENT_JSON_SHA256 = (
    "23e51f33bfab4629bcb071129242cac522d8729be920e3c9edbdddda2e6f9ebf"
)
CONFIG_PATH = Path("config/portfolio_gate_least_favourable_candidate_v5_critical_values.json")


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


def _load_frozen_configuration() -> dict[str, Any]:
    raw = CONFIG_PATH.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    config = json.loads(raw)
    if digest == "":
        raise ValueError("configuration digest cannot be empty")
    if config.get("source_json_sha256") != EXPECTED_DEVELOPMENT_JSON_SHA256:
        raise ValueError("development artifact provenance does not match the frozen design")
    if config.get("confirmation_seed") != CONFIRMATION_SEED:
        raise ValueError("confirmation seed differs from the predeclared candidate design")
    if config.get("confirmation_simulations_per_scenario") != CONFIRMATION_SIMULATIONS:
        raise ValueError("confirmation simulation count differs from the predeclared design")
    if config.get("distributions") != list(DISTRIBUTIONS):
        raise ValueError("confirmation distributions differ from the frozen candidate grid")
    if config.get("processes") != list(PROCESSES):
        raise ValueError("confirmation processes differ from the frozen candidate grid")
    if config.get("sample_sizes") != list(SUPPORTED_SAMPLE_SIZES):
        raise ValueError("confirmation sample sizes differ from the frozen candidate grid")
    critical_values = {
        int(key): float(value) for key, value in config["critical_values"].items()
    }
    if critical_values != EXPECTED_CRITICAL_VALUES:
        raise ValueError("frozen critical values differ from the development artifact")
    return config


def run_confirmation(output: Path) -> dict[str, Any]:
    config = _load_frozen_configuration()
    scenarios = _scenario_list()
    pointwise_z = NormalDist().inv_cdf(0.975)
    simultaneous_z = NormalDist().inv_cdf(
        1.0 - CONFIRMATION_FAMILY_ALPHA / (2.0 * len(scenarios))
    )
    critical_values = {
        int(key): float(value) for key, value in config["critical_values"].items()
    }
    rows: list[dict[str, Any]] = []
    for scenario_index, (distribution, process, sample_size) in enumerate(scenarios):
        rng = np.random.default_rng(_rng_seed(CONFIRMATION_SEED, scenario_index))
        paths = generate_null_log_return_matrix(
            rng,
            simulations=CONFIRMATION_SIMULATIONS,
            sample_size=sample_size,
            distribution=distribution,
            process=process,
        )
        statistics = hac_t_statistics(paths)
        false_qualifications = int(
            np.count_nonzero(statistics > critical_values[sample_size])
        )
        rate = false_qualifications / CONFIRMATION_SIMULATIONS
        point_lower, point_upper = _wilson_interval(
            false_qualifications, CONFIRMATION_SIMULATIONS, pointwise_z
        )
        simultaneous_lower, simultaneous_upper = _wilson_interval(
            false_qualifications, CONFIRMATION_SIMULATIONS, simultaneous_z
        )
        rows.append({
            "distribution": distribution,
            "process": process,
            "sample_size": sample_size,
            "simulations": CONFIRMATION_SIMULATIONS,
            "false_qualification_count": false_qualifications,
            "false_qualification_rate": rate,
            "pointwise_wilson_95_ci_lower": point_lower,
            "pointwise_wilson_95_ci_upper": point_upper,
            "bonferroni_simultaneous_wilson_ci_lower": simultaneous_lower,
            "bonferroni_simultaneous_wilson_ci_upper": simultaneous_upper,
            "critical_value": critical_values[sample_size],
        })

    failures = [
        row for row in rows
        if (
            row["bonferroni_simultaneous_wilson_ci_lower"] > 0.025
            or row["false_qualification_rate"] > 0.05
        )
    ]
    status = "CONFIRMATION_FAIL" if failures else "NO_FAMILYWISE_EVIDENCE_OF_INFLATION"
    report = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "python_version": sys.version,
        "platform": platform.platform(),
        "confirmation_status": status,
        "design": {
            "candidate_method": config["candidate_method"],
            "source_development_commit": config["source_development_commit"],
            "source_development_run_id": config["source_development_run_id"],
            "source_artifact_id": config["source_artifact_id"],
            "source_json_sha256": config["source_json_sha256"],
            "calibration_seed": config["calibration_seed"],
            "calibration_simulations_per_scenario": (
                config["calibration_simulations_per_scenario"]
            ),
            "screen_seed": config["screen_seed"],
            "screen_simulations_per_scenario": config["screen_simulations_per_scenario"],
            "confirmation_seed": CONFIRMATION_SEED,
            "confirmation_simulations_per_scenario": CONFIRMATION_SIMULATIONS,
            "distributions": list(DISTRIBUTIONS),
            "processes": list(PROCESSES),
            "sample_sizes": list(SUPPORTED_SAMPLE_SIZES),
            "scenario_count": len(scenarios),
            "critical_values": critical_values,
            "one_sided_alpha": 0.025,
            "familywise_interval": (
                "Bonferroni-adjusted two-sided Wilson intervals across all 54 cells"
            ),
            "screen_rule": config["confirmation_screen"],
        },
        "anti_conservative_scenarios": [
            {
                "distribution": row["distribution"],
                "process": row["process"],
                "sample_size": row["sample_size"],
                "rate": row["false_qualification_rate"],
                "simultaneous_lower": row["bonferroni_simultaneous_wilson_ci_lower"],
            }
            for row in failures
        ],
        "production_gate_changed": False,
        "execution_authorized": False,
        "strategy_qualification_authorized": False,
        "warning": (
            "Independent synthetic null confirmation only. A non-failing screen is not "
            "proof of market validity, power, profitability, or permission to trade."
        ),
        "results": rows,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "portfolio_gate_least_favourable_candidate_confirmation.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with (output / "portfolio_gate_least_favourable_candidate_confirmation.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Scenario rows: {len(rows)}")
    print(f"Confirmation status: {status}")
    print(f"False qualifications: {sum(row['false_qualification_count'] for row in rows)}")
    print("Production gate changed: NO")
    print("Execution authorized: NO")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Independent confirmation of frozen least-favourable HAC candidate."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/portfolio-gate-least-favourable-candidate-confirmation"),
    )
    args = parser.parse_args()
    run_confirmation(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
