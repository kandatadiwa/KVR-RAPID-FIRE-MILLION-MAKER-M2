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
    """Replay frozen per-symbol test trades using fixed equal asset sleeves.

    Capital is divided across the entire visible Market Watch universe, not just
    successful models. Failed/skipped symbols therefore remain in cash. Each
    symbol has one fixed sleeve; its non-overlapping trades compound only that
    sleeve. Test windows are intersected before any trade is included.
    """
    completed: list[tuple[str, dict[str, Any], tuple[int, int]]] = []
    for item in results:
        if item.get("status") != "COMPLETED":
            continue
        symbol = str(item.get("symbol", "")).strip()
        report = item.get("report")
        if not symbol or not isinstance(report, dict):
            continue
        window = _valid_test_window(report)
        if window is not None:
            completed.append((symbol, report, window))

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
    if len({symbol for symbol, _, _ in completed}) != len(completed):
        raise ValueError("duplicate completed symbols are not allowed")
    if not completed:
        return {
            "status": "INSUFFICIENT_COMMON_TEST_WINDOW",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "included_symbols": [],
            "excluded_symbols": [
                str(item.get("symbol", "")) for item in results
            ],
            "trade_count": 0,
            "interpretation": "No completed instrument has a valid held-out test window.",
        }

    common_start = max(window[0] for _, _, window in completed)
    common_end = min(window[1] for _, _, window in completed)
    if common_start >= common_end:
        return {
            "status": "NO_OVERLAPPING_TEST_WINDOW",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "instrument_test_windows": {
                symbol: {"start": window[0], "end": window[1]}
                for symbol, _, window in completed
            },
            "included_symbols": [],
            "trade_count": 0,
            "interpretation": (
                "Per-instrument test partitions do not overlap in calendar time; "
                "a synchronized portfolio result cannot be computed."
            ),
        }

    sleeve_allocation = virtual_capital / universe_count
    sleeves = {symbol: sleeve_allocation for symbol, _, _ in completed}
    included_symbols = [symbol for symbol, _, _ in completed]
    trades_by_exit: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    all_trades: list[tuple[str, dict[str, Any]]] = []
    excluded_outside_window = 0
    invalid_returns: list[dict[str, Any]] = []

    for symbol, report, _ in completed:
        test = report.get("test", {})
        trades = test.get("trades", []) if isinstance(test, dict) else []
        for trade in trades:
            try:
                entry = int(trade["time"])
                exit_time = int(trade["label_end_time"])
                net_return = float(trade["net_forward_return"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if entry < common_start or exit_time > common_end:
                excluded_outside_window += 1
                continue
            if entry <= 0 or exit_time <= entry or not isfinite(net_return):
                continue
            if net_return <= -1.0:
                invalid_returns.append({
                    "symbol": symbol,
                    "entry_time": entry,
                    "exit_time": exit_time,
                    "net_forward_return": net_return,
                })
                continue
            normalized = {
                **trade,
                "time": entry,
                "label_end_time": exit_time,
                "net_forward_return": net_return,
            }
            trades_by_exit.setdefault(exit_time, []).append((symbol, normalized))
            all_trades.append((symbol, normalized))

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
                "At least one net trade return is at or below -100%, which is "
                "incompatible with this unlevered fixed-sleeve accounting model. "
                "No portfolio equity result is reported."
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
            if str(item.get("symbol", "")) not in included_symbols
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
        "interpretation": (
            "The virtual allocation is split equally across every visible Market Watch "
            "symbol; skipped/failed symbols remain in cash. Each included symbol's "
            "non-overlapping net test trades compound only its fixed sleeve. This is "
            "an unlevered research accounting model, not MT5 margin, stop-risk, fill, "
            "financing, or execution simulation."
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

    ranked: list[dict[str, Any]] = []
    valid_windows = [
        window
        for item in results
        if item.get("status") == "COMPLETED"
        and isinstance(item.get("report"), dict)
        and (window := _valid_test_window(item["report"])) is not None
    ]
    common_test_window = (
        (
            max(window[0] for window in valid_windows),
            min(window[1] for window in valid_windows),
        )
        if valid_windows else None
    )
    if common_test_window is not None and common_test_window[0] >= common_test_window[1]:
        common_test_window = None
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
                timestamp = int(trade["time"])
                exit_time = int(trade["label_end_time"])
                value = float(trade["net_forward_return"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (
                common_test_window is not None
                and common_test_window[0] <= timestamp
                and exit_time <= common_test_window[1]
                and timestamp > 0
                and exit_time > timestamp
                and isfinite(value)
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

    portfolio_test = _portfolio_test(
        results,
        universe_count=universe_count,
        virtual_capital=float(virtual_capital),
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
            "threshold": redundancy_threshold,
            "minimum_aligned_timestamps": min_correlation_observations,
            "pairs": pairs,
            "interpretation": (
                "Pairwise Pearson correlations use the union of exact M1 trade-entry "
                "timestamps; no-trade timestamps are zero returns. This is a "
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


def build_walk_forward_portfolio_intelligence(
    results: list[dict[str, Any]],
    *,
    universe_count: int,
    virtual_capital: float = 100.0,
    redundancy_threshold: float = 0.80,
    min_correlation_observations: int = 20,
) -> dict[str, Any]:
    """Rank on validation folds and replay only synchronized held-out WF trades."""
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
    if not isinstance(universe_count, int) or isinstance(universe_count, bool) or universe_count < 0:
        raise ValueError("universe_count must be a non-negative integer")

    completed: list[tuple[str, list[dict[str, Any]]]] = []
    seen: set[str] = set()
    ranking: list[dict[str, Any]] = []
    windows: dict[str, tuple[int, int]] = {}
    symbol_test_returns: dict[str, dict[int, float]] = {}
    test_diagnostics: list[dict[str, Any]] = []

    for item in results:
        if item.get("status") != "COMPLETED":
            continue
        symbol = str(item.get("symbol", "")).strip()
        report = item.get("report")
        if not symbol or not isinstance(report, dict):
            continue
        if symbol in seen:
            raise ValueError("duplicate completed symbols are not allowed")
        seen.add(symbol)
        folds = report.get("folds", [])
        if not isinstance(folds, list):
            continue
        completed.append((symbol, folds))

        valid_windows = [
            (int(fold["test_start_time"]), int(fold["test_end_time"]))
            for fold in folds
            if isinstance(fold, dict)
            and isinstance(fold.get("test_start_time"), int)
            and isinstance(fold.get("test_end_time"), int)
            and fold["test_start_time"] > 0
            and fold["test_end_time"] > fold["test_start_time"]
        ]
        if valid_windows:
            windows[symbol] = (
                min(start for start, _ in valid_windows),
                max(end for _, end in valid_windows),
            )

        validation = [
            fold for fold in folds
            if isinstance(fold, dict)
            and isinstance(fold.get("validation_selected_net_mean_return"), (int, float))
            and isinstance(fold.get("validation_selected_trade_count"), int)
            and fold["validation_selected_trade_count"] > 0
            and fold.get("selected_confidence_threshold") is not None
        ]
        if validation:
            values = [float(fold["validation_selected_net_mean_return"]) for fold in validation]
            positive = sum(value > 0 for value in values)
            ordered = sorted(values)
            ranking.append({
                "symbol": symbol,
                "validation_fold_count": len(validation),
                "validation_total_trades": sum(
                    int(fold["validation_selected_trade_count"]) for fold in validation
                ),
                "mean_validation_net_return": fmean(values),
                "median_validation_net_return": ordered[len(ordered) // 2],
                "positive_validation_fold_fraction": positive / len(values),
                "ranking_basis": "AGGREGATED_VALIDATION_FOLDS_ONLY",
            })

    if len(completed) > universe_count:
        raise ValueError("completed symbol count cannot exceed visible universe count")
    ranking.sort(
        key=lambda row: (
            row["mean_validation_net_return"],
            row["positive_validation_fold_fraction"],
            row["validation_total_trades"],
        ),
        reverse=True,
    )

    common_start: int | None = None
    common_end: int | None = None
    if completed and len(windows) == len(completed):
        common_start = max(window[0] for window in windows.values())
        common_end = min(window[1] for window in windows.values())
        if common_start >= common_end:
            common_start = common_end = None

    trades: list[tuple[str, dict[str, Any]]] = []
    invalid_returns: list[dict[str, Any]] = []
    excluded_outside_window = 0
    for symbol, folds in completed:
        returns: dict[int, float] = {}
        symbol_trades = 0
        positive_folds = 0
        qualified_folds = 0
        for fold in folds:
            if not isinstance(fold, dict):
                continue
            metrics = fold.get("test_net_metrics")
            if (
                isinstance(metrics, dict)
                and isinstance(metrics.get("mean_forward_return"), (int, float))
                and int(fold.get("test_trade_count", 0)) > 0
            ):
                qualified_folds += 1
                positive_folds += float(metrics["mean_forward_return"]) > 0
            fold_trades = fold.get("test_trades", [])
            if not isinstance(fold_trades, list):
                continue
            for trade in fold_trades:
                try:
                    entry = int(trade["time"])
                    exit_time = int(trade["label_end_time"])
                    value = float(trade["net_forward_return"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if (
                    common_start is None or common_end is None
                    or entry < common_start or exit_time > common_end
                ):
                    excluded_outside_window += 1
                    continue
                if entry <= 0 or exit_time <= entry or not isfinite(value):
                    continue
                if value <= -1.0:
                    invalid_returns.append({
                        "symbol": symbol, "entry_time": entry,
                        "exit_time": exit_time, "net_forward_return": value,
                    })
                    continue
                frozen = {**trade, "time": entry, "label_end_time": exit_time, "net_forward_return": value}
                trades.append((symbol, frozen))
                returns[entry] = value
                symbol_trades += 1
        if returns:
            symbol_test_returns[symbol] = returns
        test_diagnostics.append({
            "symbol": symbol,
            "held_out_trade_count": symbol_trades,
            "qualified_test_fold_count": qualified_folds,
            "positive_test_fold_fraction": (
                positive_folds / qualified_folds if qualified_folds else None
            ),
            "measurement": "HELD_OUT_TEST_ONLY_NOT_USED_FOR_RANKING",
        })

    if common_start is None or common_end is None:
        portfolio: dict[str, Any] = {
            "status": "NO_COMMON_WALK_FORWARD_WINDOW",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "trade_count": 0,
            "included_symbols": [],
            "interpretation": "Completed instruments do not share a common calendar interval across their held-out walk-forward folds.",
        }
    elif invalid_returns:
        portfolio = {
            "status": "INVALID_UNLEVERED_RETURN",
            "initial_virtual_capital": virtual_capital,
            "universe_count": universe_count,
            "common_test_start": common_start,
            "common_test_end": common_end,
            "invalid_returns": invalid_returns,
            "trade_count": len(trades),
            "interpretation": "A held-out net return at or below -100% is incompatible with fixed unlevered sleeves.",
        }
    else:
        allocation = virtual_capital / universe_count if universe_count else 0.0
        sleeves = {symbol: allocation for symbol, _ in completed}
        events: dict[int, list[tuple[str, dict[str, Any]]]] = {}
        for symbol, trade in trades:
            events.setdefault(int(trade["label_end_time"]), []).append((symbol, trade))
        equity = virtual_capital
        peak = equity
        drawdown = 0.0
        curve = [{"time": common_start, "equity": equity}]
        profit = loss = 0.0
        wins = 0
        for exit_time in sorted(events):
            for symbol, trade in events[exit_time]:
                pnl = sleeves[symbol] * float(trade["net_forward_return"])
                sleeves[symbol] += pnl
                if pnl > 0:
                    profit += pnl
                    wins += 1
                elif pnl < 0:
                    loss += abs(pnl)
            idle_cash = allocation * max(0, universe_count - len(completed))
            equity = idle_cash + sum(sleeves.values())
            peak = max(peak, equity)
            if peak > 0:
                drawdown = max(drawdown, (peak - equity) / peak)
            curve.append({"time": exit_time, "equity": equity})
        portfolio = {
            "status": "COMPLETED" if trades else "NO_TEST_TRADES",
            "accounting_model": "FIXED_EQUAL_PER_SYMBOL_SLEEVES_COMPOUNDED_PER_SYMBOL",
            "initial_virtual_capital": virtual_capital,
            "final_virtual_equity": equity,
            "net_profit": equity - virtual_capital,
            "net_return": equity / virtual_capital - 1.0,
            "max_drawdown": drawdown,
            "trade_count": len(trades),
            "win_rate": wins / len(trades) if trades else None,
            "profit_factor": profit / loss if loss > 0 else None,
            "max_simultaneous_open_positions": _max_concurrent_positions(trades),
            "universe_count": universe_count,
            "included_symbols": [symbol for symbol, _ in completed],
            "excluded_symbols": [
                str(item.get("symbol", "")) for item in results
                if str(item.get("symbol", "")) not in {symbol for symbol, _ in completed}
            ],
            "per_symbol_sleeve_allocation": allocation,
            "cash_reserved_for_excluded_symbols": allocation * max(0, universe_count - len(completed)),
            "common_test_start": common_start,
            "common_test_end": common_end,
            "trades_excluded_outside_common_window": excluded_outside_window,
            "equity_curve": curve,
            "interpretation": (
                "Synchronized held-out walk-forward trades compound within fixed equal "
                "per-symbol sleeves allocated across the full visible universe. "
                "Skipped/failed instruments remain in cash. This is not MT5 margin, "
                "stop-risk, financing, fill, or execution simulation."
            ),
        }

    pairs: list[dict[str, Any]] = []
    symbols = sorted(symbol_test_returns)
    for index, left_symbol in enumerate(symbols):
        for right_symbol in symbols[index + 1:]:
            left, right = symbol_test_returns[left_symbol], symbol_test_returns[right_symbol]
            timestamps = sorted(set(left) | set(right))
            correlation = (
                _pearson(
                    [left.get(timestamp, 0.0) for timestamp in timestamps],
                    [right.get(timestamp, 0.0) for timestamp in timestamps],
                )
                if len(timestamps) >= min_correlation_observations else None
            )
            pairs.append({
                "symbol_a": left_symbol,
                "symbol_b": right_symbol,
                "aligned_test_timestamps": len(timestamps),
                "test_return_correlation": round(correlation, 6) if correlation is not None else None,
                "redundant_at_threshold": abs(correlation) >= redundancy_threshold if correlation is not None else None,
                "measurement": "WALK_FORWARD_HELD_OUT_TEST_ENTRY_TIMESTAMPS_ZERO_FILLED",
            })

    return {
        "method": "WALK_FORWARD_VALIDATION_RANKING_SYNCHRONIZED_HELD_OUT_PORTFOLIO",
        "ranking": ranking,
        "ranking_count": len(ranking),
        "held_out_test_diagnostics": test_diagnostics,
        "portfolio_test": portfolio,
        "test_period_redundancy": {
            "threshold": redundancy_threshold,
            "minimum_aligned_timestamps": min_correlation_observations,
            "pairs": pairs,
            "interpretation": "Pairwise correlations use exact held-out trade-entry timestamps with no-trade timestamps zero-filled; descriptive redundancy, not causality.",
        },
        "portfolio_status": "RESEARCH_ONLY_NOT_EXECUTION_AUTHORIZED",
        "guardrails": [
            "Instrument ranking aggregates validation-fold results only.",
            "Held-out test outcomes never select thresholds or affect ranking.",
            "Portfolio replay uses only frozen trades from non-overlapping held-out folds.",
            "Capital is split equally across the full visible Market Watch universe.",
            "Skipped and failed symbols remain in cash.",
            "The unlevered sleeve model does not simulate broker margin or stop risk.",
            "No portfolio weights, orders, or live allocation are generated.",
            "Historical performance is not proof of durable profitability.",
        ],
    }
