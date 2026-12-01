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
from kvr_rapid_fire.portfolio_confidence_dwb_candidate import (
    CANDIDATE_ALPHA,
    summarize_dependent_wild_log_return_gate,
)

DISTRIBUTIONS = ("GAUSSIAN", "STUDENT_T5")
PROCESSES = ("IID", "AR1", "GARCH11", "AR1_GARCH11")
SAMPLE_SIZES = (100, 250)
AUTOCORRELATION = 0.5
VOLATILITY = 0.005
BURN_IN = 500
MINIMUM_FOLDS = 5
FAMILY_ALPHA = 0.05
PROFILES = {
    "development": {
        "simulations": 400,
        "bootstrap_replicates": 399,
        "seed": 314159265,
    },
    "confirmation": {
        "simulations": 2000,
        "bootstrap_replicates": 999,
        "seed": 2718281828,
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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Predeclared dependent-wild-bootstrap null calibration for an "
            "isolated portfolio confidence-gate candidate."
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
        default=Path("artifacts/portfolio-gate-dwb-candidate"),
    )
    return parser.parse_args()


def _fold_summaries(sample_size: int) -> list[dict[str, int]]:
    base, remainder = divmod(sample_size, MINIMUM_FOLDS)
    return [
        {"trade_count": base + (index < remainder)}
        for index in range(MINIMUM_FOLDS)
    ]


def main() -> int:
    args = parse_args()
    profile = PROFILES[args.profile]
    simulations = int(profile["simulations"])
    bootstrap_replicates = int(profile["bootstrap_replicates"])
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
            report = summarize_dependent_wild_log_return_gate(
                simple_returns,
                folds,
                bootstrap_replicates=bootstrap_replicates,
                seed=seed + 104_729 * (scenario_index + 1) + simulation_index,
                minimum_observations=100,
                minimum_folds=MINIMUM_FOLDS,
            )
            status = str(report["status"])
            statuses[status] = statuses.get(status, 0) + 1
            qualified += status == "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"

        point_rate = qualified / simulations
        point_lower, point_upper = _wilson_interval(
            qualified, simulations, 1.959963984540054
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
            "bootstrap_replicates": bootstrap_replicates,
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
            "candidate_method": "DEPENDENT_WILD_BOOTSTRAP_HAC_T_ON_MEAN_LOG_RETURN",
            "null_hypothesis": "E[log(1 + simple_return)] <= 0",
            "one_sided_alpha": CANDIDATE_ALPHA,
            "simulations_per_scenario": simulations,
            "bootstrap_replicates_per_simulation": bootstrap_replicates,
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
            "burn_in": BURN_IN,
            "minimum_folds": MINIMUM_FOLDS,
            "seed": seed,
            "hac_bandwidth_rule": (
                "floor(4 * (n / 100)^(2/9)), bounded to [1, n-1]"
            ),
            "dependent_multiplier_kernel": (
                "Mammen moving-average multipliers with Bartlett covariance "
                "K(h) = 1 - |h| / (L + 1) for |h| <= L; L equals the HAC lag count"
            ),
            "test_statistic": (
                "Observed mean log return / observed Bartlett HAC standard error; "
                "bootstrap numerator is the centered return series multiplied by "
                "dependent Mammen multipliers and divided by the same observed HAC SE"
            ),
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
                "simultaneous_lower": row[
                    "bonferroni_simultaneous_wilson_ci_lower"
                ],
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
    (args.output / "portfolio_gate_dwb_candidate_calibration.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with (args.output / "portfolio_gate_dwb_candidate_calibration.csv").open(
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
        f"{args.output / 'portfolio_gate_dwb_candidate_calibration.json'}"
    )
    print("Production gate changed: NO")
    print("Execution authorized: NO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
