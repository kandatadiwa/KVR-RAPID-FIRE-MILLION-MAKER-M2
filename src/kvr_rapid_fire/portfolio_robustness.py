from __future__ import annotations

from math import isfinite
from typing import Any


def build_walk_forward_robustness(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize per-symbol held-out fold consistency and transaction-cost survival.

    This is a descriptive, out-of-sample diagnostic. It does not tune models,
    choose thresholds, allocate capital, or authorize execution.
    """
    seen: set[str] = set()
    instruments: list[dict[str, Any]] = []
    skipped = 0
    failed = 0
    for item in results:
        status = str(item.get("status", "UNKNOWN")).upper()
        if status == "SKIPPED":
            skipped += 1
            continue
        if status == "FAILED":
            failed += 1
            continue
        if status != "COMPLETED":
            continue
        symbol = str(item.get("symbol", "")).strip()
        if not symbol:
            continue
        if symbol in seen:
            raise ValueError(f"duplicate walk-forward symbol: {symbol}")
        seen.add(symbol)
        report = item.get("report")
        if not isinstance(report, dict):
            continue
        folds = report.get("folds", [])
        if not isinstance(folds, list):
            folds = []
        qualified: list[dict[str, Any]] = []
        for fold in folds:
            if not isinstance(fold, dict):
                continue
            metrics = fold.get("test_net_metrics")
            if fold.get("status") not in {"EVALUATED", "INSUFFICIENT_TEST_TRADES"}:
                continue
            if not isinstance(metrics, dict):
                continue
            mean_return = metrics.get("mean_forward_return")
            trade_count = fold.get("test_trade_count", 0)
            if (
                isinstance(mean_return, (int, float))
                and not isinstance(mean_return, bool)
                and isfinite(float(mean_return))
                and isinstance(trade_count, int)
                and not isinstance(trade_count, bool)
                and trade_count > 0
            ):
                qualified.append({
                    "fold": int(fold.get("fold", len(qualified) + 1)),
                    "trade_count": trade_count,
                    "net_mean_return": float(mean_return),
                    "positive": float(mean_return) > 0,
                })
        positive_count = sum(row["positive"] for row in qualified)
        positive_fraction = positive_count / len(qualified) if qualified else None
        stress = report.get("cost_stress", [])
        stress_by_multiplier: dict[float, dict[str, Any]] = {}
        if isinstance(stress, list):
            for scenario in stress:
                if not isinstance(scenario, dict):
                    continue
                multiplier = scenario.get("cost_multiplier")
                if (
                    isinstance(multiplier, (int, float))
                    and not isinstance(multiplier, bool)
                    and isfinite(float(multiplier))
                ):
                    stress_by_multiplier[float(multiplier)] = scenario
        stress_summary = []
        for multiplier in (1.0, 1.5, 2.0, 3.0):
            scenario = stress_by_multiplier.get(multiplier)
            metrics = scenario.get("pooled_net_test_metrics") if scenario else None
            mean_return = metrics.get("mean_forward_return") if isinstance(metrics, dict) else None
            stress_summary.append({
                "cost_multiplier": multiplier,
                "qualified_fold_count": scenario.get("qualified_fold_count", 0) if scenario else 0,
                "positive_net_fold_fraction": (
                    scenario.get("positive_net_fold_fraction") if scenario else None
                ),
                "pooled_net_mean_return": mean_return,
                "survives_positive_net_mean": (
                    isinstance(mean_return, (int, float))
                    and not isinstance(mean_return, bool)
                    and isfinite(float(mean_return))
                    and float(mean_return) > 0
                ),
            })
        if len(qualified) < 3:
            tier = "INSUFFICIENT_FOLD_EVIDENCE"
        elif (
            positive_fraction is not None
            and positive_fraction >= 0.70
            and stress_summary[1]["survives_positive_net_mean"]
        ):
            tier = "REPEATED_AND_1_5X_COST_RESILIENT"
        elif positive_fraction is not None and positive_fraction >= 0.50:
            tier = "MIXED_OUT_OF_SAMPLE_EVIDENCE"
        else:
            tier = "WEAK_OR_NEGATIVE_OUT_OF_SAMPLE_EVIDENCE"
        instruments.append({
            "symbol": symbol,
            "fold_count": len(folds),
            "qualified_fold_count": len(qualified),
            "positive_net_fold_count": positive_count,
            "positive_net_fold_fraction": positive_fraction,
            "total_qualified_test_trades": sum(row["trade_count"] for row in qualified),
            "qualified_fold_results": qualified,
            "cost_stress": stress_summary,
            "robustness_tier": tier,
            "ranking_basis": "HELD_OUT_WALK_FORWARD_FOLD_CONSISTENCY_AND_COST_STRESS",
        })
    instruments.sort(
        key=lambda row: (
            row["positive_net_fold_fraction"] is not None,
            (
                row["positive_net_fold_fraction"]
                if row["positive_net_fold_fraction"] is not None else -1.0
            ),
            row["cost_stress"][1]["survives_positive_net_mean"],
            row["qualified_fold_count"],
            row["total_qualified_test_trades"],
        ),
        reverse=True,
    )
    return {
        "method": "CROSS_ASSET_WALK_FORWARD_CONSISTENCY_AND_COST_RESILIENCE",
        "instrument_count": len(instruments),
        "skipped_count": skipped,
        "failed_count": failed,
        "ranking": instruments,
        "interpretation": (
            "This comparison summarizes successive held-out walk-forward folds. "
            "The resilience tier requires at least three qualified folds, at least "
            "70% positive net folds, and positive pooled mean return at 1.5x assumed "
            "transaction costs. These are descriptive research thresholds, not "
            "statistical proof, a live ranking signal, or execution authorization."
        ),
        "guardrails": [
            (
                "Only held-out test-fold results are summarized; validation is used "
                "only inside each fold to select its threshold."
            ),
            "No fold outcome is used to refit or retune a model in this report.",
            "Skipped and failed instruments are excluded from ranking and remain unassessed.",
            "Cost stress keeps each fold's validation-selected threshold fixed.",
            "No portfolio weights, orders, or live allocation are generated.",
        ],
    }
