from __future__ import annotations

from math import isfinite, sqrt
from statistics import fmean
from typing import Any

from kvr_rapid_fire.portfolio_risk import summarize_drawdown_risk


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


def _valid_test_window(report: dict[str, Any]) -> tuple[int, int] | None:
    split = report.get("split", {})
    if not isinstance(split, dict):
        return None
    try:
        start = int(split["test_start_time"])
        end = int(split["test_end_time"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return (start, end) if 0 < start < end else None


def _portfolio_test(
    results: list[dict[str, Any]],
    *,
    universe_count: int,
    virtual_capital: float,
) -> dict[str, Any]:
    """Replay frozen test trades using fixed equal sleeves and strict validation.

    Each symbol's trades must be chronological and non-overlapping because the
    accounting model compounds one fixed sleeve per symbol. Malformed completed
    evidence invalidates the replay instead of being silently dropped.
    """
    completed: list[tuple[str, dict[str, Any], tuple[int, int], list[dict[str, Any]]]] = []
    invalid_evidence: list[dict[str, Any]] = []
    seen: set[str] = set()

    for result_index, item in enumerate(results):
        if not isinstance(item, dict):
            invalid_evidence.append({
                "result_index": result_index,
                "reason": "RESULT_MUST_BE_AN_OBJECT",
            })
            continue
        status = item.get("status")
        if not isinstance(status, str):
            invalid_evidence.append({
                "result_index": result_index,
                "reason": "RESULT_STATUS_MUST_BE_A_STRING",
            })
            continue
        if status.upper() != "COMPLETED":
            continue

        symbol_value = item.get("symbol")
        symbol = symbol_value.strip() if isinstance(symbol_value, str) else ""
        if not symbol:
            invalid_evidence.append({
                "result_index": result_index,
                "reason": "COMPLETED_RESULT_REQUIRES_SYMBOL",
            })
            continue
        if symbol in seen:
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "DUPLICATE_COMPLETED_SYMBOL",
            })
            continue
        seen.add(symbol)

        report = item.get("report")
        if not isinstance(report, dict):
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "COMPLETED_REPORT_MUST_BE_AN_OBJECT",
            })
            continue
        split = report.get("split")
        if not isinstance(split, dict):
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "TEST_SPLIT_MUST_BE_AN_OBJECT",
            })
            continue
        start = split.get("test_start_time")
        end = split.get("test_end_time")
        if (
            not isinstance(start, int)
            or isinstance(start, bool)
            or not isinstance(end, int)
            or isinstance(end, bool)
        ):
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "TEST_WINDOW_TIMESTAMPS_MUST_BE_INTEGER",
            })
            continue
        if start <= 0 or end <= start:
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "INVALID_TEST_WINDOW",
            })
            continue

        test = report.get("test")
        if not isinstance(test, dict) or not isinstance(test.get("trades"), list):
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "TEST_TRADES_MUST_BE_A_LIST",
            })
            continue

        validated_trades: list[dict[str, Any]] = []
        previous_entry = 0
        previous_exit = 0
        symbol_invalid = False
        for trade_index, trade in enumerate(test["trades"]):
            if not isinstance(trade, dict):
                invalid_evidence.append({
                    "symbol": symbol,
                    "trade_index": trade_index,
                    "reason": "TRADE_MUST_BE_AN_OBJECT",
                })
                symbol_invalid = True
                continue
            entry = trade.get("time")
            exit_time = trade.get("label_end_time")
            net_return = trade.get("net_forward_return")
            if (
                not isinstance(entry, int)
                or isinstance(entry, bool)
                or not isinstance(exit_time, int)
                or isinstance(exit_time, bool)
            ):
                invalid_evidence.append({
                    "symbol": symbol,
                    "trade_index": trade_index,
                    "reason": "TRADE_TIMESTAMPS_MUST_BE_INTEGER",
                })
                symbol_invalid = True
                continue
            if (
                not isinstance(net_return, (int, float))
                or isinstance(net_return, bool)
                or not isfinite(float(net_return))
            ):
                invalid_evidence.append({
                    "symbol": symbol,
                    "trade_index": trade_index,
                    "reason": "TRADE_RETURN_MUST_BE_FINITE_NUMERIC",
                })
                symbol_invalid = True
                continue
            if entry <= 0 or exit_time <= entry or entry < start or entry > end:
                invalid_evidence.append({
                    "symbol": symbol,
                    "trade_index": trade_index,
                    "reason": "TRADE_OUTSIDE_VALID_TEST_WINDOW",
                })
                symbol_invalid = True
                continue
            if entry <= previous_entry or entry < previous_exit:
                invalid_evidence.append({
                    "symbol": symbol,
                    "trade_index": trade_index,
                    "reason": "TRADE_TIMES_NOT_CHRONOLOGICAL_OR_OVERLAPPING",
                })
                symbol_invalid = True
                continue
            previous_entry = entry
            previous_exit = exit_time
            validated_trades.append({
                **trade,
                "time": entry,
                "label_end_time": exit_time,
                "net_forward_return": float(net_return),
            })

        if not symbol_invalid:
            completed.append((symbol, report, (start, end), validated_trades))

    if invalid_evidence:
        return {
            "status": "INVALID_PORTFOLIO_EVIDENCE",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "invalid_evidence_count": len(invalid_evidence),
            "invalid_evidence": invalid_evidence,
            "trade_count": 0,
            "interpretation": (
                "At least one completed instrument or held-out trade row is malformed. "
                "The portfolio replay is rejected; invalid rows are never silently "
                "removed from the accounting sample."
            ),
        }

    if universe_count == 0:
        return {
            "status": "EMPTY_UNIVERSE",
            "initial_virtual_capital": virtual_capital,
            "universe_count": 0,
            "included_symbols": [],
            "trade_count": 0,
            "interpretation": "Market Watch returned no instruments.",
        }
    if len(completed) > universe_count:
        raise ValueError("completed symbol count cannot exceed the visible universe count")
    if not completed:
        return {
            "status": "INSUFFICIENT_COMMON_TEST_WINDOW",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "included_symbols": [],
            "excluded_symbols": [
                str(item.get("symbol", "")) for item in results
                if isinstance(item, dict)
            ],
            "trade_count": 0,
            "interpretation": "No completed instrument has a valid held-out test window.",
        }

    common_start = max(window[0] for _, _, window, _ in completed)
    common_end = min(window[1] for _, _, window, _ in completed)
    if common_start >= common_end:
        return {
            "status": "NO_OVERLAPPING_TEST_WINDOW",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "instrument_test_windows": {
                symbol: {"start": window[0], "end": window[1]}
                for symbol, _, window, _ in completed
            },
            "included_symbols": [],
            "trade_count": 0,
            "interpretation": (
                "Per-instrument test partitions do not overlap in calendar time; "
                "a synchronized portfolio result cannot be computed."
            ),
        }

    sleeve_allocation = virtual_capital / universe_count
    sleeves = {symbol: sleeve_allocation for symbol, _, _, _ in completed}
    included_symbols = [symbol for symbol, _, _, _ in completed]
    trades_by_exit: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    all_trades: list[tuple[str, dict[str, Any]]] = []
    excluded_outside_window = 0
    invalid_returns: list[dict[str, Any]] = []

    for symbol, _, _, trades in completed:
        for trade in trades:
            entry = int(trade["time"])
            exit_time = int(trade["label_end_time"])
            net_return = float(trade["net_forward_return"])
            if entry < common_start or exit_time > common_end:
                excluded_outside_window += 1
                continue
            if net_return <= -1.0:
                invalid_returns.append({
                    "symbol": symbol,
                    "entry_time": entry,
                    "exit_time": exit_time,
                    "net_forward_return": net_return,
                })
                continue
            trades_by_exit.setdefault(exit_time, []).append((symbol, trade))
            all_trades.append((symbol, trade))

    if invalid_returns:
        return {
            "status": "INVALID_UNLEVERED_RETURN",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "common_test_start": common_start,
            "common_test_end": common_end,
            "invalid_returns": invalid_returns,
            "trade_count": len(all_trades),
            "interpretation": (
                "At least one included net trade return is at or below -100%, "
                "incompatible with unlevered fixed-sleeve accounting. No portfolio "
                "equity result is reported."
            ),
        }

    equity = virtual_capital
    peak = equity
    max_drawdown = 0.0
    equity_curve = [{"time": common_start, "equity": equity}]
    gross_profit_dollars = 0.0
    gross_loss_dollars = 0.0
    winning_trades = 0
    symbol_trade_counts: dict[str, int] = {symbol: 0 for symbol in included_symbols}

    for exit_time in sorted(trades_by_exit):
        for symbol, trade in trades_by_exit[exit_time]:
            before = sleeves[symbol]
            pnl = before * float(trade["net_forward_return"])
            sleeves[symbol] = before + pnl
            if pnl > 0:
                gross_profit_dollars += pnl
                winning_trades += 1
            elif pnl < 0:
                gross_loss_dollars += abs(pnl)
            symbol_trade_counts[symbol] += 1
        idle_cash = virtual_capital - sleeve_allocation * len(included_symbols)
        equity = idle_cash + sum(sleeves.values())
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
        equity_curve.append({"time": exit_time, "equity": equity})

    final_equity = equity
    all_trades.sort(key=lambda item: (int(item[1]["time"]), item[0]))
    risk_diagnostics = summarize_drawdown_risk(equity_curve, all_trades)
    return {
        "status": "COMPLETED" if all_trades else "NO_TEST_TRADES",
        "accounting_model": "FIXED_EQUAL_PER_SYMBOL_SLEEVES_COMPOUNDED_PER_SYMBOL",
        "initial_virtual_capital": virtual_capital,
        "final_virtual_equity": final_equity,
        "net_profit": final_equity - virtual_capital,
        "net_return": final_equity / virtual_capital - 1.0,
        "max_drawdown": max_drawdown,
        "trade_count": len(all_trades),
        "win_rate": winning_trades / len(all_trades) if all_trades else None,
        "profit_factor": (
            gross_profit_dollars / gross_loss_dollars
            if gross_loss_dollars > 0 else None
        ),
        "max_simultaneous_open_positions": _max_concurrent_positions(all_trades),
        "universe_count": universe_count,
        "included_symbols": included_symbols,
        "excluded_symbols": [
            str(item.get("symbol", ""))
            for item in results
            if isinstance(item, dict)
            and str(item.get("symbol", "")) not in included_symbols
        ],
        "per_symbol_sleeve_allocation": sleeve_allocation,
        "cash_reserved_for_excluded_symbols": (
            sleeve_allocation * max(0, universe_count - len(included_symbols))
        ),
        "per_symbol_trade_counts": symbol_trade_counts,
        "common_test_start": common_start,
        "common_test_end": common_end,
        "trades_excluded_outside_common_window": excluded_outside_window,
        "equity_curve": equity_curve,
        "risk_diagnostics": risk_diagnostics,
        "interpretation": (
            "The virtual allocation is split equally across every visible Market Watch "
            "symbol; skipped/failed symbols remain in cash. Each included symbol's "
            "chronological, non-overlapping net test trades compound only its fixed "
            "sleeve. This is an unlevered research accounting model, not MT5 margin, "
            "stop-risk, fill, financing, or execution simulation."
        ),
    }


