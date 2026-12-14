from __future__ import annotations

from math import exp, isfinite, log
from statistics import fmean, pstdev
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


def _ema_series(values: list[float], period: int) -> list[float]:
    if period < 1:
        raise ValueError("EMA periods must be positive integers")
    alpha = 2.0 / (period + 1.0)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1.0 - alpha) * result[-1])
    return result


def evaluate_ema_parameter_stability(
    bars: list[dict[str, Any]],
    parameter_sets: list[dict[str, int]],
    *,
    horizon_bars: int,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
    train_fraction: float = 0.60,
    validation_fraction: float = 0.20,
    embargo_bars: int = 1,
    min_test_samples: int = 10,
) -> dict[str, Any]:
    """Compare EMA trend-alignment configurations on one shared chronological test window.

    Signals use only the current completed bar and EMA values calculated through
    that bar. Labels use future closes. The global bar timeline defines split
    boundaries so sparse configurations cannot receive different test periods.
    """
    if not parameter_sets:
        raise ValueError("at least one EMA parameter set is required")
    if not 0.0 < train_fraction < 1.0 or not 0.0 < validation_fraction < 1.0:
        raise ValueError("train and validation fractions must be between 0 and 1")
    if train_fraction + validation_fraction >= 1.0:
        raise ValueError("train and validation fractions must leave a test partition")
    if embargo_bars < 0 or min_test_samples < 1:
        raise ValueError("embargo_bars must be non-negative and min_test_samples positive")

    # Reuse the label builder for strict timestamp and close validation.
    validated_bars = build_forward_return_records(
        bars, {}, horizon_bars=horizon_bars
    )
    del validated_bars
    timestamps = [int(bar["time"]) for bar in bars]
    closes = [float(bar["close"]) for bar in bars]
    train_end = int(len(bars) * train_fraction)
    validation_end = int(len(bars) * (train_fraction + validation_fraction))
    validation_start = train_end + embargo_bars
    test_start = validation_end + embargo_bars
    if (
        train_end < 1
        or validation_start >= validation_end
        or test_start >= len(bars)
    ):
        raise ValueError("not enough bars after applying split fractions and embargo")

    validation_start_time = timestamps[validation_start]
    validation_end_time = timestamps[validation_end - 1]
    test_start_time = timestamps[test_start]
    seen: set[tuple[int, int, int]] = set()
    results: list[dict[str, Any]] = []

    for params in parameter_sets:
        try:
            fast_period = params["fast_period"]
            medium_period = params["medium_period"]
            slow_period = params["slow_period"]
        except (KeyError, TypeError) as exc:
            raise ValueError(
                "each parameter set needs fast_period, medium_period, and slow_period"
            ) from exc
        periods = (fast_period, medium_period, slow_period)
        if any(not isinstance(period, int) or isinstance(period, bool) or period < 2
               for period in periods):
            raise ValueError("EMA periods must be integers of at least 2")
        if not fast_period < medium_period < slow_period:
            raise ValueError("EMA periods must satisfy fast < medium < slow")
        if periods in seen:
            raise ValueError("duplicate EMA parameter sets are not allowed")
        seen.add(periods)

        fast_values = _ema_series(closes, fast_period)
        medium_values = _ema_series(closes, medium_period)
        slow_values = _ema_series(closes, slow_period)
        signals: dict[int, str] = {}
        for index, timestamp in enumerate(timestamps):
            if index + 1 < slow_period:
                continue
            if (
                fast_values[index] > medium_values[index] > slow_values[index]
                and closes[index] > fast_values[index]
            ):
                signals[timestamp] = "BUY"
            elif (
                fast_values[index] < medium_values[index] < slow_values[index]
                and closes[index] < fast_values[index]
            ):
                signals[timestamp] = "SELL"

        labels = build_forward_return_records(
            bars, signals, horizon_bars=horizon_bars
        )
        train_count = sum(
            record["time"] <= timestamps[train_end - 1]
            and record["label_end_time"] < validation_start_time
            for record in labels
        )
        validation_count = sum(
            validation_start_time <= record["time"] <= validation_end_time
            and record["label_end_time"] < test_start_time
            for record in labels
        )
        test_labels = [
            record for record in labels if record["time"] >= test_start_time
        ]
        adjusted = apply_transaction_costs(
            test_labels,
            spread_bps_round_trip=spread_bps_round_trip,
            commission_bps_round_trip=commission_bps_round_trip,
            slippage_bps_per_side=slippage_bps_per_side,
        )
        net_records = [
            {"forward_return": record["net_forward_return"]}
            for record in adjusted
        ]
        sufficient = len(net_records) >= min_test_samples
        results.append({
            "parameters": {
                "fast_period": fast_period,
                "medium_period": medium_period,
                "slow_period": slow_period,
            },
            "train_signal_count": train_count,
            "validation_signal_count": validation_count,
            "test_signal_count": len(test_labels),
            "sufficient_test_sample": sufficient,
            "net_test_metrics": (
                summarize_forward_returns(net_records) if net_records else None
            ),
        })

    qualified = [
        item for item in results
        if item["sufficient_test_sample"] and item["net_test_metrics"] is not None
    ]
    positive_count = sum(
        item["net_test_metrics"]["mean_forward_return"] > 0 for item in qualified
    )
    return {
        "method": "EMA_PARAMETER_STABILITY_SHARED_CHRONOLOGICAL_TEST",
        "signal_rule": "EMA fast > medium > slow and close > fast for BUY; inverse for SELL",
        "horizon_bars": horizon_bars,
        "train_end_time": timestamps[train_end - 1],
        "validation_start_time": validation_start_time,
        "validation_end_time": validation_end_time,
        "test_start_time": test_start_time,
        "embargo_bars": embargo_bars,
        "min_test_samples": min_test_samples,
        "cost_assumptions_bps": {
            "spread_bps_round_trip": spread_bps_round_trip,
            "commission_bps_round_trip": commission_bps_round_trip,
            "slippage_bps_per_side": slippage_bps_per_side,
        },
        "configuration_count": len(results),
        "qualified_configuration_count": len(qualified),
        "positive_net_configuration_fraction": (
            positive_count / len(qualified) if qualified else None
        ),
        "configurations": results,
        "interpretation": (
            "All configurations use the same bar-time test window. Only completed-bar "
            "EMA trend-alignment signals are evaluated. Net returns subtract the stated "
            "approximate costs. Configurations below the minimum test sample are not "
            "included in the stability fraction. This is sensitivity analysis, not proof "
            "of profitability or an instruction to select the best-performing parameters."
        ),
    }


