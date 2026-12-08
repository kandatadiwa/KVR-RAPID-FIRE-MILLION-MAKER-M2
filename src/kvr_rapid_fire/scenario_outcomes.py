from __future__ import annotations

from bisect import bisect_right
from datetime import UTC, datetime
from math import isfinite
from statistics import fmean, median
from typing import Any, TypedDict

from kvr_rapid_fire.intelligence import validate_ohlc_history


class _OutcomeAggregate(TypedDict):
    net: list[float]
    gross: list[float]
    mfe: list[float]
    mae: list[float]
    positive: int
    negative: int
    flat: int
    count: int


def _timestamp(value: Any) -> int:
    if not isinstance(value, str) or not value:
        raise ValueError("Scenario observed_at must be an ISO-8601 timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Scenario observed_at must include a timezone")
    return int(parsed.astimezone(UTC).timestamp())


def evaluate_scenario_outcomes(
    snapshots: list[dict[str, Any]],
    market_data: dict[str, list[dict[str, Any]]],
    round_trip_cost_bps: dict[str, float],
    *,
    horizons: tuple[int, ...] = (3, 5, 10),
) -> dict[str, Any]:
    """Replay directional scenario hypotheses against strictly future closed M1 bars.

    The evaluator uses the latest journal snapshot per symbol/M1 source bar. It
    starts with the captured quote midpoint and excludes any candle that opened
    at or before the snapshot timestamp. Results are descriptive directional
    follow-through observations, not broker fills or calibrated probabilities.
    """
    if not snapshots:
        return {
            "status": "NO_SCENARIO_SNAPSHOTS",
            "measurement": "DIRECTIONAL_FOLLOW_THROUGH_ON_STRICTLY_FUTURE_CLOSED_M1_BARS",
            "entry_reference": "OBSERVED_QUOTE_MIDPOINT",
            "future_bar_rule": "BAR_OPEN_TIME_STRICTLY_AFTER_OBSERVED_AT",
            "snapshot_selection": "LATEST_OBSERVATION_PER_SYMBOL_AND_M1_SOURCE_BAR",
            "sampling_rule": "NON_OVERLAPPING_FUTURE_M1_WINDOWS_PER_SYMBOL_AND_HORIZON",
            "cost_method": "EXPLICIT_PER_SYMBOL_ROUND_TRIP_BPS",
            "horizons_m1_bars": list(horizons),
            "calibration_status": "DESCRIPTIVE_OUTCOME_AUDIT_NOT_PROBABILITY_CALIBRATION",
            "metrics": [],
            "observations": [],
            "diagnostics": {
                "journal_snapshot_count": 0,
                "unique_source_bar_count": 0,
                "evaluated_hypothesis_count": 0,
                "incomplete_hypothesis_count": 0,
                "missing_cost_count": 0,
                "missing_quote_count": 0,
                "no_future_history_count": 0,
                "skipped_non_directional_count": 0,
                "overlapping_snapshot_horizon_skip_count": 0,
                "invalid_snapshot_count": 0,
                "outcome_observation_row_count": 0,
                "invalid_history_symbols": [],
            },
            "interpretation": (
                "No scenario hypotheses have been journaled yet. This replay is a "
                "descriptive outcome audit, not a broker fill simulation or calibrated "
                "probability report."
            ),
        }
    if not horizons or any(
        not isinstance(item, int) or isinstance(item, bool) or item <= 0
        for item in horizons
    ) or len(set(horizons)) != len(horizons):
        raise ValueError("horizons must contain unique positive integers")
    if tuple(sorted(horizons)) != horizons:
        raise ValueError("horizons must be sorted in ascending order")

    normalized_costs: dict[str, float] = {}
    for symbol, cost in round_trip_cost_bps.items():
        if (
            not isinstance(cost, (int, float))
            or isinstance(cost, bool)
            or not isfinite(float(cost))
            or float(cost) < 0
        ):
            raise ValueError(f"Invalid round-trip cost assumption for {symbol}")
        normalized_costs[symbol] = float(cost)

    normalized_data: dict[str, tuple[list[int], list[dict[str, Any]]]] = {}
    invalid_history_symbols: list[dict[str, str]] = []
    for symbol, bars in market_data.items():
        error = validate_ohlc_history(bars)
        if error:
            invalid_history_symbols.append({"symbol": symbol, "error": error})
            continue
        try:
            times = [int(row["time"]) for row in bars]
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid_history_symbols.append({
                "symbol": symbol,
                "error": "INVALID_OR_MISSING_BAR_TIMESTAMP",
            })
            continue
        if any(value <= 0 for value in times) or any(
            current <= previous for previous, current in zip(times, times[1:], strict=False)
        ):
            invalid_history_symbols.append({
                "symbol": symbol,
                "error": "NON_CHRONOLOGICAL_HISTORY",
            })
            continue
        normalized_data[symbol] = (times, bars)

    # Several scenario/EMA reaction updates may occur inside one M1 source bar.
    # Keep the latest timestamped view for that source bar in the replay sample.
    latest_by_source: dict[tuple[str, int], tuple[int, dict[str, Any]]] = {}
    invalid_snapshots = 0
    for snapshot in snapshots:
        symbol = str(snapshot.get("symbol") or "")
        try:
            source_bar = int(snapshot.get("m1_bar_time") or 0)
            observed_time = _timestamp(snapshot.get("observed_at"))
        except (TypeError, ValueError, OverflowError):
            invalid_snapshots += 1
            continue
        if not symbol or source_bar <= 0:
            invalid_snapshots += 1
            continue
        key = (symbol, source_bar)
        previous = latest_by_source.get(key)
        if previous is None or observed_time > previous[0]:
            latest_by_source[key] = (observed_time, snapshot)

    grouped: dict[tuple[str, str, str, int], _OutcomeAggregate] = {}
    observation_rows: list[dict[str, Any]] = []
    evaluated_count = 0
    incomplete_count = 0
    missing_cost_count = 0
    missing_quote_count = 0
    no_future_history_count = 0
    skipped_non_directional_count = 0
    overlap_skipped_count = 0
    last_accepted_end_by_symbol_horizon: dict[tuple[str, int], int] = {}

    # Process observations chronologically for stable, non-overlapping sampling.
    ordered_snapshots = sorted(
        latest_by_source.items(),
        key=lambda item: (item[0][0], item[1][0], item[0][1]),
    )
    for (symbol, _), (observed_time, snapshot) in ordered_snapshots:
        if symbol not in normalized_costs:
            missing_cost_count += 1
            continue
        data = normalized_data.get(symbol)
        if data is None:
            no_future_history_count += 1
            continue
        quote_mid = snapshot.get("quote_mid")
        if (
            not isinstance(quote_mid, (int, float))
            or isinstance(quote_mid, bool)
            or not isfinite(float(quote_mid))
            or float(quote_mid) <= 0
        ):
            missing_quote_count += 1
            continue
        times, bars = data
        # Strictly later bar-open timestamps exclude a candle already forming
        # when this market hypothesis was recorded.
        start_index = bisect_right(times, observed_time)
        analysis = snapshot.get("scenario_analysis")
        if not isinstance(analysis, dict):
            invalid_snapshots += 1
            continue
        scenarios = analysis.get("scenarios", [])
        if not isinstance(scenarios, list):
            invalid_snapshots += 1
            continue
        directional_scenarios: list[tuple[dict[str, Any], str]] = []
        for scenario in scenarios:
            if not isinstance(scenario, dict):
                continue
            direction = str(scenario.get("direction") or "NEUTRAL").upper()
            if direction not in {"BULLISH", "BEARISH"}:
                skipped_non_directional_count += 1
                continue
            directional_scenarios.append((scenario, direction))
        if not directional_scenarios:
            continue

        # Competing scenario alternatives from one observation share one
        # forward window. Subsequent observations for this symbol/horizon are
        # accepted only when their future M1 window does not overlap it.
        accepted_windows: dict[int, list[dict[str, Any]]] = {}
        for horizon in horizons:
            window = bars[start_index:start_index + horizon]
            if len(window) < horizon:
                incomplete_count += len(directional_scenarios)
                continue
            sample_key = (symbol, horizon)
            previous_end = last_accepted_end_by_symbol_horizon.get(sample_key, -1)
            if start_index < previous_end:
                overlap_skipped_count += 1
                continue
            accepted_windows[horizon] = window
            last_accepted_end_by_symbol_horizon[sample_key] = start_index + horizon

        entry = float(quote_mid)
        cost = normalized_costs[symbol]
        for scenario, direction in directional_scenarios:
            scenario_name = str(scenario.get("scenario") or "UNKNOWN")
            scenario_status = str(scenario.get("status") or "UNKNOWN")
            sign = 1.0 if direction == "BULLISH" else -1.0
            for horizon, window in accepted_windows.items():
                exit_price = float(window[-1]["close"])
                maximum_high = max(float(row["high"]) for row in window)
                minimum_low = min(float(row["low"]) for row in window)
                gross_bps = sign * (exit_price - entry) / entry * 10000.0
                if direction == "BULLISH":
                    mfe_bps = max(0.0, (maximum_high - entry) / entry * 10000.0)
                    mae_bps = max(0.0, (entry - minimum_low) / entry * 10000.0)
                else:
                    mfe_bps = max(0.0, (entry - minimum_low) / entry * 10000.0)
                    mae_bps = max(0.0, (maximum_high - entry) / entry * 10000.0)
                net_bps = gross_bps - cost
                outcome_label = (
                    "POSITIVE_NET_FOLLOW_THROUGH" if net_bps > 0
                    else "NEGATIVE_NET_FOLLOW_THROUGH" if net_bps < 0
                    else "FLAT_AFTER_COSTS"
                )
                observation_rows.append({
                    "observed_at": snapshot.get("observed_at"),
                    "symbol": symbol,
                    "m1_source_bar_time": snapshot.get("m1_bar_time"),
                    "m5_source_bar_time": snapshot.get("m5_bar_time"),
                    "m15_source_bar_time": snapshot.get("m15_bar_time"),
                    "m1_close_at_observation": snapshot.get("m1_close"),
                    "scenario": scenario_name,
                    "scenario_status": scenario_status,
                    "direction": direction,
                    "support_points": scenario.get("support_points"),
                    "opposition_points": scenario.get("opposition_points"),
                    "net_evidence_points": scenario.get("net_evidence_points"),
                    "supporting_evidence": scenario.get("supporting_evidence", []),
                    "opposing_evidence": scenario.get("opposing_evidence", []),
                    "next_confirmation": scenario.get("next_confirmation"),
                    "invalidation": scenario.get("invalidation"),
                    "horizon_m1_bars": horizon,
                    "quote_midpoint_reference": entry,
                    "future_window_start_time": int(window[0]["time"]),
                    "future_window_end_time": int(window[-1]["time"]),
                    "future_window_bar_count": len(window),
                    "exit_close_price": exit_price,
                    "gross_directional_return_bps": gross_bps,
                    "round_trip_cost_assumption_bps": cost,
                    "net_directional_return_bps": net_bps,
                    "favourable_excursion_bps": mfe_bps,
                    "adverse_excursion_bps": mae_bps,
                    "outcome_label": outcome_label,
                    "sampling_rule": (
                        "NON_OVERLAPPING_FUTURE_M1_WINDOWS_PER_SYMBOL_AND_HORIZON"
                    ),
                })
                group_key = (symbol, scenario_name, scenario_status, horizon)
                aggregate = grouped.setdefault(group_key, {
                    "net": [],
                    "gross": [],
                    "mfe": [],
                    "mae": [],
                    "positive": 0,
                    "negative": 0,
                    "flat": 0,
                    "count": 0,
                })
                aggregate["net"].append(net_bps)
                aggregate["gross"].append(gross_bps)
                aggregate["mfe"].append(mfe_bps)
                aggregate["mae"].append(mae_bps)
                aggregate["count"] += 1
                if net_bps > 0:
                    aggregate["positive"] += 1
                elif net_bps < 0:
                    aggregate["negative"] += 1
                else:
                    aggregate["flat"] += 1
                evaluated_count += 1

    metrics: list[dict[str, Any]] = []
    for (symbol, scenario, scenario_status, horizon), values in sorted(grouped.items()):
        net = values["net"]
        gross = values["gross"]
        mfe = values["mfe"]
        mae = values["mae"]
        count = values["count"]
        metrics.append({
            "symbol": symbol,
            "scenario": scenario,
            "scenario_status": scenario_status,
            "horizon_m1_bars": horizon,
            "observation_count": count,
            "positive_net_follow_through_count": values["positive"],
            "negative_net_follow_through_count": values["negative"],
            "flat_after_costs_count": values["flat"],
            "positive_net_follow_through_rate": (
                values["positive"] / count if count else None
            ),
            "mean_gross_directional_return_bps": fmean(gross),
            "mean_net_directional_return_bps": fmean(net),
            "median_net_directional_return_bps": median(net),
            "mean_favourable_excursion_bps": fmean(mfe),
            "mean_adverse_excursion_bps": fmean(mae),
            "round_trip_cost_assumption_bps": normalized_costs[symbol],
        })
    return {
        "status": "COMPLETED" if metrics else "INSUFFICIENT_FUTURE_DATA",
        "measurement": "DIRECTIONAL_FOLLOW_THROUGH_ON_STRICTLY_FUTURE_CLOSED_M1_BARS",
        "entry_reference": "OBSERVED_QUOTE_MIDPOINT",
        "future_bar_rule": "BAR_OPEN_TIME_STRICTLY_AFTER_OBSERVED_AT",
        "snapshot_selection": "LATEST_OBSERVATION_PER_SYMBOL_AND_M1_SOURCE_BAR",
        "sampling_rule": "NON_OVERLAPPING_FUTURE_M1_WINDOWS_PER_SYMBOL_AND_HORIZON",
        "cost_method": "EXPLICIT_PER_SYMBOL_ROUND_TRIP_BPS",
        "horizons_m1_bars": list(horizons),
        "calibration_status": "DESCRIPTIVE_OUTCOME_AUDIT_NOT_PROBABILITY_CALIBRATION",
        "metrics": metrics,
        "observations": observation_rows,
        "diagnostics": {
            "journal_snapshot_count": len(snapshots),
            "unique_source_bar_count": len(latest_by_source),
            "evaluated_hypothesis_count": evaluated_count,
            "incomplete_hypothesis_count": incomplete_count,
            "missing_cost_count": missing_cost_count,
            "missing_quote_count": missing_quote_count,
            "no_future_history_count": no_future_history_count,
            "skipped_non_directional_count": skipped_non_directional_count,
            "overlapping_snapshot_horizon_skip_count": overlap_skipped_count,
            "invalid_snapshot_count": invalid_snapshots,
            "outcome_observation_row_count": len(observation_rows),
            "invalid_history_symbols": invalid_history_symbols,
        },
        "interpretation": (
            "This is a descriptive directional follow-through audit, not a broker fill "
            "simulation, live P/L report, calibrated probability, or proof of tradable edge. "
            "The latest observation per symbol/M1 source bar is selected to avoid counting "
            "every intrabar scenario update as an independent observation. For each "
            "symbol and horizon, accepted forward M1 windows are disjoint; competing "
            "scenario alternatives from the same snapshot share that one window. Outcomes "
            "exclude candles that were already forming at observation time. Costs are "
            "user-supplied assumptions and must include all relevant trading costs."
        ),
    }
