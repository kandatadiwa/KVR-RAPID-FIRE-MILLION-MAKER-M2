from __future__ import annotations

from math import isfinite
from statistics import fmean
from typing import Any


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