def summarize_directional_trade_metrics(
    trades: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Summarize gross and net trade outcomes separately for BUY and SELL."""
    results: dict[str, dict[str, Any]] = {}
    for direction in ("BUY", "SELL"):
        selected = [trade for trade in trades if trade.get("direction") == direction]
        gross = [
            {"forward_return": float(trade["gross_forward_return"])}
            for trade in selected
        ]
        net = [
            {"forward_return": float(trade["net_forward_return"])}
            for trade in selected
        ]
        results[direction] = {
            "trade_count": len(selected),
            "gross_metrics": summarize_forward_returns(gross) if gross else None,
            "net_metrics": summarize_forward_returns(net) if net else None,
        }
    return results


def run_entry_engine_backtest(
    symbol: str,
    bars: list[dict[str, Any]],
    *,
    engine: str,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
    max_holding_bars: int = 30,
    test_start_fraction: float = 0.70,
) -> dict[str, Any]:
    """Backtest actual completed-bar Engine A or C signals with next-open fills.

    Stops/targets are taken from the signal engine's structural levels. Each
    subsequent bar is checked using OHLC; if stop and target are both touched
    in one bar, stop is assumed first (conservative ambiguity handling).
    Remaining positions are closed at the final available close or the
    max-holding close. Costs are explicit approximate notional basis points.
    This is a bar-level research simulation, not broker-fill replication.
    """
    if symbol not in {"XAUUSD", "EURUSD", "GBPUSD"}:
        raise ValueError("entry-engine research is restricted to XAUUSD, EURUSD, and GBPUSD")
    if engine not in {"A", "C"}:
        raise ValueError("only implemented research engines A and C are supported")
    if (
        not isinstance(max_holding_bars, int)
        or isinstance(max_holding_bars, bool)
        or max_holding_bars < 1
    ):
        raise ValueError("max_holding_bars must be a positive integer")
    if not 0.0 < test_start_fraction < 1.0:
        raise ValueError("test_start_fraction must be between 0 and 1")
    quality = audit_ohlc_history(bars)
    if (
        len(bars) < 80
        or quality["invalid_ohlc_count"]
        or quality["duplicate_timestamp_count"]
        or quality["out_of_order_timestamp_count"]
    ):
        raise ValueError("engine backtest requires at least 80 valid, ordered OHLC bars")
    # Import locally to keep the research module independent at import time.
    from kvr_rapid_fire.entry_engines import evaluate_ema_touch_reject, evaluate_lsrc

    evaluator = evaluate_ema_touch_reject if engine == "A" else evaluate_lsrc
    test_start = int(len(bars) * test_start_fraction)
    if test_start >= len(bars) - 2:
        raise ValueError("not enough bars in the requested test window")
    trades: list[dict[str, Any]] = []
    next_signal_index = test_start
    for signal_index in range(test_start, len(bars) - 1):
        if signal_index < next_signal_index:
            continue
        signal = evaluator(symbol, bars[:signal_index + 1])
        if signal.status != "READY" or signal.direction not in {"BUY", "SELL"}:
            continue
        entry_index = signal_index + 1
        entry = float(bars[entry_index]["open"])
        stop = float(signal.stop_loss)
        target = float(signal.take_profit)
        is_buy = signal.direction == "BUY"
        if not all(isfinite(value) and value > 0 for value in (entry, stop, target)):
            continue
        if (is_buy and not stop < entry) or (not is_buy and not stop > entry):
            # The next-open fill would place the protective stop on the wrong
            # side of entry. Reject the invalidated setup; do not create a
            # synthetic zero-loss trade or invert the stop.
            continue
        elif (is_buy and not entry < target) or (not is_buy and not entry > target):
            # The target was already passed before the modeled market entry;
            # do not manufacture a late fill for an invalidated setup.
            continue
        else:
            last_index = min(len(bars) - 1, entry_index + max_holding_bars - 1)
            exit_price = float(bars[last_index]["close"])
            exit_index = last_index
            exit_reason = "MAX_HOLD_OR_DATA_END"
            for index in range(entry_index, last_index + 1):
                bar = bars[index]
                low, high = float(bar["low"]), float(bar["high"])
                stop_hit = low <= stop if is_buy else high >= stop
                target_hit = high >= target if is_buy else low <= target
                if stop_hit:
                    exit_price, exit_index, exit_reason = stop, index, "STOP_LOSS"
                    break
                if target_hit:
                    exit_price, exit_index, exit_reason = target, index, "TAKE_PROFIT"
                    break
        gross_return = (
            exit_price / entry - 1.0
            if is_buy else entry / exit_price - 1.0
        )
        trades.append({
            "symbol": symbol,
            "engine": engine,
            "variant": signal.variant,
            "direction": signal.direction,
            "signal_time": int(bars[signal_index]["time"]),
            "entry_time": int(bars[entry_index]["time"]),
            "exit_time": int(bars[exit_index]["time"]),
            "entry_price": entry,
            "stop_loss": stop,
            "take_profit": target,
            "exit_price": exit_price,
            "exit_reason": exit_reason,
            "gross_forward_return": gross_return,
            "forward_return": gross_return,
        })
        next_signal_index = exit_index + 1

    adjusted = apply_transaction_costs(
        trades,
        spread_bps_round_trip=spread_bps_round_trip,
        commission_bps_round_trip=commission_bps_round_trip,
        slippage_bps_per_side=slippage_bps_per_side,
    )
    net = [{"forward_return": row["net_forward_return"]} for row in adjusted]
    return {
        "method": "ACTUAL_ENTRY_ENGINE_NEXT_BAR_OPEN_OHLC_STOP_TARGET",
        "symbol": symbol,
        "engine": engine,
        "test_start_time": int(bars[test_start]["time"]),
        "trade_count": len(adjusted),
        "cost_assumptions_bps": {
            "spread_bps_round_trip": spread_bps_round_trip,
            "commission_bps_round_trip": commission_bps_round_trip,
            "slippage_bps_per_side": slippage_bps_per_side,
        },
        "net_metrics": summarize_forward_returns(net) if net else None,
        "trades": adjusted,
        "history_quality": quality,
        "interpretation": (
            "Signals are generated from completed bars and filled at the next bar open. "
            "Structural stop/target levels are tested against subsequent OHLC bars; "
            "same-bar stop/target ambiguity is resolved against the strategy. "
            "Costs are approximate explicit bps, not observed broker fills. "
            "No result establishes future profitability or authorizes order routing."
        ),
    }


def run_ema_backtest(
    bars: list[dict[str, Any]],
    *,
    fast_period: int,
    medium_period: int,
    slow_period: int,
    holding_bars: int,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
    test_start_fraction: float = 0.70,
) -> dict[str, Any]:
    """Run a deterministic, read-only EMA backtest on completed OHLC bars.

    A signal is formed at a completed bar close. Entry occurs at the next bar
    open; exit occurs at the close after holding_bars full bars. Trades do not
    overlap. The initial test fraction is used only to warm indicators; only
    signals at or after the test boundary contribute to reported metrics.
    """
    periods = (fast_period, medium_period, slow_period)
    if any(not isinstance(period, int) or isinstance(period, bool) or period < 2
           for period in periods):
        raise ValueError("EMA periods must be integers of at least 2")
    if not fast_period < medium_period < slow_period:
        raise ValueError("EMA periods must satisfy fast < medium < slow")
    if not isinstance(holding_bars, int) or isinstance(holding_bars, bool) or holding_bars < 1:
        raise ValueError("holding_bars must be a positive integer")
    if not 0.0 < test_start_fraction < 1.0:
        raise ValueError("test_start_fraction must be between 0 and 1")

    quality = audit_ohlc_history(bars)
    if (
        not bars
        or quality["invalid_ohlc_count"]
        or quality["duplicate_timestamp_count"]
        or quality["out_of_order_timestamp_count"]
    ):
        raise ValueError("backtest requires non-empty, valid, strictly ordered OHLC history")
    timestamps = [int(bar["time"]) for bar in bars]
    opens = [float(bar["open"]) for bar in bars]
    closes = [float(bar["close"]) for bar in bars]
    if any(not isfinite(value) or value <= 0 for value in opens + closes):
        raise ValueError("backtest open and close prices must be finite and positive")
    test_start_index = int(len(bars) * test_start_fraction)
    if test_start_index < slow_period or test_start_index + holding_bars >= len(bars):
        raise ValueError("not enough bars for EMA warm-up and the requested test period")

    fast_values = _ema_series(closes, fast_period)
    medium_values = _ema_series(closes, medium_period)
    slow_values = _ema_series(closes, slow_period)
    raw_trades: list[dict[str, Any]] = []
    next_available_signal_index = test_start_index

    for signal_index in range(max(slow_period - 1, test_start_index), len(bars) - holding_bars):
        if signal_index < next_available_signal_index:
            continue
        if (
            fast_values[signal_index] > medium_values[signal_index] > slow_values[signal_index]
            and closes[signal_index] > fast_values[signal_index]
        ):
            direction = "BUY"
        elif (
            fast_values[signal_index] < medium_values[signal_index] < slow_values[signal_index]
            and closes[signal_index] < fast_values[signal_index]
        ):
            direction = "SELL"
        else:
            continue

        entry_index = signal_index + 1
        exit_index = entry_index + holding_bars - 1
        if exit_index >= len(bars):
            continue
        entry_price = opens[entry_index]
        exit_price = closes[exit_index]
        gross_return = (
            exit_price / entry_price - 1.0
            if direction == "BUY"
            else entry_price / exit_price - 1.0
        )
        raw_trades.append({
            "signal_time": timestamps[signal_index],
            "entry_time": timestamps[entry_index],
            "exit_time": timestamps[exit_index],
            "direction": direction,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "forward_return": gross_return,
        })
        next_available_signal_index = exit_index

    adjusted = apply_transaction_costs(
        raw_trades,
        spread_bps_round_trip=spread_bps_round_trip,
        commission_bps_round_trip=commission_bps_round_trip,
        slippage_bps_per_side=slippage_bps_per_side,
    )
    net_records = [
        {"forward_return": trade["net_forward_return"]}
        for trade in adjusted
    ]
    return {
        "method": "NEXT_BAR_OPEN_FIXED_HORIZON_NON_OVERLAPPING_EMA_BACKTEST",
        "parameters": {
            "fast_period": fast_period,
            "medium_period": medium_period,
            "slow_period": slow_period,
            "holding_bars": holding_bars,
        },
        "test_start_time": timestamps[test_start_index],
        "trade_count": len(adjusted),
        "cost_assumptions_bps": {
            "spread_bps_round_trip": spread_bps_round_trip,
            "commission_bps_round_trip": commission_bps_round_trip,
            "slippage_bps_per_side": slippage_bps_per_side,
        },
        "gross_metrics": summarize_forward_returns(raw_trades) if raw_trades else None,
        "net_metrics": summarize_forward_returns(net_records) if net_records else None,
        "trades": adjusted,
        "history_quality": quality,
        "interpretation": (
            "Signals use completed bars only; entries occur at the next bar open and "
            "exits at the close after the configured holding period. Trades are "
            "non-overlapping. Net returns subtract stated approximate costs. This "
            "does not model broker fills, bid/ask path, stops, take-profits, financing, "
            "market impact, latency, leverage, or position sizing. Historical results "
            "do not establish future profitability."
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



def build_causal_feature_dataset(
    bars: list[dict[str, Any]],
    *,
    horizon_bars: int = 5,
    min_history_bars: int = 50,
) -> list[dict[str, Any]]:
    """Build causal M1 features and future-return targets from completed OHLC bars.

    Every feature at time t uses bars at or before t only. The target is the
    close-to-close long return from t to t + horizon_bars and is intentionally
    future-dependent. Rows without a complete feature warm-up or target horizon
    are omitted. Targets exclude all trading costs and are not live features.
    """
    if (
        not isinstance(horizon_bars, int)
        or isinstance(horizon_bars, bool)
        or horizon_bars < 1
    ):
        raise ValueError("horizon_bars must be a positive integer")
    if (
        not isinstance(min_history_bars, int)
        or isinstance(min_history_bars, bool)
        or min_history_bars < 50
    ):
        raise ValueError("min_history_bars must be an integer of at least 50")

    normalized: list[dict[str, float | int]] = []
    previous_time: int | None = None
    for bar in bars:
        try:
            timestamp = int(bar["time"])
            open_price = float(bar["open"])
            high = float(bar["high"])
            low = float(bar["low"])
            close = float(bar["close"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                "every bar must contain time, open, high, low, and close values"
            ) from exc
        prices = (open_price, high, low, close)
        if (
            timestamp <= 0
            or (previous_time is not None and timestamp <= previous_time)
            or any(not isfinite(value) or value <= 0 for value in prices)
            or high < max(open_price, close)
            or low > min(open_price, close)
            or high < low
        ):
            raise ValueError("bars must contain valid, strictly ordered OHLC data")
        normalized.append({
            "time": timestamp,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
        })
        previous_time = timestamp

    if len(normalized) < min_history_bars + horizon_bars:
        raise ValueError(
            "not enough bars for the requested feature warm-up and future horizon"
        )

    opens = [float(bar["open"]) for bar in normalized]
    highs = [float(bar["high"]) for bar in normalized]
    lows = [float(bar["low"]) for bar in normalized]
    closes = [float(bar["close"]) for bar in normalized]
    timestamps = [int(bar["time"]) for bar in normalized]
    ema9 = _ema_series(closes, 9)
    ema21 = _ema_series(closes, 21)
    ema50 = _ema_series(closes, 50)

    true_ranges: list[float] = []
    returns: list[float] = [0.0]
    for index in range(len(normalized)):
        previous_close = closes[index - 1] if index else closes[index]
        true_ranges.append(max(
            highs[index] - lows[index],
            abs(highs[index] - previous_close),
            abs(lows[index] - previous_close),
        ))
        if index:
            returns.append(closes[index] / previous_close - 1.0)

    records: list[dict[str, Any]] = []
    final_feature_index = len(normalized) - horizon_bars - 1
    for index in range(min_history_bars - 1, final_feature_index + 1):
        close = closes[index]
        candle_range = highs[index] - lows[index]
        atr14 = fmean(true_ranges[index - 13:index + 1])
        volatility20 = pstdev(returns[index - 19:index + 1])
        if candle_range <= 0 or atr14 <= 0:
            continue

        body_top = max(opens[index], close)
        body_bottom = min(opens[index], close)
        features = {
            "return_1": returns[index],
            "return_5": close / closes[index - 5] - 1.0,
            "return_15": close / closes[index - 15] - 1.0,
            "ema9_distance": close / ema9[index] - 1.0,
            "ema21_distance": close / ema21[index] - 1.0,
            "ema50_distance": close / ema50[index] - 1.0,
            "ema9_21_spread": (ema9[index] - ema21[index]) / close,
            "ema21_50_spread": (ema21[index] - ema50[index]) / close,
            "atr14_fraction": atr14 / close,
            "volatility20": volatility20,
            "candle_body_fraction": (close - opens[index]) / candle_range,
            "upper_wick_fraction": (highs[index] - body_top) / candle_range,
            "lower_wick_fraction": (body_bottom - lows[index]) / candle_range,
            "range_atr": candle_range / atr14,
        }
        if any(not isfinite(value) for value in features.values()):
            raise ValueError("feature calculation produced a non-finite value")

        regime_separation_atr = abs(ema9[index] - ema50[index]) / atr14
        if regime_separation_atr >= 0.8:
            regime = "TRENDING"
        elif regime_separation_atr <= 0.25:
            regime = "RANGING"
        else:
            regime = "TRANSITIONAL"

        future_index = index + horizon_bars
        records.append({
            "time": timestamps[index],
            "label_end_time": timestamps[future_index],
            "horizon_bars": horizon_bars,
            "forward_return": closes[future_index] / close - 1.0,
            "regime": regime,
            "regime_separation_atr": regime_separation_atr,
            "features": features,
        })

    return records



def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + exp(-value))
    exp_value = exp(value)
    return exp_value / (1.0 + exp_value)


def _classification_metrics(
    records: list[dict[str, Any]], probabilities: list[float], baseline_accuracy: float
) -> dict[str, Any]:
    if not records or len(records) != len(probabilities):
        raise ValueError("classification metrics require aligned non-empty records")
    actual = [int(float(record["forward_return"]) > 0.0) for record in records]
    predicted = [int(probability >= 0.5) for probability in probabilities]
    true_positive = sum(a == 1 and p == 1 for a, p in zip(actual, predicted, strict=True))
    true_negative = sum(a == 0 and p == 0 for a, p in zip(actual, predicted, strict=True))
    false_positive = sum(a == 0 and p == 1 for a, p in zip(actual, predicted, strict=True))
    false_negative = sum(a == 1 and p == 0 for a, p in zip(actual, predicted, strict=True))
    positive_count = sum(actual)
    negative_count = len(actual) - positive_count
    sensitivity = true_positive / positive_count if positive_count else None
    specificity = true_negative / negative_count if negative_count else None
    balanced_accuracy = (
        (sensitivity + specificity) / 2.0
        if sensitivity is not None and specificity is not None
        else None
    )
    clipped = [min(max(value, 1e-15), 1.0 - 1e-15) for value in probabilities]
    return {
        "sample_count": len(actual),
        "positive_class_count": positive_count,
        "negative_class_count": negative_count,
        "accuracy": (true_positive + true_negative) / len(actual),
        "majority_class_baseline_accuracy": baseline_accuracy,
        "balanced_accuracy": balanced_accuracy,
        "precision_positive": (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive else None
        ),
        "recall_positive": sensitivity,
        "specificity": specificity,
        "brier_score": fmean(
            (probability - label) ** 2
            for probability, label in zip(probabilities, actual, strict=True)
        ),
        "log_loss": -fmean(
            label * log(probability) + (1 - label) * log(1.0 - probability)
            for probability, label in zip(clipped, actual, strict=True)
        ),
        "confusion_matrix": {
            "true_positive": true_positive,
            "true_negative": true_negative,
            "false_positive": false_positive,
            "false_negative": false_negative,
        },
    }


def _fit_logistic_regression(
    records: list[dict[str, Any]],
    *,
    epochs: int = 120,
    learning_rate: float = 0.15,
    l2: float = 0.01,
) -> dict[str, Any]:
    if len(records) < 20:
        raise ValueError("at least 20 training rows are required")
    feature_names = sorted(records[0]["features"])
    if not feature_names:
        raise ValueError("training rows must contain at least one feature")

    matrix: list[list[float]] = []
    labels: list[float] = []
    for record in records:
        features = record.get("features")
        if not isinstance(features, dict) or set(features) != set(feature_names):
            raise ValueError("all rows must contain the same feature names")
        values = [float(features[name]) for name in feature_names]
        if any(not isfinite(value) for value in values):
            raise ValueError("feature values must be finite")
        target = float(record["forward_return"])
        if not isfinite(target):
            raise ValueError("forward-return labels must be finite")
        matrix.append(values)
        labels.append(1.0 if target > 0.0 else 0.0)

    positive_count = sum(labels)
    negative_count = len(labels) - positive_count
    if positive_count == 0 or negative_count == 0:
        raise ValueError("training data must contain both positive and negative return labels")

    means = [fmean(row[index] for row in matrix) for index in range(len(feature_names))]
    scales = [
        pstdev(row[index] for row in matrix) or 1.0
        for index in range(len(feature_names))
    ]
    standardized = [
        [(value - means[index]) / scales[index] for index, value in enumerate(row)]
        for row in matrix
    ]
    weights = [0.0] * len(feature_names)
    intercept = 0.0
    sample_count = len(standardized)

    for _ in range(epochs):
        gradients = [0.0] * len(feature_names)
        intercept_gradient = 0.0
        for row, label in zip(standardized, labels, strict=True):
            probability = _sigmoid(
                intercept + sum(weight * value for weight, value in zip(weights, row, strict=True))
            )
            error = probability - label
            intercept_gradient += error
            for index, value in enumerate(row):
                gradients[index] += error * value
        intercept -= learning_rate * intercept_gradient / sample_count
        for index in range(len(weights)):
            gradient = gradients[index] / sample_count + l2 * weights[index]
            weights[index] -= learning_rate * gradient

    return {
        "feature_names": feature_names,
        "means": means,
        "scales": scales,
        "weights": weights,
        "intercept": intercept,
        "training_positive_fraction": positive_count / sample_count,
        "epochs": epochs,
        "l2": l2,
    }


def _predict_logistic_probability(
    record: dict[str, Any], model: dict[str, Any]
) -> float:
    features = record.get("features")
    names = model["feature_names"]
    if not isinstance(features, dict) or set(features) != set(names):
        raise ValueError("prediction row feature schema does not match the trained model")
    score = float(model["intercept"])
    for index, name in enumerate(names):
        value = float(features[name])
        if not isfinite(value):
            raise ValueError("prediction features must be finite")
        standardized = (value - model["means"][index]) / model["scales"][index]
        score += model["weights"][index] * standardized
    return _sigmoid(score)


def _non_overlapping_model_trades(
    records: list[dict[str, Any]],
    probabilities: list[float],
    *,
    confidence_threshold: float,
    cost_return: float,
) -> list[dict[str, Any]]:
    trades: list[dict[str, Any]] = []
    next_available_time = 0
    for record, probability in zip(records, probabilities, strict=True):
        timestamp = int(record["time"])
        if timestamp < next_available_time:
            continue
        if probability >= confidence_threshold:
            direction = "BUY"
            gross_return = float(record["forward_return"])
        elif probability <= 1.0 - confidence_threshold:
            direction = "SELL"
            gross_return = -float(record["forward_return"])
        else:
            continue
        label_end_time = int(record["label_end_time"])
        if label_end_time <= timestamp:
            raise ValueError("model trade label_end_time must follow its signal time")
        trades.append({
            "time": timestamp,
            "label_end_time": label_end_time,
            "direction": direction,
            "probability_up": probability,
            "gross_forward_return": gross_return,
            "net_forward_return": gross_return - cost_return,
            "regime": str(record.get("regime", "UNKNOWN")),
        })
        next_available_time = label_end_time
    return trades


def _regime_sample_counts(records: list[dict[str, Any]]) -> dict[str, dict[str, float | int]]:
    counts: dict[str, int] = {}
    for record in records:
        regime = str(record.get("regime", "UNKNOWN"))
        counts[regime] = counts.get(regime, 0) + 1
    total = len(records)
    return {
        regime: {
            "sample_count": count,
            "sample_fraction": count / total if total else 0.0,
        }
        for regime, count in sorted(counts.items())
    }


def _regime_trade_metrics(trades: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for trade in trades:
        regime = str(trade.get("regime", "UNKNOWN"))
        grouped.setdefault(regime, []).append(trade)
    return {
        regime: {
            "trade_count": len(group),
            "gross_metrics": summarize_forward_returns([
                {"forward_return": trade["gross_forward_return"]}
                for trade in group
            ]),
            "net_metrics": summarize_forward_returns([
                {"forward_return": trade["net_forward_return"]}
                for trade in group
            ]),
        }
        for regime, group in sorted(grouped.items())
    }


def evaluate_predictive_model(
    records: list[dict[str, Any]],
    *,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
    embargo_bars: int = 5,
    min_validation_trades: int = 10,
    min_test_trades: int = 30,
) -> dict[str, Any]:
    """Train a deterministic logistic baseline and evaluate it on untouched future data.

    Feature scaling and model fitting use the training partition only. A confidence
    threshold is selected using validation returns only. The test partition is used
    once for final classification and non-overlapping, cost-adjusted trade metrics.
    """
    if embargo_bars < 0 or min_validation_trades < 1 or min_test_trades < 1:
        raise ValueError("embargo and minimum trade counts must be positive/non-negative")
    if not 0.0 < train_fraction < 1.0 or not 0.0 < validation_fraction < 1.0:
        raise ValueError("train and validation fractions must be between 0 and 1")
    if train_fraction + validation_fraction >= 1.0:
        raise ValueError("train and validation fractions must leave a test partition")

    partitions = chronological_partition(
        records,
        train_fraction=train_fraction,
        validation_fraction=validation_fraction,
        embargo_bars=embargo_bars,
    )
    model = _fit_logistic_regression(partitions["train"])
    validation_probabilities = [
        _predict_logistic_probability(record, model) for record in partitions["validation"]
    ]
    test_probabilities = [
        _predict_logistic_probability(record, model) for record in partitions["test"]
    ]

    train_majority_fraction = max(
        model["training_positive_fraction"], 1.0 - model["training_positive_fraction"]
    )
    cost_inputs = {
        "spread_bps_round_trip": spread_bps_round_trip,
        "commission_bps_round_trip": commission_bps_round_trip,
        "slippage_bps_per_side": slippage_bps_per_side,
    }
    for name, value in cost_inputs.items():
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not isfinite(value)
            or value < 0
        ):
            raise ValueError(f"{name} must be finite and non-negative")
    total_cost_bps = (
        spread_bps_round_trip
        + commission_bps_round_trip
        + 2.0 * slippage_bps_per_side
    )
    cost_return = total_cost_bps / 10_000.0

    candidate_thresholds = (0.52, 0.55, 0.58, 0.60, 0.62, 0.65, 0.70)
    threshold_results: list[dict[str, Any]] = []
    for threshold in candidate_thresholds:
        trades = _non_overlapping_model_trades(
            partitions["validation"],
            validation_probabilities,
            confidence_threshold=threshold,
            cost_return=cost_return,
        )
        if len(trades) < min_validation_trades:
            continue
        validation_net_metrics = summarize_forward_returns([
            {"forward_return": trade["net_forward_return"]} for trade in trades
        ])
        threshold_results.append({
            "confidence_threshold": threshold,
            "trade_count": len(trades),
            "net_mean_return": validation_net_metrics["mean_forward_return"],
            "net_compounded_return": validation_net_metrics["compounded_return"],
            "net_win_rate": validation_net_metrics["win_rate"],
        })

    selected = max(
        threshold_results,
        key=lambda item: (float(item["net_mean_return"]), int(item["trade_count"])),
        default=None,
    )
    test_classification = _classification_metrics(
        partitions["test"], test_probabilities, train_majority_fraction
    )

    test_trades: list[dict[str, Any]] = []
    gross_metrics: dict[str, Any] | None = None
    test_net_metrics: dict[str, Any] | None = None
    if selected is not None:
        test_trades = _non_overlapping_model_trades(
            partitions["test"],
            test_probabilities,
            confidence_threshold=float(selected["confidence_threshold"]),
            cost_return=cost_return,
        )
        if test_trades:
            gross_metrics = summarize_forward_returns([
                {"forward_return": trade["gross_forward_return"]} for trade in test_trades
            ])
            test_net_metrics = summarize_forward_returns([
                {"forward_return": trade["net_forward_return"]} for trade in test_trades
            ])

    if selected is None:
        status = "INSUFFICIENT_VALIDATION_TRADES"
    elif (
        len(test_trades) >= min_test_trades
        and test_net_metrics is not None
        and isinstance(test_net_metrics["mean_forward_return"], (int, float))
        and test_net_metrics["mean_forward_return"] > 0
        and test_classification["balanced_accuracy"] is not None
        and float(test_classification["balanced_accuracy"]) > 0.5
    ):
        status = "RESEARCH_CANDIDATE"
    else:
        status = "NOT_PROMOTED"

    return {
        "model": "STANDARDIZED_LOGISTIC_REGRESSION",
        "status": status,
        "method": "TRAIN_ONLY_FIT_VALIDATION_THRESHOLD_UNTOUCHED_TEST",
        "feature_names": model["feature_names"],
        "feature_count": len(model["feature_names"]),
        "training": {
            "sample_count": len(partitions["train"]),
            "positive_label_fraction": model["training_positive_fraction"],
            "epochs": model["epochs"],
            "l2": model["l2"],
        },
        "validation": {
            "sample_count": len(partitions["validation"]),
            "threshold_candidates": threshold_results,
            "selected_confidence_threshold": (
                selected["confidence_threshold"] if selected is not None else None
            ),
            "selection_rule": (
                "Highest validation non-overlapping mean net return among thresholds "
                "with the required minimum trade count; test data is not used."
            ),
        },
        "test": {
            "sample_count": len(partitions["test"]),
            "classification": test_classification,
            "selected_threshold_trade_count": len(test_trades),
            "gross_trade_metrics": gross_metrics,
            "net_trade_metrics": test_net_metrics,
            "trades": test_trades,
        },
        "split": {
            "train_fraction": train_fraction,
            "validation_fraction": validation_fraction,
            "embargo_bars": embargo_bars,
            "train_end_time": partitions["train"][-1]["time"],
            "validation_start_time": partitions["validation"][0]["time"],
            "validation_end_time": partitions["validation"][-1]["time"],
            "test_start_time": partitions["test"][0]["time"],
            "test_end_time": partitions["test"][-1]["time"],
        },
        "cost_assumptions_bps": {
            "spread_round_trip": spread_bps_round_trip,
            "commission_round_trip": commission_bps_round_trip,
            "slippage_per_side": slippage_bps_per_side,
            "total_round_trip": total_cost_bps,
        },
        "promotion_gate": {
            "minimum_test_trades": min_test_trades,
            "requires_positive_net_mean": True,
            "requires_balanced_accuracy_above_50_percent": True,
            "execution_authorized": False,
        },
        "interpretation": (
            "This is a transparent linear classification baseline, not a production "
            "trading model. Scaling and fitting use training data only; threshold "
            "selection uses validation data only; final metrics use the untouched "
            "chronological test partition. Trade returns are non-overlapping and "
            "subtract the supplied approximate round-trip costs. A RESEARCH_CANDIDATE "
            "status is not proof of durable edge and never authorizes execution."
        ),
    }


def evaluate_predictive_walk_forward(
    records: list[dict[str, Any]],
    *,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
    initial_train_fraction: float = 0.45,
    validation_fraction: float = 0.10,
    test_fraction: float = 0.10,
    step_fraction: float = 0.10,
    embargo_bars: int = 5,
    min_validation_trades: int = 10,
    min_test_trades: int = 10,
    model_epochs: int = 60,
) -> dict[str, Any]:
    """Evaluate a retrained logistic model on successive, non-overlapping test folds.

    Each fold fits scaling and model weights on its expanding training window,
    chooses its confidence threshold on the immediately following validation
    window, then evaluates once on a later test window. Test folds do not overlap.
    Trades whose label endpoint would cross into the next test fold are removed
    from the earlier fold so pooled test trades cannot overlap across folds.
    """
    if len(records) < 50:
        raise ValueError("at least 50 predictive records are required")
    fractions = {
        "initial_train_fraction": initial_train_fraction,
        "validation_fraction": validation_fraction,
        "test_fraction": test_fraction,
        "step_fraction": step_fraction,
    }
    for name, value in fractions.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
            raise ValueError(f"{name} must be finite")
        if not 0.0 < value < 1.0:
            raise ValueError(f"{name} must be between 0 and 1")
    if initial_train_fraction + validation_fraction + test_fraction >= 1.0:
        raise ValueError("initial train, validation, and test fractions must leave later folds")
    if step_fraction < test_fraction:
        raise ValueError("step_fraction must be at least test_fraction to prevent test overlap")
    if embargo_bars < 0 or min_validation_trades < 1 or min_test_trades < 1:
        raise ValueError("embargo must be non-negative and minimum trade counts positive")
    if not isinstance(model_epochs, int) or isinstance(model_epochs, bool) or model_epochs < 1:
        raise ValueError("model_epochs must be a positive integer")

    cost_inputs = {
        "spread_bps_round_trip": spread_bps_round_trip,
        "commission_bps_round_trip": commission_bps_round_trip,
        "slippage_bps_per_side": slippage_bps_per_side,
    }
    for name, value in cost_inputs.items():
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not isfinite(value)
            or value < 0
        ):
            raise ValueError(f"{name} must be finite and non-negative")
    cost_return = (
        spread_bps_round_trip
        + commission_bps_round_trip
        + 2.0 * slippage_bps_per_side
    ) / 10_000.0

    normalized: list[dict[str, Any]] = []
    previous_time = 0
    for record in records:
        try:
            timestamp = int(record["time"])
            label_end_time = int(record["label_end_time"])
            forward_return = float(record["forward_return"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                "every predictive record needs time, label_end_time, and forward_return"
            ) from exc
        if (
            timestamp <= previous_time
            or label_end_time <= timestamp
            or not isfinite(forward_return)
        ):
            raise ValueError("predictive records must have ordered times and finite labels")
        normalized.append({
            **record,
            "time": timestamp,
            "label_end_time": label_end_time,
            "forward_return": forward_return,
        })
        previous_time = timestamp

    count = len(normalized)
    initial_train = int(count * initial_train_fraction)
    validation_size = max(1, int(count * validation_fraction))
    test_size = max(1, int(count * test_fraction))
    step_size = max(1, int(count * step_fraction))
    fold_specs: list[dict[str, Any]] = []
    train_end = initial_train
    while True:
        validation_start = train_end + embargo_bars
        validation_end = validation_start + validation_size
        test_start = validation_end + embargo_bars
        test_end = test_start + test_size
        if test_end > count:
            break
        train = normalized[:train_end]
        validation = normalized[validation_start:validation_end]
        test = normalized[test_start:test_end]
        if not train or not validation or not test:
            break
        if any(row["label_end_time"] >= validation[0]["time"] for row in train):
            raise ValueError("training labels overlap validation; increase embargo_bars")
        if any(row["label_end_time"] >= test[0]["time"] for row in validation):
            raise ValueError("validation labels overlap test; increase embargo_bars")
        fold_specs.append({
            "train": train,
            "validation": validation,
            "test": test,
            "test_start_index": test_start,
            "test_end_index": test_end,
        })
        train_end += step_size

    if not fold_specs:
        raise ValueError("not enough records to create predictive walk-forward folds")

    thresholds = (0.52, 0.55, 0.58, 0.60, 0.62, 0.65, 0.70)
    folds: list[dict[str, Any]] = []
    heldout_test_records: list[dict[str, Any]] = []
    stress_multipliers = (1.0, 1.5, 2.0, 3.0)
    stress_pooled_trades: dict[float, list[dict[str, Any]]] = {
        multiplier: [] for multiplier in stress_multipliers
    }
    stress_fold_results: dict[float, list[dict[str, Any]]] = {
        multiplier: [] for multiplier in stress_multipliers
    }
    evaluated_fold_count = 0

    for index, spec in enumerate(fold_specs):
        train = spec["train"]
        validation = spec["validation"]
        test = spec["test"]
        model = _fit_logistic_regression(train, epochs=model_epochs)
        validation_probabilities = [
            _predict_logistic_probability(row, model) for row in validation
        ]
        validation_candidates: list[dict[str, Any]] = []
        for threshold in thresholds:
            validation_trades = _non_overlapping_model_trades(
                validation,
                validation_probabilities,
                confidence_threshold=threshold,
                cost_return=cost_return,
            )
            if len(validation_trades) < min_validation_trades:
                continue
            metrics = summarize_forward_returns([
                {"forward_return": trade["net_forward_return"]}
                for trade in validation_trades
            ])
            validation_candidates.append({
                "confidence_threshold": threshold,
                "trade_count": len(validation_trades),
                "net_mean_return": metrics["mean_forward_return"],
                "net_compounded_return": metrics["compounded_return"],
                "net_win_rate": metrics["win_rate"],
            })

        selected = max(
            validation_candidates,
            key=lambda item: (
                float(item["net_mean_return"]),
                int(item["trade_count"]),
            ),
            default=None,
        )
        next_test_start_time = (
            int(fold_specs[index + 1]["test"][0]["time"])
            if index + 1 < len(fold_specs) else None
        )
        test_records = [
            row for row in test
            if next_test_start_time is None
            or int(row["label_end_time"]) < next_test_start_time
        ]
        heldout_test_records.extend(test_records)
        fold_result: dict[str, Any] = {
            "fold": index + 1,
            "train_count": len(train),
            "validation_count": len(validation),
            "test_count": len(test_records),
            "train_end_time": train[-1]["time"],
            "validation_start_time": validation[0]["time"],
            "validation_end_time": validation[-1]["time"],
            "test_start_time": test_records[0]["time"] if test_records else test[0]["time"],
            "test_end_time": test_records[-1]["time"] if test_records else None,
            "next_test_start_time": next_test_start_time,
            "validation_threshold_candidate_count": len(validation_candidates),
            "selected_confidence_threshold": (
                float(selected["confidence_threshold"]) if selected is not None else None
            ),
            "validation_selected_net_mean_return": (
                float(selected["net_mean_return"]) if selected is not None else None
            ),
            "test_trade_count": 0,
            "test_gross_metrics": None,
            "test_net_metrics": None,
            "test_classification": None,
            "test_regime_sample_counts": _regime_sample_counts(test_records),
            "test_regime_trade_metrics": {},
            "cost_stress": [],
            "status": "INSUFFICIENT_VALIDATION_TRADES",
        }
        base_test_trades: list[dict[str, Any]] = []

        if selected is not None and test_records:
            test_probabilities = [
                _predict_logistic_probability(row, model) for row in test_records
            ]
            baseline_accuracy = max(
                float(model["training_positive_fraction"]),
                1.0 - float(model["training_positive_fraction"]),
            )
            fold_result["test_classification"] = _classification_metrics(
                test_records, test_probabilities, baseline_accuracy
            )
            fold_gross_metrics: dict[str, Any] | None = None
            fold_cost_stress: list[dict[str, Any]] = []
            for multiplier in stress_multipliers:
                scenario_trades = _non_overlapping_model_trades(
                    test_records,
                    test_probabilities,
                    confidence_threshold=float(selected["confidence_threshold"]),
                    cost_return=cost_return * multiplier,
                )
                scenario_net_metrics = (
                    summarize_forward_returns([
                        {"forward_return": trade["net_forward_return"]}
                        for trade in scenario_trades
                    ])
                    if scenario_trades else None
                )
                if multiplier == 1.0:
                    base_test_trades = scenario_trades
                    if scenario_trades:
                        fold_gross_metrics = summarize_forward_returns([
                            {"forward_return": trade["gross_forward_return"]}
                            for trade in scenario_trades
                        ])
                stress_pooled_trades[multiplier].extend(scenario_trades)
                stress_fold_results[multiplier].append({
                    "fold": index + 1,
                    "trade_count": len(scenario_trades),
                    "net_metrics": scenario_net_metrics,
                    "regime_trade_metrics": _regime_trade_metrics(scenario_trades),
                })
                fold_cost_stress.append({
                    "cost_multiplier": multiplier,
                    "effective_total_round_trip_bps": (
                        spread_bps_round_trip
                        + commission_bps_round_trip
                        + 2.0 * slippage_bps_per_side
                    ) * multiplier,
                    "trade_count": len(scenario_trades),
                    "net_metrics": scenario_net_metrics,
                })

            fold_result["cost_stress"] = fold_cost_stress
            fold_result["test_trade_count"] = len(base_test_trades)
            if base_test_trades:
                fold_result["test_gross_metrics"] = fold_gross_metrics
                fold_result["test_net_metrics"] = summarize_forward_returns([
                    {"forward_return": trade["net_forward_return"]}
                    for trade in base_test_trades
                ])
                evaluated_fold_count += 1
                fold_result["status"] = (
                    "EVALUATED"
                    if len(base_test_trades) >= min_test_trades
                    else "INSUFFICIENT_TEST_TRADES"
                )
            else:
                fold_result["status"] = "NO_TEST_TRADES"
        else:
            for multiplier in stress_multipliers:
                stress_fold_results[multiplier].append({
                    "fold": index + 1,
                    "trade_count": 0,
                    "net_metrics": None,
                })
        fold_result["test_trades"] = base_test_trades
        fold_result["test_regime_trade_metrics"] = _regime_trade_metrics(base_test_trades)
        fold_result["test_window_end_time"] = (
            next_test_start_time - 1
            if next_test_start_time is not None
            else int(test[-1]["label_end_time"])
        )
        folds.append(fold_result)

    for trades in stress_pooled_trades.values():
        trades.sort(key=lambda trade: int(trade["time"]))
    pooled_test_trades = stress_pooled_trades[1.0]
    pooled_net_metrics = (
        summarize_forward_returns([
            {"forward_return": trade["net_forward_return"]}
            for trade in pooled_test_trades
        ])
        if pooled_test_trades else None
    )
    cost_stress_report: list[dict[str, Any]] = []
    for multiplier in stress_multipliers:
        scenario_trades = stress_pooled_trades[multiplier]
        scenario_metrics = (
            summarize_forward_returns([
                {"forward_return": trade["net_forward_return"]}
                for trade in scenario_trades
            ])
            if scenario_trades else None
        )
        qualified_scenario_folds = [
            fold for fold in stress_fold_results[multiplier]
            if fold["net_metrics"] is not None
            and fold["trade_count"] >= min_test_trades
        ]
        positive_scenario_folds = sum(
            float(fold["net_metrics"]["mean_forward_return"]) > 0
            for fold in qualified_scenario_folds
        )
        cost_stress_report.append({
            "cost_multiplier": multiplier,
            "effective_total_round_trip_bps": (
                spread_bps_round_trip
                + commission_bps_round_trip
                + 2.0 * slippage_bps_per_side
            ) * multiplier,
            "total_test_trades": len(scenario_trades),
            "qualified_fold_count": len(qualified_scenario_folds),
            "positive_net_fold_count": positive_scenario_folds,
            "positive_net_fold_fraction": (
                positive_scenario_folds / len(qualified_scenario_folds)
                if qualified_scenario_folds else None
            ),
            "pooled_net_test_metrics": scenario_metrics,
            "regime_trade_metrics": _regime_trade_metrics(scenario_trades),
            "survives_positive_net_mean": (
                scenario_metrics["mean_forward_return"] > 0
                if (
                    scenario_metrics is not None
                    and scenario_metrics["mean_forward_return"] is not None
                )
                else False
            ),
        })
    qualified_folds = [
        fold for fold in folds
        if fold["status"] in {"EVALUATED", "INSUFFICIENT_TEST_TRADES"}
        and fold["test_net_metrics"] is not None
        and fold["test_trade_count"] >= min_test_trades
    ]
    positive_qualified_folds = sum(
        float(fold["test_net_metrics"]["mean_forward_return"]) > 0
        for fold in qualified_folds
    )
    return {
        "method": "EXPANDING_TRAIN_VALIDATION_TEST_PREDICTIVE_WALK_FORWARD",
        "status": "COMPLETED" if folds else "INSUFFICIENT_HISTORY",
        "fold_count": len(folds),
        "evaluated_fold_count": evaluated_fold_count,
        "qualified_fold_count": len(qualified_folds),
        "positive_net_fold_count": positive_qualified_folds,
        "positive_net_fold_fraction": (
            positive_qualified_folds / len(qualified_folds)
            if qualified_folds else None
        ),
        "total_test_trades": len(pooled_test_trades),
        "pooled_net_test_metrics": pooled_net_metrics,
        "regime_definition": {
            "method": "ABS_EMA9_EMA50_SEPARATION_DIVIDED_BY_ATR14",
            "trending_minimum_atr": 0.8,
            "ranging_maximum_atr": 0.25,
            "transitional": "separation strictly between 0.25 and 0.8 ATR",
            "timing": "computed from the completed signal bar only",
        },
        "heldout_regime_sample_counts": _regime_sample_counts(heldout_test_records),
        "heldout_regime_trade_metrics": _regime_trade_metrics(pooled_test_trades),
        "cost_stress_method": "FIXED_VALIDATION_SELECTED_THRESHOLD_WITH_INCREASED_TEST_COSTS",
        "cost_stress": cost_stress_report,
        "embargo_bars": embargo_bars,
        "minimum_validation_trades": min_validation_trades,
        "minimum_test_trades_per_fold": min_test_trades,
        "model_epochs": model_epochs,
        "test_folds_non_overlapping": True,
        "cost_assumptions_bps": {
            **cost_inputs,
            "total_round_trip_bps": (
                spread_bps_round_trip
                + commission_bps_round_trip
                + 2.0 * slippage_bps_per_side
            ),
        },
        "folds": folds,
        "interpretation": (
            "Each fold refits feature scaling and logistic weights on an expanding "
            "training window, selects its confidence threshold on a later validation "
            "window, and evaluates on a subsequent non-overlapping test window. "
            "Trade labels that would cross into the next test fold are excluded. "
            "Pooled metrics combine only held-out, non-overlapping, cost-adjusted "
            "trades. Cost stress keeps each fold's validation-selected threshold "
            "fixed and increases only the test cost deduction. This is research "
            "evidence, not proof of a durable edge or "
            "authorization for live execution."
        ),
    }
