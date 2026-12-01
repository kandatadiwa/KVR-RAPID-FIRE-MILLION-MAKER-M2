from __future__ import annotations

import argparse
import csv
import json
import platform
import random
import sys
from datetime import UTC, datetime
from math import expm1, sqrt
from pathlib import Path
from statistics import NormalDist
from typing import Any

from kvr_rapid_fire.portfolio_confidence_candidate import generate_null_log_returns
from kvr_rapid_fire.portfolio_confidence_self_normalized_candidate import (
    CANDIDATE_ALPHA,
    SELF_NORMALIZED_CRITICAL,
    summarize_self_normalized_log_return_gate,
)

DISTRIBUTIONS = ("GAUSSIAN", "STUDENT_T5")
PROCESSES = ("IID", "AR1", "GARCH11", "AR1_GARCH11")
SAMPLE_SIZES = (100, 250)
AUTOCORRELATION = 0.5
VOLATILITY = 0.005
MINIMUM_FOLDS = 5
FAMILY_ALPHA = 0.05
PROFILES = {
    "development": {
        "simulations": 400,
        "seed": 2236067977,
    },
    "confirmation": {
        "simulations": 2000,
        "seed": 3141592653,
    },
}


def _wilson_interval(
    successes: int, trials: int, z: float
) -> tuple[float, float]:
    proportion = successes / trials
    denominator = 1.0 + z * z / trials
    center = (proportion + z * z / (2.0 * trials)) / denominator
    margin = z * sqrt(
        proportion * (1.0 - proportion) / trials
        + z * z / (4.0 * trials * trials)
    ) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)


