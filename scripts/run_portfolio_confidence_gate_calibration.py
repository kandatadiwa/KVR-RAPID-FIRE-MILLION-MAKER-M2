from __future__ import annotations

import argparse
import csv
import json
import platform
import random
import sys
from datetime import UTC, datetime
from math import isfinite, sqrt
from pathlib import Path
from typing import Any

from kvr_rapid_fire.portfolio_confidence import summarize_bootstrap_edge_confidence


def _innovation(rng: random.Random, distribution: str) -> float:
    if distribution == "GAUSSIAN":
        return rng.gauss(0.0, 1.0)
    numerator = rng.gauss(0.0, 1.0)
    chi_square = sum(rng.gauss(0.0, 1.0) ** 2 for _ in range(5))
    return numerator / sqrt(chi_square / 5.0) / sqrt(5.0 / 3.0)


def _null_returns(
    rng: random.Random,
    *,
    sample_size: int,
    distribution: str,
    autocorrelation: float,
    volatility: float,
) -> list[float]:
    if autocorrelation == 0:
        values = [
            _innovation(rng, distribution) for _ in range(sample_size)
        ]
    else:
        innovation_scale = sqrt(1.0 - autocorrelation * autocorrelation)
        previous = _innovation(rng, distribution)
        # Burn in non-Gaussian AR(1) innovations so the starting state is not
        # incorrectly assumed to have the same marginal law as the innovation.
        for _ in range(200):
            previous = (
                autocorrelation * previous
                + innovation_scale * _innovation(rng, distribution)
            )
        values = []
        for _ in range(sample_size):
            previous = (
                autocorrelation * previous
                + innovation_scale * _innovation(rng, distribution)
            )
            values.append(previous)
    returns = [value * volatility for value in values]
    if any(not isfinite(value) or value <= -1.0 for value in returns):
        raise ValueError("null return generator produced a return at or below -100%")
    return returns


def _wilson_interval(successes: int, trials: int) -> tuple[float, float]:
    z = 1.959963984540054
    proportion = successes / trials
    denominator = 1.0 + z * z / trials
    center = (proportion + z * z / (2.0 * trials)) / denominator
    margin = z * sqrt(
        proportion * (1.0 - proportion) / trials
        + z * z / (4.0 * trials * trials)
    ) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)






