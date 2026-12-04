from __future__ import annotations

from math import isfinite
from typing import Any

from kvr_rapid_fire.portfolio_confidence import summarize_bootstrap_edge_confidence
from kvr_rapid_fire.portfolio_risk import summarize_drawdown_risk
from kvr_rapid_fire.portfolio_significance import summarize_multiple_testing_edge_significance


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
        "multiple_testing": summarize_multiple_testing_edge_significance(results),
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


def _max_concurrent_walk_forward_positions(
    trades: list[tuple[str, dict[str, Any]]],
) -> int:
    events: list[tuple[int, int]] = []
    for _, trade in trades:
        events.append((int(trade["time"]), 1))
        events.append((int(trade["label_end_time"]), -1))
    events.sort(key=lambda event: (event[0], event[1]))
    active = 0
    maximum = 0
    for _, change in events:
        active += change
        maximum = max(maximum, active)
    return maximum


def build_walk_forward_portfolio_replay(
    results: list[dict[str, Any]],
    *,
    universe_count: int,
    virtual_capital: float = 100.0,
) -> dict[str, Any]:
    """Replay synchronized held-out folds, rejecting malformed evidence.

    Every completed symbol/fold/trade is validated before portfolio accounting.
    Malformed rows invalidate the replay instead of being silently dropped.
    """
    if (
        not isinstance(universe_count, int)
        or isinstance(universe_count, bool)
        or universe_count < 0
    ):
        raise ValueError("universe_count must be a non-negative integer")
    if (
        not isinstance(virtual_capital, (int, float))
        or isinstance(virtual_capital, bool)
        or not isfinite(virtual_capital)
        or virtual_capital <= 0
    ):
        raise ValueError("virtual_capital must be finite and positive")
    if not isinstance(results, list):
        raise ValueError("results must be a list")
    if universe_count == 0:
        return {
            "status": "EMPTY_UNIVERSE",
            "initial_virtual_capital": float(virtual_capital),
            "universe_count": 0,
            "folds": [],
            "trade_count": 0,
            "interpretation": "Market Watch returned no instruments.",
        }

    completed: dict[str, dict[int, dict[str, Any]]] = {}
    invalid_evidence: list[dict[str, Any]] = []
    unlevered_violations: list[dict[str, Any]] = []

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
        if symbol in completed:
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "DUPLICATE_COMPLETED_SYMBOL",
            })
            continue

        report = item.get("report")
        if not isinstance(report, dict):
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "COMPLETED_REPORT_MUST_BE_AN_OBJECT",
            })
            continue
        folds = report.get("folds")
        if not isinstance(folds, list):
            invalid_evidence.append({
                "symbol": symbol,
                "reason": "REPORT_FOLDS_MUST_BE_A_LIST",
            })
            continue

        validated_folds: dict[int, dict[str, Any]] = {}
        for fold_index, fold in enumerate(folds):
            if not isinstance(fold, dict):
                invalid_evidence.append({
                    "symbol": symbol,
                    "fold_index": fold_index,
                    "reason": "FOLD_MUST_BE_AN_OBJECT",
                })
                continue

            fold_number = fold.get("fold")
            start = fold.get("test_start_time")
            end = fold.get(
                "test_window_end_time",
                fold.get("test_end_time"),
            )
            malformed_field: str | None = None
            if not isinstance(fold_number, int) or isinstance(fold_number, bool):
                malformed_field = "FOLD"
            elif not isinstance(start, int) or isinstance(start, bool):
                malformed_field = "TEST_START_TIME"
            elif not isinstance(end, int) or isinstance(end, bool):
                malformed_field = "TEST_WINDOW_END_TIME"
            if malformed_field is not None:
                invalid_evidence.append({
                    "symbol": symbol,
                    "fold_index": fold_index,
                    "reason": f"{malformed_field}_MUST_BE_AN_INTEGER",
                })
                continue
            # The explicit guards above narrow these values for static analysis.
            assert isinstance(fold_number, int)
            assert isinstance(start, int)
            assert isinstance(end, int)
            if fold_number < 1 or start <= 0 or end <= start:
                invalid_evidence.append({
                    "symbol": symbol,
                    "fold": fold_number,
                    "reason": "INVALID_FOLD_NUMBER_OR_TEST_WINDOW",
                })
                continue
            if fold_number in validated_folds:
                invalid_evidence.append({
                    "symbol": symbol,
                    "fold": fold_number,
                    "reason": "DUPLICATE_FOLD_NUMBER",
                })
                continue

            trades = fold.get("test_trades")
            if not isinstance(trades, list):
                invalid_evidence.append({
                    "symbol": symbol,
                    "fold": fold_number,
                    "reason": "FOLD_TEST_TRADES_MUST_BE_A_LIST",
                })
                continue

            validated_trades: list[dict[str, Any]] = []
            previous_entry = 0
            previous_exit = 0
            fold_invalid = False
            for trade_index, trade in enumerate(trades):
                if not isinstance(trade, dict):
                    invalid_evidence.append({
                        "symbol": symbol,
                        "fold": fold_number,
                        "trade_index": trade_index,
                        "reason": "TRADE_MUST_BE_AN_OBJECT",
                    })
                    fold_invalid = True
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
                        "fold": fold_number,
                        "trade_index": trade_index,
                        "reason": "TRADE_TIMESTAMPS_MUST_BE_INTEGER",
                    })
                    fold_invalid = True
                    continue
                if (
                    not isinstance(net_return, (int, float))
                    or isinstance(net_return, bool)
                    or not isfinite(float(net_return))
                ):
                    invalid_evidence.append({
                        "symbol": symbol,
                        "fold": fold_number,
                        "trade_index": trade_index,
                        "reason": "TRADE_RETURN_MUST_BE_FINITE_NUMERIC",
                    })
                    fold_invalid = True
                    continue
                if (
                    entry <= 0
                    or exit_time <= entry
                    or entry < start
                    or exit_time > end
                ):
                    invalid_evidence.append({
                        "symbol": symbol,
                        "fold": fold_number,
                        "trade_index": trade_index,
                        "reason": "TRADE_OUTSIDE_VALID_FOLD_WINDOW",
                    })
                    fold_invalid = True
                    continue
                if entry <= previous_entry or entry < previous_exit:
                    invalid_evidence.append({
                        "symbol": symbol,
                        "fold": fold_number,
                        "trade_index": trade_index,
                        "reason": "TRADE_TIMES_NOT_CHRONOLOGICAL_OR_OVERLAPPING",
                    })
                    fold_invalid = True
                    continue

                previous_entry = entry
                previous_exit = exit_time
                normalized_trade = {
                    **trade,
                    "time": entry,
                    "label_end_time": exit_time,
                    "net_forward_return": float(net_return),
                }
                validated_trades.append(normalized_trade)

            if not fold_invalid:
                validated_folds[fold_number] = {
                    **fold,
                    "fold": fold_number,
                    "test_start_time": start,
                    "test_window_end_time": end,
                    "test_trades": validated_trades,
                }

        completed[symbol] = validated_folds

    if invalid_evidence:
        return {
            "status": "INVALID_PORTFOLIO_EVIDENCE",
            "initial_virtual_capital": float(virtual_capital),
            "universe_count": universe_count,
            "completed_symbol_count": len(completed),
            "invalid_evidence_count": len(invalid_evidence),
            "invalid_evidence": invalid_evidence,
            "trade_count": 0,
            "interpretation": (
                "At least one completed symbol, fold, or trade row is malformed. "
                "The synchronized portfolio replay is rejected; invalid rows are "
                "never silently removed from the evidence."
            ),
        }
    if len(completed) > universe_count:
        raise ValueError("completed symbol count cannot exceed the visible universe count")

    fold_map: dict[int, dict[str, dict[str, Any]]] = {}
    for symbol, folds in completed.items():
        for fold_number, fold in folds.items():
            fold_map.setdefault(fold_number, {})[symbol] = fold

    fold_windows: list[dict[str, Any]] = []
    for fold_number in sorted(fold_map):
        members = fold_map[fold_number]
        common_start = max(int(row["test_start_time"]) for row in members.values())
        common_end = min(int(row["test_window_end_time"]) for row in members.values())
        if common_start >= common_end:
            continue
        fold_windows.append({
            "fold": fold_number,
            "start": common_start,
            "end": common_end,
            "symbols": sorted(members),
        })

    if not fold_windows:
        return {
            "status": "NO_COMMON_FOLD_WINDOWS",
            "initial_virtual_capital": float(virtual_capital),
            "universe_count": universe_count,
            "completed_symbol_count": len(completed),
            "folds": [],
            "trade_count": 0,
            "cash_reserved_for_unassessed_symbols": float(virtual_capital),
            "interpretation": (
                "No overlapping held-out fold windows were available across the "
                "completed instruments; synchronized walk-forward replay is unavailable."
            ),
        }

    for previous, current in zip(fold_windows, fold_windows[1:], strict=False):
        if int(current["start"]) <= int(previous["end"]):
            return {
                "status": "OVERLAPPING_COMMON_FOLD_WINDOWS",
                "initial_virtual_capital": float(virtual_capital),
                "universe_count": universe_count,
                "folds": fold_windows,
                "trade_count": 0,
                "interpretation": (
                    "Common calendar windows for adjacent fold numbers overlap. "
                    "Replay is rejected to prevent double-counting calendar exposure."
                ),
            }

    sleeve_allocation = float(virtual_capital) / universe_count
    sleeves = {symbol: sleeve_allocation for symbol in completed}
    all_trades: list[tuple[str, dict[str, Any]]] = []
    fold_summaries: list[dict[str, Any]] = []
    for window in fold_windows:
        fold_number = int(window["fold"])
        fold_trades = 0
        for symbol in window["symbols"]:
            fold = fold_map[fold_number][symbol]
            for trade in fold["test_trades"]:
                entry = int(trade["time"])
                exit_time = int(trade["label_end_time"])
                if entry < int(window["start"]) or exit_time > int(window["end"]):
                    continue
                net_return = float(trade["net_forward_return"])
                if net_return <= -1.0:
                    unlevered_violations.append({
                        "symbol": symbol,
                        "fold": fold_number,
                        "entry_time": entry,
                        "exit_time": exit_time,
                        "net_forward_return": net_return,
                    })
                all_trades.append((symbol, {
                    **trade,
                    "time": entry,
                    "label_end_time": exit_time,
                    "net_forward_return": net_return,
                    "fold": fold_number,
                }))
                fold_trades += 1
        fold_summaries.append({
            "fold": fold_number,
            "common_start": int(window["start"]),
            "common_end": int(window["end"]),
            "participating_symbols": window["symbols"],
            "trade_count": fold_trades,
        })

    if unlevered_violations:
        return {
            "status": "INVALID_UNLEVERED_RETURN",
            "initial_virtual_capital": float(virtual_capital),
            "universe_count": universe_count,
            "invalid_returns": unlevered_violations,
            "folds": fold_summaries,
            "trade_count": len(all_trades),
            "interpretation": (
                "At least one held-out trade return is at or below -100%, "
                "incompatible with unlevered fixed-sleeve accounting. No equity "
                "result is reported."
            ),
        }

    trades_by_exit: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    for symbol, trade in all_trades:
        trades_by_exit.setdefault(int(trade["label_end_time"]), []).append((symbol, trade))
    equity = float(virtual_capital)
    peak = equity
    max_drawdown = 0.0
    equity_curve: list[dict[str, float | int]] = [
        {"time": int(fold_windows[0]["start"]), "equity": equity}
    ]
    symbol_trade_counts = {symbol: 0 for symbol in completed}
    winning_trades = 0
    gross_profit = 0.0
    gross_loss = 0.0
    idle_cash = float(virtual_capital) - sleeve_allocation * len(sleeves)
    for exit_time in sorted(trades_by_exit):
        for symbol, trade in trades_by_exit[exit_time]:
            before = sleeves[symbol]
            pnl = before * float(trade["net_forward_return"])
            sleeves[symbol] = before + pnl
            if pnl > 0:
                winning_trades += 1
                gross_profit += pnl
            elif pnl < 0:
                gross_loss += abs(pnl)
            symbol_trade_counts[symbol] += 1
        equity = idle_cash + sum(sleeves.values())
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
        equity_curve.append({"time": exit_time, "equity": equity})

    risk = summarize_drawdown_risk(equity_curve, all_trades)
    confidence = summarize_bootstrap_edge_confidence(equity_curve, fold_summaries)
    final_equity = equity
    return {
        "status": "COMPLETED" if all_trades else "NO_TEST_TRADES",
        "accounting_model": (
            "FIXED_EQUAL_PER_SYMBOL_SLEEVES_COMPOUNDED_ACROSS_NON_OVERLAPPING_FOLDS"
        ),
        "initial_virtual_capital": float(virtual_capital),
        "final_virtual_equity": final_equity,
        "net_profit": final_equity - float(virtual_capital),
        "net_return": final_equity / float(virtual_capital) - 1.0,
        "max_drawdown": max_drawdown,
        "trade_count": len(all_trades),
        "win_rate": winning_trades / len(all_trades) if all_trades else None,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
        "max_simultaneous_open_positions": _max_concurrent_walk_forward_positions(all_trades),
        "universe_count": universe_count,
        "completed_symbol_count": len(completed),
        "included_symbols": sorted(completed),
        "excluded_symbols": [
            str(item.get("symbol", ""))
            for item in results
            if str(item.get("symbol", "")) not in completed
        ],
        "per_symbol_sleeve_allocation": sleeve_allocation,
        "cash_reserved_for_excluded_symbols": (
            float(virtual_capital) - sleeve_allocation * len(completed)
        ),
        "per_symbol_trade_counts": symbol_trade_counts,
        "folds": fold_summaries,
        "equity_curve": equity_curve,
        "risk_diagnostics": risk,
        "statistical_confidence": confidence,
        "interpretation": (
            "This replay uses frozen held-out trades only, within intersections of "
            "same-numbered fold windows. Each symbol compounds only its fixed sleeve "
            "across sequential folds; skipped/failed symbols remain cash. This is "
            "unlevered research accounting, not MT5 margin, stop-risk, fill, financing, "
            "or execution simulation."
        ),
    }