def _fold_summaries(sample_size: int) -> list[dict[str, int]]:
    base, remainder = divmod(sample_size, MINIMUM_FOLDS)
    return [
        {"trade_count": base + (index < remainder)}
        for index in range(MINIMUM_FOLDS)
    ]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Predeclared null calibration for the isolated self-normalized "
            "mean-log-return portfolio gate candidate."
        )
    )
    parser.add_argument(
        "--profile",
        choices=tuple(PROFILES),
        required=True,
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/portfolio-gate-self-normalized-candidate"),
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    profile = PROFILES[args.profile]
    simulations = int(profile["simulations"])
    seed = int(profile["seed"])
    scenarios = [
        (distribution, process, sample_size)
        for distribution in DISTRIBUTIONS
        for process in PROCESSES
        for sample_size in SAMPLE_SIZES
    ]
    family_critical_z = NormalDist().inv_cdf(
        1.0 - FAMILY_ALPHA / (2.0 * len(scenarios))
    )
    pointwise_z = NormalDist().inv_cdf(0.975)
    rows: list[dict[str, Any]] = []

    for scenario_index, (distribution, process, sample_size) in enumerate(scenarios):
        qualified = 0
        statuses: dict[str, int] = {}
        folds = _fold_summaries(sample_size)
        for simulation_index in range(simulations):
            data_rng = random.Random(
                seed + 1_000_003 * scenario_index + simulation_index
            )
            log_returns = generate_null_log_returns(
                data_rng,
                sample_size=sample_size,
                distribution=distribution,
                process=process,
                autocorrelation=AUTOCORRELATION,
                volatility=VOLATILITY,
            )
            simple_returns = [expm1(value) for value in log_returns]
            report = summarize_self_normalized_log_return_gate(
                simple_returns,
                folds,
                minimum_observations=100,
                minimum_folds=MINIMUM_FOLDS,
            )
            status = str(report["status"])
            statuses[status] = statuses.get(status, 0) + 1
            qualified += status == "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"

        point_rate = qualified / simulations
        point_lower, point_upper = _wilson_interval(
            qualified, simulations, pointwise_z
        )
        simultaneous_lower, simultaneous_upper = _wilson_interval(
            qualified, simulations, family_critical_z
        )
        rows.append({
            "distribution": distribution,
            "process": process,
            "autocorrelation": (
                AUTOCORRELATION
                if process in {"AR1", "AR1_GARCH11"}
                else 0.0
            ),
            "sample_size": sample_size,
            "volatility_per_log_event": VOLATILITY,
            "simulations": simulations,
            "candidate_false_qualification_count": qualified,
            "candidate_false_qualification_rate": point_rate,
            "pointwise_wilson_95_ci_lower": point_lower,
            "pointwise_wilson_95_ci_upper": point_upper,
            "bonferroni_simultaneous_wilson_ci_lower": simultaneous_lower,
            "bonferroni_simultaneous_wilson_ci_upper": simultaneous_upper,
            "status_counts": statuses,
        })

    anti_conservative = [
        row
        for row in rows
        if (
            row["bonferroni_simultaneous_wilson_ci_lower"] > CANDIDATE_ALPHA
            or row["candidate_false_qualification_rate"] > 0.05
        )
    ]
    screen_status = (
        "CALIBRATION_SCREEN_FAIL"
        if anti_conservative
        else "NO_FAMILYWISE_EVIDENCE_OF_INFLATION"
    )
    args.output.mkdir(parents=True, exist_ok=True)
    metadata = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "python_version": sys.version,
        "platform": platform.platform(),
        "profile": args.profile,
        "design": {
            "candidate_method": (
                "SELF_NORMALIZED_PARTIAL_SUM_BRIDGE_ON_MEAN_LOG_RETURN"
            ),
            "null_hypothesis": "E[log(1 + simple_return)] <= 0",
            "one_sided_alpha": CANDIDATE_ALPHA,
            "self_normalized_critical_value": SELF_NORMALIZED_CRITICAL,
            "simulations_per_scenario": simulations,
            "sample_sizes": list(SAMPLE_SIZES),
            "distributions": list(DISTRIBUTIONS),
            "processes": list(PROCESSES),
            "ar1_autocorrelation": AUTOCORRELATION,
            "garch11_parameters": {
                "omega": 0.04,
                "alpha": 0.08,
                "beta": 0.88,
                "unconditional_variance": 1.0,
            },
            "volatility_per_log_event": VOLATILITY,
            "burn_in": 500,
            "minimum_folds": MINIMUM_FOLDS,
            "seed": seed,
            "reference_distribution": "GAUSSIAN_RANDOM_WALK_SELF_NORMALIZED",
            "reference_simulation": {
                "paths_per_sample_size": 500_000,
                "seed_n100": 8_675_409,
                "seed_n250": 8_675_559,
                "upper_order_statistic_index": 487_756,
                "pointwise_97_5_percentile": {
                    "100": 6.7612656682,
                    "250": 6.7352973404,
                },
                "99_percent_upper_quantile_bound": {
                    "100": 6.8051273189,
                    "250": 6.7804728218,
                },
                "chosen_critical_value": 6.82,
            },
            "familywise_interval": (
                "Bonferroni-adjusted two-sided Wilson intervals with family alpha 0.05"
            ),
            "predeclared_screen": (
                "Fail if any simultaneous Wilson lower bound exceeds 0.025 or any "
                "observed false-qualification rate exceeds 0.05. A non-failing screen "
                "is not proof of calibration or market edge."
            ),
        },
        "scenario_count": len(scenarios),
        "screen_status": screen_status,
        "anti_conservative_scenarios": [
            {
                "distribution": row["distribution"],
                "process": row["process"],
                "sample_size": row["sample_size"],
                "rate": row["candidate_false_qualification_rate"],
                "simultaneous_lower": (
                    row["bonferroni_simultaneous_wilson_ci_lower"]
                ),
            }
            for row in anti_conservative
        ],
        "candidate_method_production_replacement": False,
        "production_gate_changed": False,
        "execution_authorized": False,
        "strategy_qualification_authorized": False,
        "warning": (
            "Synthetic zero-mean log-return nulls only. This candidate screen "
            "does not establish power, market validity, profitability, or "
            "authorization to trade."
        ),
        "results": rows,
    }
    (args.output / "portfolio_gate_self_normalized_candidate_calibration.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with (args.output / "portfolio_gate_self_normalized_candidate_calibration.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Profile: {args.profile}")
    print(f"Scenario rows: {len(rows)}")
    print(f"Screen status: {screen_status}")
    print(
        "JSON report: "
        f"{args.output / 'portfolio_gate_self_normalized_candidate_calibration.json'}"
    )
    print("Production gate changed: NO")
    print("Execution authorized: NO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