def _integers(value: str) -> tuple[int, ...]:
    try:
        result = tuple(int(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated sample sizes") from exc
    if not result or any(size < 100 for size in result):
        raise argparse.ArgumentTypeError("every sample size must be at least 100")
    return result


def _distributions(value: str) -> tuple[str, ...]:
    result = tuple(item.strip().upper() for item in value.split(",") if item.strip())
    if not result or any(item not in {"GAUSSIAN", "STUDENT_T5"} for item in result):
        raise argparse.ArgumentTypeError("distributions must be GAUSSIAN and/or STUDENT_T5")
    return result


def _autocorrelations(value: str) -> tuple[float, ...]:
    try:
        result = tuple(float(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated autocorrelations") from exc
    if not result or any(not isfinite(rho) or not -0.95 <= rho <= 0.95 for rho in result):
        raise argparse.ArgumentTypeError(
            "autocorrelations must be finite values between -0.95 and 0.95"
        )
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Estimate false qualification frequency for the exact portfolio "
            "bootstrap confidence gate under zero-mean synthetic nulls."
        )
    )
    parser.add_argument("--simulations", type=int, default=500)
    parser.add_argument("--bootstrap-replicates", type=int, default=999)
    parser.add_argument("--sample-size", type=int, default=None)
    parser.add_argument("--sample-sizes", type=_integers, default=None)
    parser.add_argument("--volatility", type=float, default=0.005)
    parser.add_argument(
        "--distributions", type=_distributions, default=("GAUSSIAN", "STUDENT_T5")
    )
    parser.add_argument(
        "--autocorrelations", type=_autocorrelations, default=(0.0, 0.5)
    )
    parser.add_argument("--seed", type=int, default=314159)
    parser.add_argument("--output", type=Path, default=Path("artifacts/portfolio-gate-calibration"))
    args = parser.parse_args()
    if args.simulations < 100:
        parser.error("--simulations must be at least 100")
    if args.bootstrap_replicates < 100:
        parser.error("--bootstrap-replicates must be at least 100")
    if args.sample_size is not None and args.sample_sizes is not None:
        parser.error("use either --sample-size or --sample-sizes, not both")
    if args.sample_size is not None and args.sample_size < 100:
        parser.error("--sample-size must be at least the production minimum of 100")
    args.sample_sizes = (
        args.sample_sizes
        if args.sample_sizes is not None
        else (args.sample_size if args.sample_size is not None else 100,)
    )
    if not isfinite(args.volatility) or not 0 < args.volatility < 0.1:
        parser.error("--volatility must be finite and between zero and 0.1")
    return args


def main() -> int:
    args = parse_args()
    scenarios = [
        (distribution, rho)
        (distribution, rho, sample_size)
        for distribution in args.distributions
        for rho in args.autocorrelations
        for sample_size in args.sample_sizes
    ]
    rows: list[dict[str, Any]] = []
    for scenario_index, (distribution, rho, sample_size) in enumerate(scenarios):
        qualified = 0
        statuses: dict[str, int] = {}
        for simulation_index in range(args.simulations):
            data_rng = random.Random(
                args.seed + 1_000_003 * scenario_index + simulation_index
            )
            returns = _null_returns(
                data_rng,
                sample_size=sample_size,
                distribution=distribution,
                autocorrelation=rho,
                volatility=args.volatility,
            )
            equity = 100.0
            curve: list[dict[str, Any]] = [{"time": 1, "equity": equity}]
            for timestamp, value in enumerate(returns, start=2):
                equity *= 1.0 + value
                curve.append({"time": timestamp, "equity": equity})
            folds = [
                {"trade_count": sample_size // 5}
                for _ in range(5)
            ]
            report = summarize_bootstrap_edge_confidence(
                curve,
                folds,
                bootstrap_replicates=args.bootstrap_replicates,
                minimum_observations=100,
                minimum_folds=5,
                seed=args.seed + 104_729 * (scenario_index + 1) + simulation_index,
                sensitivity_replicates=0,
            )
            status = str(report["status"])
            statuses[status] = statuses.get(status, 0) + 1
            qualified += status == "QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"

        lower, upper = _wilson_interval(qualified, args.simulations)
        rate = qualified / args.simulations
        rows.append({
            "distribution": distribution,
            "sample_size": sample_size,
            "null_autocorrelation": rho,
            "volatility_per_event": args.volatility,
            "simulations": args.simulations,
            "bootstrap_replicates": args.bootstrap_replicates,
            "false_qualification_count": qualified,
            "false_qualification_rate": rate,
            "monte_carlo_95_ci_lower": lower,
            "monte_carlo_95_ci_upper": upper,
            "monte_carlo_standard_error": sqrt(rate * (1.0 - rate) / args.simulations),
            "status_counts": statuses,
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
            "autocorrelations": list(args.autocorrelations),
            "volatility_per_event": args.volatility,
            "seed": args.seed,
            "minimum_observations": 100,
            "minimum_folds": 5,
            "bootstrap_block_length_rule": "ceil(sqrt(n))",
            "qualification_gate": (
                "95% compounded-return percentile interval lower bound > 0 "
                "AND bootstrap probability of positive return >= 0.95"
            ),
            "sensitivity_resampling": "disabled for calibration; does not affect gate",
        },
        "production_gate_changed": False,
        "execution_authorized": False,
        "warning": (
            "Synthetic zero-mean null calibration of the existing portfolio "
            "qualification gate. This does not establish market validity, power, "
            "or a tradable edge and does not change qualification or execution."
        ),
        "results": rows,
    }
    (args.output / "portfolio_gate_calibration.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (args.output / "portfolio_gate_calibration.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Scenario rows: {len(rows)}")
    print(f"JSON report: {args.output / 'portfolio_gate_calibration.json'}")
    print(f"CSV report: {args.output / 'portfolio_gate_calibration.csv'}")
    print("Production qualification gate changed: NO")
    print("Execution authorized: NO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