def _max_concurrent_positions(
    trades: list[tuple[str, dict[str, Any]]],
) -> int:
    events: list[tuple[int, int]] = []
    for _, trade in trades:
        events.append((int(trade["time"]), 1))
        events.append((int(trade["label_end_time"]), -1))
    # Close intervals before opening new ones at the same timestamp.
    events.sort(key=lambda event: (event[0], event[1]))
    active = 0
    maximum = 0
    for _, change in events:
        active += change
        maximum = max(maximum, active)
    return maximum


def build_cross_asset_intelligence(
    results: list[dict[str, Any]],
    *,
    universe_count: int | None = None,
    virtual_capital: float = 100.0,
    redundancy_threshold: float = 0.80,
    min_correlation_observations: int = 20,
) -> dict[str, Any]:
    """Rank from validation evidence; test data only measures portfolio and redundancy."""
    if not isinstance(results, list):
        raise ValueError("results must be a list")
    if not 0.0 < redundancy_threshold <= 1.0:
        raise ValueError("redundancy_threshold must be in (0, 1]")
    if min_correlation_observations < 3:
        raise ValueError("min_correlation_observations must be at least 3")
    if (
        not isinstance(virtual_capital, (int, float))
        or isinstance(virtual_capital, bool)
        or not isfinite(virtual_capital)
        or virtual_capital <= 0
    ):
        raise ValueError("virtual_capital must be finite and positive")
    if universe_count is None:
        universe_count = len(results)
    if (
        not isinstance(universe_count, int)
        or isinstance(universe_count, bool)
        or universe_count < 0
    ):
        raise ValueError("universe_count must be a non-negative integer")

    # Validate the completed test journals before deriving any statistic from them.
    # If portfolio evidence is malformed, do not publish a correlation computed
    # from a silently reduced subset of that same held-out sample.
    portfolio_test = _portfolio_test(
        results,
        universe_count=universe_count,
        virtual_capital=float(virtual_capital),
    )
    invalid_test_evidence = portfolio_test.get("status") == "INVALID_PORTFOLIO_EVIDENCE"

    ranked: list[dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        if not isinstance(status, str) or status.upper() != "COMPLETED":
            continue
        symbol_value = item.get("symbol")
        symbol = symbol_value.strip() if isinstance(symbol_value, str) else ""
        report = item.get("report")
        if not symbol or not isinstance(report, dict):
            continue
        validation = report.get("validation", {})
        candidates = (
            validation.get("threshold_candidates", [])
            if isinstance(validation, dict) else []
        )
        valid = [
            candidate for candidate in candidates
            if isinstance(candidate, dict)
            and isinstance(candidate.get("net_mean_return"), (int, float))
            and not isinstance(candidate.get("net_mean_return"), bool)
            and isfinite(float(candidate["net_mean_return"]))
            and isinstance(candidate.get("trade_count", 0), int)
            and not isinstance(candidate.get("trade_count", 0), bool)
            and int(candidate.get("trade_count", 0)) > 0
            and isinstance(candidate.get("confidence_threshold"), (int, float))
            and not isinstance(candidate.get("confidence_threshold"), bool)
            and isfinite(float(candidate["confidence_threshold"]))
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

    common_test_window: tuple[int, int] | None = None
    test_returns: dict[str, dict[int, float]] = {}
    if not invalid_test_evidence:
        valid_windows = [
            window
            for item in results
            if isinstance(item, dict)
            and isinstance(item.get("status"), str)
            and item["status"].upper() == "COMPLETED"
            and isinstance(item.get("report"), dict)
            and (window := _valid_test_window(item["report"])) is not None
        ]
        if valid_windows:
            common_test_window = (
                max(window[0] for window in valid_windows),
                min(window[1] for window in valid_windows),
            )
            if common_test_window[0] >= common_test_window[1]:
                common_test_window = None

        if common_test_window is not None:
            for item in results:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("status"), str)
                    or item["status"].upper() != "COMPLETED"
                ):
                    continue
                symbol = str(item["symbol"]).strip()
                report = item["report"]
                trades = report["test"]["trades"]
                series: dict[int, float] = {}
                for trade in trades:
                    timestamp = int(trade["time"])
                    exit_time = int(trade["label_end_time"])
                    value = float(trade["net_forward_return"])
                    if (
                        common_test_window[0] <= timestamp
                        and exit_time <= common_test_window[1]
                    ):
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

    redundancy_status = (
        "INVALID_TEST_EVIDENCE"
        if invalid_test_evidence
        else "COMPUTED" if common_test_window is not None
        else "NO_COMMON_TEST_WINDOW"
    )
    return {
        "method": "VALIDATION_ONLY_RANKING_WITH_HELD_OUT_TEST_PORTFOLIO_AND_REDUNDANCY",
        "ranking": ranked,
        "ranking_count": len(ranked),
        "portfolio_test": portfolio_test,
        "common_test_window": (
            {"start": common_test_window[0], "end": common_test_window[1]}
            if common_test_window is not None else None
        ),
        "test_period_redundancy": {
            "status": redundancy_status,
            "threshold": redundancy_threshold,
            "minimum_aligned_timestamps": min_correlation_observations,
            "pairs": pairs,
            "invalid_evidence": (
                portfolio_test.get("invalid_evidence", [])
                if invalid_test_evidence else []
            ),
            "interpretation": (
                "Pairwise Pearson correlations use the union of exact M1 trade-entry "
                "timestamps; no-trade timestamps are zero returns. If any completed "
                "test journal is malformed, the entire redundancy report is withheld "
                "rather than computed from a silently reduced sample. This is a "
                "descriptive strategy-return overlap diagnostic, not causality."
            ),
        },
        "portfolio_status": "RESEARCH_ONLY_NOT_EXECUTION_AUTHORIZED",
        "guardrails": [
            "Instrument ranking uses validation threshold results only.",
            "Untouched test returns are excluded from ranking and threshold selection.",
            "Portfolio accounting uses only frozen test trades in the common test window.",
            "The $100 equal-sleeve model is unlevered and does not simulate margin or stop risk.",
            "No recommended portfolio weights, orders, or live allocation are generated.",
            "A research candidate is not evidence of durable profitability.",
        ],
    }
