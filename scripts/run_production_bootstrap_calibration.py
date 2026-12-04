from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
from datetime import UTC, datetime
from math import ceil, sqrt
from pathlib import Path
from typing import Any

from kvr_rapid_fire.portfolio_significance import calibrate_block_bootstrap_null


def _integers(value: str) -> tuple[int, ...]:
    try:
        result = tuple(int(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated integers") from exc
    if not result:
        raise argparse.ArgumentTypeError("at least one integer is required")
    return result


def _distributions(value: str) -> tuple[str, ...]:
    result = tuple(item.strip().upper() for item in value.split(",") if item.strip())
    if not result or any(item not in {"GAUSSIAN", "STUDENT_T5"} for item in result):
        raise argparse.ArgumentTypeError("distributions must be GAUSSIAN and/or STUDENT_T5")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Calibrate the exact production centered circular moving-block bootstrap "
            "p-value routine under synthetic zero-mean nulls."
        )
    )
    parser.add_argument("--simulations", type=int, default=1000)
    parser.add_argument("--bootstrap-replicates", type=int, default=999)
    parser.add_argument("--sample-sizes", type=_integers, default=(50, 100))
    parser.add_argument("--distributions", type=_distributions, default=("GAUSSIAN", "STUDENT_T5"))
    parser.add_argument("--autocorrelation", type=float, default=0.5)
    parser.add_argument("--seed", type=int, default=271828)
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/production-bootstrap-calibration"),
    )
    args = parser.parse_args()
    if args.simulations < 100:
        parser.error("--simulations must be at least 100")
    if args.bootstrap_replicates < 100:
        parser.error("--bootstrap-replicates must be at least 100")
    if any(size < 20 for size in args.sample_sizes):
        parser.error("every sample size must be at least 20")
    if not -0.95 <= args.autocorrelation <= 0.95:
        parser.error("autocorrelation must be between -0.95 and 0.95")
    if not 0 < args.alpha < 1:
        parser.error("alpha must be between zero and one")
    return args


def main() -> int:
    args = parse_args()
    scenarios: list[dict[str, Any]] = []
    configurations: list[dict[str, Any]] = []
    config_index = 0
    for distribution in args.distributions:
        for sample_size in args.sample_sizes:
            config_index += 1
            result = calibrate_block_bootstrap_null(
                simulation_replicates=args.simulations,
                bootstrap_replicates=args.bootstrap_replicates,
                sample_size=sample_size,
                seed=args.seed + 1009 * config_index,
                alpha=args.alpha,
                autocorrelation=args.autocorrelation,
                distribution=distribution,
            )
            configurations.append(result)
            for row in result["scenarios"]:
                scenarios.append({
                    "distribution": distribution,
                    "sample_size": sample_size,
                    "production_block_length": min(sample_size, max(2, ceil(sqrt(sample_size)))),
                    **row,
                })

    args.output.mkdir(parents=True, exist_ok=True)
    metadata = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "python_version": sys.version,
        "platform": platform.platform(),
        "design": {
            "simulations_per_scenario": args.simulations,
            "bootstrap_replicates_per_simulation": args.bootstrap_replicates,
            "sample_sizes": list(args.sample_sizes),
            "distributions": list(args.distributions),
            "ar1_autocorrelation": args.autocorrelation,
            "alpha": args.alpha,
            "base_seed": args.seed,
            "production_method": "CENTERED_CIRCULAR_MOVING_BLOCK_BOOTSTRAP",
            "block_length_rule": "ceil(sqrt(n))",
            "student_t5_ar1_burn_in_steps": 200,
        },
        "production_method_changed": False,
        "execution_authorized": False,
        "warning": (
            "Synthetic null calibration of the exact production p-value routine only. "
            "Not market evidence, not strategy validation, and does not alter production "
            "qualification or execution permissions."
        ),
        "configurations": configurations,
    }
    (args.output / "production_bootstrap_calibration.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (args.output / "production_bootstrap_calibration.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(scenarios[0]))
        writer.writeheader()
        writer.writerows(scenarios)
    print(f"Scenario rows: {len(scenarios)}")
    print(f"JSON report: {args.output / 'production_bootstrap_calibration.json'}")
    print(f"CSV report: {args.output / 'production_bootstrap_calibration.csv'}")
    print("Production method changed: NO")
    print("Execution authorized: NO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
