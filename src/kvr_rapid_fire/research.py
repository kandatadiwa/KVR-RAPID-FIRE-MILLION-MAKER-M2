from __future__ import annotations

from math import isfinite
from statistics import fmean
from typing import Any


def build_forward_return_records(
    bars: list[dict[str, Any]],
    signals: dict[int, str],
    *,
    horizon_bars: int,
) -> list[dict[str, Any]]:
    """Build directional labels from completed M1 OHLC bars.

    Signals are keyed by the bar's timestamp and must be BUY, SELL, or NEUTRAL.
    A label uses the close exactly horizon_bars later. BUY returns are
    future_close / entry_close - 1; SELL returns are entry_close / future_close - 1.
    Neutral or absent signals and observations without a complete future horizon
    are omitted. These are future-dependent research labels, never live features.
    Returns exclude spread, commission, slippage, financing, and position sizing.
    """
    if not isinstance(horizon_bars, int) or isinstance(horizon_bars, bool) or horizon_bars <= 0:
        raise ValueError("horizon_bars must be a positive integer")

    normalized: list[tuple[int, float]] = []
    previous_time: int | None = None
    for bar in bars:
        try:
            timestamp = int(bar["time"])
            close = float(bar["close"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                "every bar must contain an integer-like time and numeric close"
            ) from exc
        if timestamp <= 0 or (previous_time is not None and timestamp <= previous_time):
            raise ValueError("bars must have strictly increasing positive timestamps")
        if not isfinite(close) or close <= 0:
            raise ValueError("bar closes must be finite and positive")
        normalized.append((timestamp, close))
        previous_time = timestamp

    allowed_signals = {"BUY", "SELL", "NEUTRAL"}
    for timestamp, signal in signals.items():
        if signal not in allowed_signals:
            raise ValueError(f"unsupported signal at {timestamp}: {signal!r}")

    records: list[dict[str, Any]] = []
    for index, (timestamp, entry_close) in enumerate(normalized):
        signal = signals.get(timestamp, "NEUTRAL")
        if signal == "NEUTRAL":
            continue
        future_index = index + horizon_bars
        if future_index >= len(normalized):
            continue
        label_end_time, future_close = normalized[future_index]
        forward_return = (
            future_close / entry_close - 1.0
            if signal == "BUY"
            else entry_close / future_close - 1.0
        )
        records.append({
            "time": timestamp,
            "signal": signal,
            "forward_return": forward_return,
            "label_end_time": label_end_time,
            "horizon_bars": horizon_bars,
        })
    return records


def chronological_partition(
    records: list[dict[str, Any]],
    *,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
    embargo_bars: int = 1,
) -> dict[str, list[dict[str, Any]]]:
    """Split time-ordered observations with an embargo between each partition.

    Records need strictly increasing positive timestamps and forward_return labels.
    The caller must ensure each label uses only data after its timestamp.
    Set embargo_bars to at least the maximum forward-label horizon to reduce
    overlapping-label leakage across partition boundaries.
    """
    if not 0.0 < train_fraction < 1.0:
        raise ValueError("train_fraction must be between 0 and 1")
    if not 0.0 < validation_fraction < 1.0:
        raise ValueError("validation_fraction must be between 0 and 1")
    if train_fraction + validation_fraction >= 1.0:
        raise ValueError("train and validation fractions must leave a test partition")
    if embargo_bars < 0:
        raise ValueError("embargo_bars cannot be negative")
    if len(records) < 10:
        raise ValueError("at least 10 records are required for chronological splitting")

    previous_time: int | None = None
    normalized: list[dict[str, Any]] = []
    for record in records:
        try:
            timestamp = int(record["time"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("every record must contain an integer-like time") from exc
        if timestamp <= 0 or (previous_time is not None and timestamp <= previous_time):
            raise ValueError("records must have strictly increasing positive timestamps")
        try:
            forward_return = float(record["forward_return"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("every record must contain a numeric forward_return") from exc
        if not isfinite(forward_return):
            raise ValueError("forward_return values must be finite")
        normalized.append({**record, "time": timestamp, "forward_return": forward_return})
        previous_time = timestamp

    train_end = int(len(normalized) * train_fraction)
    validation_end = int(len(normalized) * (train_fraction + validation_fraction))
    validation_start = train_end + embargo_bars
    test_start = validation_end + embargo_bars
    train = normalized[:train_end]
    validation = normalized[validation_start:validation_end]
    test = normalized[test_start:]
    if not train or not validation or not test:
        raise ValueError("not enough records after applying split fractions and embargo")

    # When labels expose their actual future endpoint, enforce a true time boundary.
    # An embargo measured in sparse signal records alone cannot guarantee this.
    if "label_end_time" in normalized[0]:
        for record in normalized:
            try:
                label_end_time = int(record["label_end_time"])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("label_end_time must be an integer-like timestamp") from exc
            if label_end_time < int(record["time"]):
                raise ValueError("label_end_time cannot precede its observation time")
            record["label_end_time"] = label_end_time
        if any(record["label_end_time"] >= validation[0]["time"] for record in train):
            raise ValueError(
                "training labels overlap the validation time boundary; increase embargo"
            )
        if any(record["label_end_time"] >= test[0]["time"] for record in validation):
            raise ValueError(
                "validation labels overlap the test time boundary; increase embargo"
            )
    return {"train": train, "validation": validation, "test": test}


def summarize_forward_returns(records: list[dict[str, Any]]) -> dict[str, float | int | None]:
    """Summarize raw forward returns; costs, slippage, and sizing are not inferred."""
    if not records:
        raise ValueError("at least one out-of-sample return is required")
    returns = [float(record["forward_return"]) for record in records]
    if any(not isfinite(value) for value in returns):
        raise ValueError("forward returns must be finite")

    gains = sum(value for value in returns if value > 0)
    losses = abs(sum(value for value in returns if value < 0))
    equity = 1.0
    peak = equity
    max_drawdown = 0.0
    for value in returns:
        equity *= 1.0 + value
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)

    return {
        "sample_count": len(returns),
        "mean_forward_return": fmean(returns),
        "win_rate": sum(value > 0 for value in returns) / len(returns),
        "profit_factor": gains / losses if losses > 0 else None,
        "max_drawdown": max_drawdown,
        "compounded_return": equity - 1.0,
    }


def evaluate_out_of_sample(
    records: list[dict[str, Any]],
    *,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
    embargo_bars: int = 1,
) -> dict[str, Any]:
    """Partition observations and report performance metrics on test data only."""
    partitions = chronological_partition(
        records,
        train_fraction=train_fraction,
        validation_fraction=validation_fraction,
        embargo_bars=embargo_bars,
    )
    return {
        "method": "CHRONOLOGICAL_TRAIN_VALIDATION_TEST",
        "train_count": len(partitions["train"]),
        "validation_count": len(partitions["validation"]),
        "test_count": len(partitions["test"]),
        "embargo_bars": embargo_bars,
        "test_metrics": summarize_forward_returns(partitions["test"]),
        "interpretation": (
            "Raw forward-return statistics only; not net of spread, commission, "
            "slippage, financing, or position sizing."
        ),
    }


def apply_transaction_costs(
    records: list[dict[str, Any]],
    *,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
) -> list[dict[str, Any]]:
    """Apply explicit, approximate round-trip costs to raw directional returns.

    All cost inputs are basis points of traded notional. Spread and commission
    are supplied as round-trip totals; slippage is charged once per side.
    The estimate subtracts costs from the raw fractional return. It is a
    transparent research approximation, not broker-specific fill simulation.
    """
    costs = {
        "spread_bps_round_trip": spread_bps_round_trip,
        "commission_bps_round_trip": commission_bps_round_trip,
        "slippage_bps_per_side": slippage_bps_per_side,
    }
    for name, value in costs.items():
        if not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
            raise ValueError(f"{name} must be a finite non-negative number")

    total_cost_bps = (
        spread_bps_round_trip
        + commission_bps_round_trip
        + 2.0 * slippage_bps_per_side
    )
    cost_return = total_cost_bps / 10_000.0
    adjusted: list[dict[str, Any]] = []
    for record in records:
        try:
            gross_return = float(record["forward_return"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("every record must contain a numeric forward_return") from exc
        if not isfinite(gross_return):
            raise ValueError("forward_return values must be finite")
        adjusted.append({
            **record,
            "gross_forward_return": gross_return,
            "estimated_cost_return": cost_return,
            "net_forward_return": gross_return - cost_return,
            "cost_assumptions_bps": {
                **costs,
                "total_round_trip_bps": total_cost_bps,
            },
        })
    return adjusted


def evaluate_cost_adjusted_out_of_sample(
    records: list[dict[str, Any]],
    *,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
    embargo_bars: int = 1,
) -> dict[str, Any]:
    """Report gross and explicitly cost-adjusted metrics on test data only."""
    partitions = chronological_partition(
        records,
        train_fraction=train_fraction,
        validation_fraction=validation_fraction,
        embargo_bars=embargo_bars,
    )
    adjusted_test = apply_transaction_costs(
        partitions["test"],
        spread_bps_round_trip=spread_bps_round_trip,
        commission_bps_round_trip=commission_bps_round_trip,
        slippage_bps_per_side=slippage_bps_per_side,
    )
    net_records = [
        {"forward_return": record["net_forward_return"]}
        for record in adjusted_test
    ]
    return {
        "method": "COST_ADJUSTED_CHRONOLOGICAL_OUT_OF_SAMPLE",
        "train_count": len(partitions["train"]),
        "validation_count": len(partitions["validation"]),
        "test_count": len(adjusted_test),
        "embargo_bars": embargo_bars,
        "cost_assumptions_bps": adjusted_test[0]["cost_assumptions_bps"]
        if adjusted_test else {},
        "gross_test_metrics": summarize_forward_returns(partitions["test"]),
        "net_test_metrics": summarize_forward_returns(net_records),
        "interpretation": (
            "Net metrics subtract the explicitly supplied approximate round-trip "
            "spread, commission, and two-sided slippage assumptions. They do not "
            "model broker fills, variable spreads, financing, swaps, market impact, "
            "latency, or position sizing."
        ),
    }


def audit_ohlc_history(
    bars: list[dict[str, Any]],
    *,
    expected_interval_seconds: int = 60,
    gap_threshold_seconds: int = 90,
) -> dict[str, Any]:
    """Describe historical OHLC integrity without assuming a market calendar.

    Time gaps are reported as observations, not automatically classified as
    missing candles: weekends, sessions, holidays, and broker pauses may explain them.
    """
    if expected_interval_seconds <= 0 or gap_threshold_seconds <= 0:
        raise ValueError("interval and gap thresholds must be positive")

    timestamps: list[int] = []
    invalid_ohlc = 0
    duplicate_timestamps = 0
    out_of_order_timestamps = 0
    previous_time: int | None = None
    gaps: list[dict[str, int]] = []

    for bar in bars:
        try:
            timestamp = int(bar["time"])
        except (KeyError, TypeError, ValueError, OverflowError):
            out_of_order_timestamps += 1
            continue

        try:
            values = {key: float(bar[key]) for key in ("open", "high", "low", "close")}
        except (KeyError, TypeError, ValueError):
            invalid_ohlc += 1
            values = {}
        if values and (
            any(not isfinite(value) or value <= 0 for value in values.values())
            or values["high"] < values["low"]
            or values["high"] < max(values["open"], values["close"])
            or values["low"] > min(values["open"], values["close"])
        ):
            invalid_ohlc += 1

        if timestamp <= 0:
            out_of_order_timestamps += 1
            continue
        if previous_time is not None:
            delta = timestamp - previous_time
            if delta == 0:
                duplicate_timestamps += 1
            elif delta < 0:
                out_of_order_timestamps += 1
            elif delta > gap_threshold_seconds:
                gaps.append({
                    "from_time": previous_time,
                    "to_time": timestamp,
                    "elapsed_seconds": delta,
                    "intervals_elapsed": max(1, round(delta / expected_interval_seconds)),
                })
        timestamps.append(timestamp)
        previous_time = timestamp

    return {
        "bar_count": len(bars),
        "timestamped_bar_count": len(timestamps),
        "invalid_ohlc_count": invalid_ohlc,
        "duplicate_timestamp_count": duplicate_timestamps,
        "out_of_order_timestamp_count": out_of_order_timestamps,
        "gap_count": len(gaps),
        "max_gap_seconds": max((gap["elapsed_seconds"] for gap in gaps), default=0),
        "gaps": gaps,
        "calendar_adjustment_applied": False,
        "interpretation": (
            "Gaps are elapsed-time observations only. Market sessions, weekends, "
            "holidays, and broker outages are not inferred."
        ),
    }


def walk_forward_splits(
    records: list[dict[str, Any]],
    *,
    initial_train_fraction: float = 0.50,
    test_fraction: float = 0.10,
    step_fraction: float = 0.10,
    embargo_bars: int = 1,
) -> list[dict[str, list[dict[str, Any]]]]:
    """Create expanding-window train/test folds in chronological order."""
    if not 0.0 < initial_train_fraction < 1.0:
        raise ValueError("initial_train_fraction must be between 0 and 1")
    if not 0.0 < test_fraction < 1.0 or not 0.0 < step_fraction < 1.0:
        raise ValueError("test_fraction and step_fraction must be between 0 and 1")
    if embargo_bars < 0:
        raise ValueError("embargo_bars cannot be negative")

    validated = chronological_partition(
        records, train_fraction=0.6, validation_fraction=0.2, embargo_bars=0
    )
    ordered = validated["train"] + validated["validation"] + validated["test"]
    count = len(ordered)
    initial_train = int(count * initial_train_fraction)
    test_size = max(1, int(count * test_fraction))
    step_size = max(1, int(count * step_fraction))
    folds: list[dict[str, list[dict[str, Any]]]] = []
    train_end = initial_train

    while train_end + embargo_bars + test_size <= count:
        test_start = train_end + embargo_bars
        test_end = test_start + test_size
        folds.append({
            "train": ordered[:train_end],
            "test": ordered[test_start:test_end],
        })
        train_end += step_size

    if not folds:
        raise ValueError("not enough records to create a walk-forward test fold")
    return folds


def evaluate_walk_forward(
    records: list[dict[str, Any]],
    *,
    initial_train_fraction: float = 0.50,
    test_fraction: float = 0.10,
    step_fraction: float = 0.10,
    embargo_bars: int = 1,
) -> dict[str, Any]:
    """Evaluate each chronological test fold independently; no fold is pooled into training."""
    folds = walk_forward_splits(
        records,
        initial_train_fraction=initial_train_fraction,
        test_fraction=test_fraction,
        step_fraction=step_fraction,
        embargo_bars=embargo_bars,
    )
    results = [
        {
            "fold": index + 1,
            "train_count": len(fold["train"]),
            "test_count": len(fold["test"]),
            "test_start": fold["test"][0]["time"],
            "test_end": fold["test"][-1]["time"],
            "metrics": summarize_forward_returns(fold["test"]),
        }
        for index, fold in enumerate(folds)
    ]
    return {
        "method": "EXPANDING_WINDOW_WALK_FORWARD",
        "fold_count": len(results),
        "embargo_bars": embargo_bars,
        "folds": results,
        "interpretation": (
            "Each fold is evaluated on a later, non-training interval. Results are raw "
            "forward returns and exclude transaction costs and position sizing."
        ),
    }
