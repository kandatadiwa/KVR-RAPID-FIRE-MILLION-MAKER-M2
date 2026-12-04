from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kvr_rapid_fire.bootstrap_calibration import calibrate_studentized_bootstrap_null


def _integers(value: str) -> tuple[int, ...]:
    try:
        result = tuple(int(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated integers") from exc
    if not result:
        raise argparse.ArgumentTypeError("at least one integer is required")
    return result


def _floats(value: str) -> tuple[float, ...]:
    try:
        result = tuple(float(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated numbers") from exc
    if not result:
        raise argparse.ArgumentTypeError("at least one number is required")
    return result


def _strings(value: str) -> tuple[str, ...]:
    result = tuple(item.strip().upper() for item in value.split(",") if item.strip())
    if not result:
        raise argparse.ArgumentTypeError("at least one value is required")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run reproducible synthetic Type-I error calibration for the raw-mean "
            "and HAC-studentized circular block bootstrap."
        )
    )
    parser.add_argument("--simulations", type=int, default=100)
    parser.add_argument("--bootstrap-replicates", type=int, default=199)
    parser.add_argument("--sample-sizes", type=_integers, default=(50, 100))
    parser.add_argument("--autocorrelations", type=_floats, default=(0.0, 0.5))
    parser.add_argument(
        "--distributions",
        type=_strings,
        default=("GAUSSIAN", "STUDENT_T5"),
    )
    parser.add_argument("--block-lengths", type=_integers, default=None)
    parser.add_argument("--hac-lags", type=_integers, default=None)
    parser.add_argument("--seed", type=int, default=161803)
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/bootstrap-calibration"),
        help="Output directory for JSON and CSV reports.",
    )
    args = parser.parse_args()
    if args.simulations < 100:
        parser.error("--simulations must be at least 100")
    if args.bootstrap_replicates < 100:
        parser.error("--bootstrap-replicates must be at least 100")
    if any(size < 20 for size in args.sample_sizes):
        parser.error("every --sample-sizes value must be at least 20")
    if args.block_lengths is not None and any(
        length < 1 or length > min(args.sample_sizes)
        for length in args.block_lengths
    ):
        parser.error("--block-lengths must fit every requested sample size")
    if args.hac_lags is not None and any(
        lag < 0 or lag >= min(args.sample_sizes) for lag in args.hac_lags
    ):
        parser.error("--hac-lags must fit every requested sample size")
    if not 0 < args.alpha < 1:
        parser.error("--alpha must be between zero and one")
    return args


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise ValueError("calibration returned no scenario rows")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _write_paired_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise ValueError("calibration returned no paired comparison rows")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    result = calibrate_studentized_bootstrap_null(
        simulation_replicates=args.simulations,
        bootstrap_replicates=args.bootstrap_replicates,
        sample_sizes=args.sample_sizes,
        autocorrelations=args.autocorrelations,
        distributions=args.distributions,
        seed=args.seed,
        alpha=args.alpha,
        block_lengths=args.block_lengths,
        hac_lag_counts=args.hac_lags,
    )
    args.output.mkdir(parents=True, exist_ok=True)
    metadata = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "python_version": sys.version,
        "platform": platform.platform(),
        "command_parameters": {
            "simulations": args.simulations,
            "bootstrap_replicates": args.bootstrap_replicates,
            "sample_sizes": list(args.sample_sizes),
            "autocorrelations": list(args.autocorrelations),
            "distributions": list(args.distributions),
            "block_lengths": (
                list(args.block_lengths) if args.block_lengths is not None else None
            ),
            "hac_lags": list(args.hac_lags) if args.hac_lags is not None else None,
            "seed": args.seed,
            "alpha": args.alpha,
        },
        "production_method_changed": False,
        "warning": (
            "Synthetic null calibration only. Results are not market evidence, "
            "do not select parameters, and do not change production qualification."
        ),
        "results": result,
    }
    json_path = args.output / "bootstrap_calibration.json"
    csv_path = args.output / "bootstrap_calibration.csv"
    paired_csv_path = args.output / "bootstrap_calibration_paired.csv"
    json_path.write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _write_csv(csv_path, result["scenarios"])
    _write_paired_csv(paired_csv_path, result["paired_comparisons"])
    print(f"JSON report: {json_path}")
    print(f"CSV report:  {csv_path}")
    print(f"Paired CSV:  {paired_csv_path}")
    print(f"Scenario rows: {len(result['scenarios'])}")
    print(f"Paired comparison rows: {len(result['paired_comparisons'])}")
    print(f"Seed: {args.seed}")
    print("Production significance method changed: NO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
