# isort: skip_file
from __future__ import annotations

from bisect import bisect_right
from datetime import UTC, datetime
from math import isfinite
from statistics import fmean, median
from typing import Any, TypedDict



class _EmaOutcomeDiagnostics(TypedDict):
    journal_snapshot_count: int
    confirmed_reaction_count: int
    evaluated_reaction_horizon_count: int
    incomplete_horizon_count: int
    missing_cost_count: int
    missing_quote_count: int
    missing_history_count: int
    invalid_snapshot_count: int
    overlapping_window_skip_count: int
    skipped_unconfirmed_reaction_count: int
    invalid_history_symbols: list[dict[str, str]]


_CONFIRMED_REACTIONS = {
    "REJECTION_CONFIRMED",
    "PENETRATION_CONFIRMED",
    "RECLAIM_CONFIRMED",
}


def _observed_timestamp(value: Any) -> int:
    if not isinstance(value, str) or not value:
        raise ValueError("EMA observation timestamp must be ISO-8601")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("EMA observation timestamp must include a timezone")
    return int(parsed.astimezone(UTC).timestamp())


def evaluate_ema_reaction_outcomes(
    snapshots: list[dict[str, Any]],
    market_data: dict[str, list[dict[str, Any]]],
    round_trip_cost_bps: dict[str, float],
    *,
    horizons: tuple[int, ...] = (1, 2, 3, 5),
) -> dict[str, Any]:
    """Replay confirmed EMA reactions against strictly future closed M1 candles.

    One latest observation is retained for each symbol/source M1 bar/EMA/reaction
    signature. Forward windows are disjoint for each symbol/EMA/horizon. The
    quote midpoint is an analytical reference, never represented as a broker fill.
    """
    from .intelligence import validate_ohlc_history

    diagnostics: _EmaOutcomeDiagnostics = {
        "journal_snapshot_count": len(snapshots),
        "confirmed_reaction_count": 0,
        "evaluated_reaction_horizon_count": 0,
        "incomplete_horizon_count": 0,
        "missing_cost_count": 0,
        "missing_quote_count": 0,
        "missing_history_count": 0,
        "invalid_snapshot_count": 0,
        "overlapping_window_skip_count": 0,
        "skipped_unconfirmed_reaction_count": 0,
        "invalid_history_symbols": [],
    }
    if not horizons or any(
        not isinstance(value, int) or isinstance(value, bool) or value <= 0
        for value in horizons
    ) or len(set(horizons)) != len(horizons):
        raise ValueError("horizons must contain unique positive integers")
    if tuple(sorted(horizons)) != horizons:
        raise ValueError("horizons must be sorted in ascending order")

    costs: dict[str, float] = {}
    for symbol, value in round_trip_cost_bps.items():
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not isfinite(float(value))
            or float(value) < 0
        ):
            raise ValueError(f"Invalid round-trip cost assumption for {symbol}")
        costs[symbol] = float(value)

    normalized_data: dict[str, tuple[list[int], list[dict[str, Any]]]] = {}
    for symbol, bars in market_data.items():
        error = validate_ohlc_history(bars)
        if error:
            diagnostics["invalid_history_symbols"].append(
                {"symbol": symbol, "error": error}
            )
            continue
        try:
            times = [int(row["time"]) for row in bars]
        except (KeyError, TypeError, ValueError, OverflowError):
            diagnostics["invalid_history_symbols"].append(
                {"symbol": symbol, "error": "INVALID_OR_MISSING_BAR_TIMESTAMP"}
            )
            continue
        if any(value <= 0 for value in times) or any(
            current <= previous for previous, current in zip(times, times[1:], strict=False)
        ):
            diagnostics["invalid_history_symbols"].append(
                {"symbol": symbol, "error": "NON_CHRONOLOGICAL_HISTORY"}
            )
            continue
        normalized_data[symbol] = (times, bars)

    # A journal may contain several evolving states for the same EMA during
    # one source candle. Keep the latest timestamp for each confirmed reaction
    # class, but do not let a later IDLE sample erase a confirmed event.
    latest: dict[tuple[str, int, str, str, str], tuple[int, dict[str, Any], dict[str, Any]]] = {}
    for snapshot in snapshots:
        symbol = str(snapshot.get("symbol") or "")
        try:
            source_time = int(
                snapshot.get("m1_bar_time") or snapshot.get("m1_source_bar_time") or 0
            )
            observed_time = _observed_timestamp(snapshot.get("observed_at"))
        except (TypeError, ValueError, OverflowError):
            diagnostics["invalid_snapshot_count"] += 1
            continue
        if not symbol or source_time <= 0:
            diagnostics["invalid_snapshot_count"] += 1
            continue
        interactions = snapshot.get("ema_interactions")
        if not isinstance(interactions, list):
            # EMAInteractionJournal stores one row per EMA/tick event, whereas
            # ScenarioHypothesisJournal stores one snapshot with an interaction list.
            interactions = [snapshot] if snapshot.get("ema") else []
        if not interactions:
            continue
        for item in interactions:
            if not isinstance(item, dict):
                continue
            state = str(item.get("reaction_state") or "NONE").upper()
            phase = str(item.get("reaction_phase") or "IDLE").upper()
            event = str(item.get("event") or "CLEAR").upper()
            direction = str(item.get("reaction_direction") or "NONE").upper()
            ema_name = str(item.get("ema") or "").upper()
            if state not in _CONFIRMED_REACTIONS or direction not in {"UP", "DOWN"}:
                if (
                    state == "PENDING"
                    or phase in {"WATCHING", "PENETRATED"}
                    or event in {"APPROACH", "TOUCH", "CROSS_UP", "CROSS_DOWN"}
                ):
                    diagnostics["skipped_unconfirmed_reaction_count"] += 1
                continue
            if ema_name not in {"EMA9", "EMA21", "EMA50"}:
                diagnostics["invalid_snapshot_count"] += 1
                continue
            source_key = (symbol, source_time, ema_name, state, direction)
            previous = latest.get(source_key)
            if previous is None or observed_time > previous[0]:
                latest[source_key] = (observed_time, snapshot, item)

    diagnostics["confirmed_reaction_count"] = len(latest)
    if not latest:
        return {
            "status": "NO_CONFIRMED_EMA_REACTIONS",
            "measurement": "DIRECTIONAL_FOLLOW_THROUGH_AFTER_CONFIRMED_EMA_REACTION",
            "entry_reference": "OBSERVED_QUOTE_MIDPOINT_NOT_BROKER_FILL",
            "future_bar_rule": "BAR_OPEN_TIME_STRICTLY_AFTER_OBSERVED_AT",
            "sampling_rule": "NON_OVERLAPPING_WINDOWS_PER_SYMBOL_EMA_AND_HORIZON",
            "horizons_m1_bars": list(horizons),
            "calibration_status": "DESCRIPTIVE_EMA_REACTION_AUDIT_NOT_PROBABILITY_CALIBRATION",
            "metrics": [],
            "observations": [],
            "diagnostics": diagnostics,
            "interpretation": (
                "No confirmed EMA reaction episodes are available. Touches and approaches "
                "without a confirmed rejection, penetration or reclaim are not counted as "
                "directional reactions."
            ),
        }

    grouped: dict[tuple[str, str, str, str, int], list[dict[str, Any]]] = {}
    observations: list[dict[str, Any]] = []
    last_end: dict[tuple[str, str, int], int] = {}

    for (symbol, source_time, ema_name, state, direction), (
        observed_time, snapshot, interaction,
    ) in sorted(latest.items(), key=lambda pair: (
        pair[0][0], pair[1][0], pair[0][1], pair[0][2], pair[0][3], pair[0][4],
    )):
        if symbol not in costs:
            diagnostics["missing_cost_count"] += 1
            continue
        data = normalized_data.get(symbol)
        if data is None:
            diagnostics["missing_history_count"] += 1
            continue
        quote = snapshot.get("quote_mid")
        if quote is None:
            quote = snapshot.get("price_mid")
        if (
            not isinstance(quote, (int, float)) or isinstance(quote, bool)
            or not isfinite(float(quote)) or float(quote) <= 0
        ):
            diagnostics["missing_quote_count"] += 1
            continue
        times, bars = data
        start = bisect_right(times, observed_time)
        if start >= len(bars):
            diagnostics["incomplete_horizon_count"] += len(horizons)
            continue
        entry = float(quote)
        sign = 1.0 if direction == "UP" else -1.0
        cost = costs[symbol]
        for horizon in horizons:
            window = bars[start:start + horizon]
            if len(window) < horizon:
                diagnostics["incomplete_horizon_count"] += 1
                continue
            sample_key = (symbol, ema_name, horizon)
            previous_end = last_end.get(sample_key, -1)
            if start < previous_end:
                diagnostics["overlapping_window_skip_count"] += 1
                continue
            last_end[sample_key] = start + horizon

            exit_price = float(window[-1]["close"])
            high = max(float(row["high"]) for row in window)
            low = min(float(row["low"]) for row in window)
            gross = sign * (exit_price - entry) / entry * 10_000.0
            mfe = (
                max(0.0, (high - entry) / entry * 10_000.0)
                if direction == "UP"
                else max(0.0, (entry - low) / entry * 10_000.0)
            )
            mae = (
                max(0.0, (entry - low) / entry * 10_000.0)
                if direction == "UP"
                else max(0.0, (high - entry) / entry * 10_000.0)
            )
            net = gross - cost
            label = (
                "POSITIVE_NET_FOLLOW_THROUGH" if net > 0
                else "NEGATIVE_NET_FOLLOW_THROUGH" if net < 0
                else "FLAT_AFTER_COSTS"
            )
            row = {
                "observed_at": snapshot.get("observed_at"),
                "symbol": symbol,
                "m1_source_bar_time": source_time,
                "ema": ema_name,
                "event": interaction.get("event"),
                "reaction_state": state,
                "reaction_direction": direction,
                "origin_side": interaction.get("origin_side"),
                "touch_count": interaction.get("touch_count"),
                "distance_atr": interaction.get("distance_atr"),
                "horizon_m1_bars": horizon,
                "quote_midpoint_reference": entry,
                "future_window_start_time": int(window[0]["time"]),
                "future_window_end_time": int(window[-1]["time"]),
                "exit_close_price": exit_price,
                "gross_directional_return_bps": gross,
                "round_trip_cost_assumption_bps": cost,
                "net_directional_return_bps": net,
                "favourable_excursion_bps": mfe,
                "adverse_excursion_bps": mae,
                "outcome_label": label,
                "sampling_rule": "NON_OVERLAPPING_WINDOWS_PER_SYMBOL_EMA_AND_HORIZON",
            }
            observations.append(row)
            group_key = (symbol, ema_name, state, direction, horizon)
            grouped.setdefault(group_key, []).append(row)
            diagnostics["evaluated_reaction_horizon_count"] += 1

    metrics: list[dict[str, Any]] = []
    for (symbol, ema_name, state, direction, horizon), rows in sorted(grouped.items()):
        net_values = [float(row["net_directional_return_bps"]) for row in rows]
        gross_values = [float(row["gross_directional_return_bps"]) for row in rows]
        metrics.append({
            "symbol": symbol,
            "ema": ema_name,
            "reaction_state": state,
            "reaction_direction": direction,
            "horizon_m1_bars": horizon,
            "observation_count": len(rows),
            "positive_net_follow_through_count": sum(value > 0 for value in net_values),
            "negative_net_follow_through_count": sum(value < 0 for value in net_values),
            "flat_after_costs_count": sum(value == 0 for value in net_values),
            "positive_net_follow_through_rate": (
                sum(value > 0 for value in net_values) / len(net_values)
            ),
            "mean_gross_directional_return_bps": fmean(gross_values),
            "mean_net_directional_return_bps": fmean(net_values),
            "median_net_directional_return_bps": median(net_values),
            "mean_favourable_excursion_bps": fmean(
                float(row["favourable_excursion_bps"]) for row in rows
            ),
            "mean_adverse_excursion_bps": fmean(
                float(row["adverse_excursion_bps"]) for row in rows
            ),
            "round_trip_cost_assumption_bps": costs[symbol],
        })

    return {
        "status": "COMPLETED" if metrics else "INSUFFICIENT_FUTURE_DATA",
        "measurement": "DIRECTIONAL_FOLLOW_THROUGH_AFTER_CONFIRMED_EMA_REACTION",
        "entry_reference": "OBSERVED_QUOTE_MIDPOINT_NOT_BROKER_FILL",
        "future_bar_rule": "BAR_OPEN_TIME_STRICTLY_AFTER_OBSERVED_AT",
        "sampling_rule": "NON_OVERLAPPING_WINDOWS_PER_SYMBOL_EMA_AND_HORIZON",
        "horizons_m1_bars": list(horizons),
        "calibration_status": "DESCRIPTIVE_EMA_REACTION_AUDIT_NOT_PROBABILITY_CALIBRATION",
        "metrics": metrics,
        "observations": observations,
        "diagnostics": diagnostics,
        "interpretation": (
            "Results measure directional follow-through after confirmed quote-sampled EMA "
            "reactions using a captured midpoint, not executable broker fills or realized "
            "position P/L. The forming M1 candle is excluded. Forward windows are disjoint "
            "per symbol/EMA/horizon, but observations across different EMAs and horizons "
            "remain dependent. Explicit costs are assumptions, not verified fills. No "
            "touch/reaction statistic is a calibrated probability or proof of trading edge."
        ),
    }
