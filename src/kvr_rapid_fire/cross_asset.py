from __future__ import annotations

from math import isfinite, sqrt
from statistics import fmean
from typing import Any


def _pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 2:
        return None
    left_mean = fmean(left)
    right_mean = fmean(right)
    a = [value - left_mean for value in left]
    b = [value - right_mean for value in right]
    left_ss = sum(value * value for value in a)
    right_ss = sum(value * value for value in b)
    if left_ss <= 0 or right_ss <= 0:
        return None
    covariance = sum(x * y for x, y in zip(a, b, strict=True))
    return covariance / sqrt(left_ss * right_ss)


def build_cross_asset_intelligence(
    results: list[dict[str, Any]],
    *,
    redundancy_threshold: float = 0.80,
    min_correlation_observations: int = 20,
) -> dict[str, Any]:
    """Rank from validation evidence; use frozen test trades only for redundancy."""
    if not 0.0 < redundancy_threshold <= 1.0:
        raise ValueError("redundancy_threshold must be in (0, 1]")
    if min_correlation_observations < 3:
        raise ValueError("min_correlation_observations must be at least 3")

    ranked: list[dict[str, Any]] = []
    test_returns: dict[str, dict[int, float]] = {}
    for item in results:
        if item.get("status") != "COMPLETED":
            continue
        symbol = str(item.get("symbol", "")).strip()
        report = item.get("report")
        if not symbol or not isinstance(report, dict):
            continue
        validation = report.get("validation", {})
        candidates = validation.get("threshold_candidates", [])
        valid = [
            candidate for candidate in candidates
            if isinstance(candidate, dict)
            and isinstance(candidate.get("net_mean_return"), (int, float))
            and isfinite(float(candidate["net_mean_return"]))
            and int(candidate.get("trade_count", 0)) > 0
        ] if isinstance(candidates, list) else []
        best = max(
            valid,
            key=lambda row: (float(row["net_mean_return"]), int(row["trade_count"])),
            default=None,
        )
        if best is not None:
            ranked.append({
                "symbol": symbol,
                "research_status": report.get("status", "UNKNOWN"),
                "validation_net_mean_return": float(best["net_mean_return"]),
                "validation_net_compounded_return": best.get("net_compounded_return"),
                "validation_win_rate": best.get("net_win_rate"),
                "validation_trade_count": int(best["trade_count"]),
                "selected_confidence_threshold": float(best["confidence_threshold"]),
                "ranking_basis": "VALIDATION_ONLY",
            })

        test = report.get("test", {})
        trades = test.get("trades", []) if isinstance(test, dict) else []
        series: dict[int, float] = {}
        for trade in trades:
            try:
                timestamp = int(trade["signal_time"])
                value = float(trade["net_forward_return"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if timestamp > 0 and isfinite(value):
                series[timestamp] = value
        if series:
            test_returns[symbol] = series

    ranked.sort(
        key=lambda row: (row["validation_net_mean_return"], row["validation_trade_count"]),
        reverse=True,
    )
    symbols = sorted(test_returns)
    pairs: list[dict[str, Any]] = []
    for index, left_symbol in enumerate(symbols):
        for right_symbol in symbols[index + 1:]:
            left = test_returns[left_symbol]
            right = test_returns[right_symbol]
            timestamps = sorted(set(left) | set(right))
            left_values = [left.get(timestamp, 0.0) for timestamp in timestamps]
            right_values = [right.get(timestamp, 0.0) for timestamp in timestamps]
            correlation = (
                _pearson(left_values, right_values)
                if len(timestamps) >= min_correlation_observations else None
            )
            pairs.append({
                "symbol_a": left_symbol,
                "symbol_b": right_symbol,
                "aligned_test_timestamps": len(timestamps),
                "test_return_correlation": (
                    round(correlation, 6) if correlation is not None else None
                ),
                "redundant_at_threshold": (
                    abs(correlation) >= redundancy_threshold if correlation is not None else None
                ),
                "measurement": "HELD_OUT_TEST_EXACT_TIMESTAMP_ZERO_FILLED",
            })

    return {
        "method": "VALIDATION_ONLY_RANKING_WITH_HELD_OUT_TEST_REDUNDANCY",
        "ranking": ranked,
        "ranking_count": len(ranked),
        "test_period_redundancy": {
            "threshold": redundancy_threshold,
            "minimum_aligned_timestamps": min_correlation_observations,
            "pairs": pairs,
            "interpretation": (
                "Pairwise Pearson correlations use the union of exact M1 signal timestamps; "
                "no-trade timestamps are zero returns. This is a descriptive strategy-return "
                "overlap diagnostic, not causality."
            ),
        },
        "portfolio_status": "RESEARCH_ONLY_NOT_EXECUTION_AUTHORIZED",
        "guardrails": [
            "Instrument ranking uses validation threshold results only.",
            "Untouched test returns are excluded from ranking and threshold selection.",
            "Correlation is computed only after individual models are frozen.",
            "No portfolio weights, orders, or live allocation are generated.",
            "A research candidate is not evidence of durable profitability.",
        ],
    }
