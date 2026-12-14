"""Research-only LSRC signal generator; isolated from all execution modules."""
from __future__ import annotations

from math import isfinite
from typing import Any

VARIANTS = ("C1_SIMPLE_RECLAIM", "C2_RECLAIM_MICRO_BREAK")


def _validate_bars(bars: list[dict[str, Any]]) -> None:
    previous_time = 0
    for bar in bars:
        try:
            timestamp = int(bar["time"])
            opening, high, low, close = (
                float(bar[key]) for key in ("open", "high", "low", "close")
            )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("bars require numeric time/open/high/low/close fields") from exc
        if timestamp <= previous_time:
            raise ValueError("bars must have strictly increasing positive timestamps")
        if any(not isfinite(value) or value <= 0 for value in (opening, high, low, close)):
            raise ValueError("OHLC values must be finite and positive")
        if high < max(opening, close) or low > min(opening, close) or high < low:
            raise ValueError("invalid OHLC candle geometry")
        previous_time = timestamp


def generate_lsrc_signals(
    bars: list[dict[str, Any]],
    *,
    swing_left: int = 2,
    swing_right: int = 2,
    swing_lookback: int = 50,
    sweep_buffer: float = 0.0,
) -> dict[str, list[dict[str, Any]]]:
    """Emit C1 reclaim and C2 next-bar micro-break events using closed candles only.

    A pivot is usable only after swing_right later bars have closed. Signal time
    is the completed confirmation bar; any backtest fill must occur no earlier
    than the following bar. This function never executes or manages orders.
    """
    if swing_left < 1 or swing_right < 1 or swing_lookback < swing_left + swing_right + 1:
        raise ValueError("invalid swing confirmation/lookback configuration")
    if not isfinite(sweep_buffer) or sweep_buffer < 0:
        raise ValueError("sweep_buffer must be finite and non-negative")
    _validate_bars(bars)

    result: dict[str, list[dict[str, Any]]] = {
        variant: [] for variant in VARIANTS
    }
    latest_low: tuple[int, float] | None = None
    latest_high: tuple[int, float] | None = None
    consumed_lows: set[int] = set()
    consumed_highs: set[int] = set()
    pending: dict[str, Any] | None = None

    for index, bar in enumerate(bars):
        pivot_index = index - swing_right
        if pivot_index >= swing_left:
            pivot = bars[pivot_index]
            left = bars[pivot_index - swing_left:pivot_index]
            right = bars[pivot_index + 1:index + 1]
            pivot_low, pivot_high = float(pivot["low"]), float(pivot["high"])
            if all(pivot_low < float(row["low"]) for row in left + right):
                latest_low = (pivot_index, pivot_low)
            if all(pivot_high > float(row["high"]) for row in left + right):
                latest_high = (pivot_index, pivot_high)

        if pending is not None:
            event = pending
            if index == event["reclaim_index"] + 1:
                confirmed = (
                    event["direction"] == "BUY"
                    and float(bar["high"]) > event["reclaim_extreme"]
                ) or (
                    event["direction"] == "SELL"
                    and float(bar["low"]) < event["reclaim_extreme"]
                )
                if confirmed:
                    result["C2_RECLAIM_MICRO_BREAK"].append({
                        **event,
                        "variant": "C2_RECLAIM_MICRO_BREAK",
                        "signal_time": int(bar["time"]),
                        "signal_index": index,
                        "confirmation_level": event["reclaim_extreme"],
                    })
            pending = None

        if latest_low is not None:
            pivot_id, level = latest_low
            if (
                pivot_id not in consumed_lows
                and index - pivot_id <= swing_lookback
                and float(bar["low"]) < level - sweep_buffer
                and float(bar["close"]) > level
            ):
                event = {
                    "direction": "BUY", "swept_level": level,
                    "sweep_extreme": float(bar["low"]),
                    "reclaim_extreme": float(bar["high"]),
                    "pivot_time": int(bars[pivot_id]["time"]),
                    "reclaim_time": int(bar["time"]),
                    "reclaim_index": index, "signal_time": int(bar["time"]),
                    "signal_index": index, "variant": "C1_SIMPLE_RECLAIM",
                }
                result["C1_SIMPLE_RECLAIM"].append(event.copy())
                pending = event.copy()
                consumed_lows.add(pivot_id)

        if latest_high is not None:
            pivot_id, level = latest_high
            if (
                pivot_id not in consumed_highs
                and index - pivot_id <= swing_lookback
                and float(bar["high"]) > level + sweep_buffer
                and float(bar["close"]) < level
            ):
                event = {
                    "direction": "SELL", "swept_level": level,
                    "sweep_extreme": float(bar["high"]),
                    "reclaim_extreme": float(bar["low"]),
                    "pivot_time": int(bars[pivot_id]["time"]),
                    "reclaim_time": int(bar["time"]),
                    "reclaim_index": index, "signal_time": int(bar["time"]),
                    "signal_index": index, "variant": "C1_SIMPLE_RECLAIM",
                }
                result["C1_SIMPLE_RECLAIM"].append(event.copy())
                pending = event.copy()
                consumed_highs.add(pivot_id)

    return result



def _return_metrics(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "trade_count": 0, "mean_return": None, "win_rate": None,
            "profit_factor": None, "max_drawdown": None,
        }
    gains = sum(value for value in values if value > 0)
    losses = abs(sum(value for value in values if value < 0))
    equity = 1.0
    peak = equity
    drawdown = 0.0
    for value in values:
        equity *= 1.0 + value
        peak = max(peak, equity)
        if peak > 0:
            drawdown = max(drawdown, (peak - equity) / peak)
    return {
        "trade_count": len(values),
        "mean_return": sum(values) / len(values),
        "win_rate": sum(value > 0 for value in values) / len(values),
        "profit_factor": gains / losses if losses > 0 else None,
        "max_drawdown": drawdown,
    }


def backtest_lsrc(
    bars: list[dict[str, Any]],
    *,
    holding_bars: int = 5,
    swing_left: int = 2,
    swing_right: int = 2,
    swing_lookback: int = 50,
    sweep_buffer: float = 0.0,
    spread_bps_round_trip: float,
    commission_bps_round_trip: float,
    slippage_bps_per_side: float,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
    embargo_bars: int | None = None,
) -> dict[str, Any]:
    """Research-only next-bar-open LSRC replay with stop and explicit estimated costs.

    Stops sit at the sweep extreme. If a later candle gaps through the stop,
    the candle open is used as the adverse fill. Otherwise a stop touch fills at
    the stop. Trades are non-overlapping per variant/direction. Remaining trades
    exit at the close after holding_bars. Costs are approximate basis points of
    notional, not broker-observed fills. Only the untouched chronological test
    partition contributes to reported performance.
    """
    if not isinstance(holding_bars, int) or isinstance(holding_bars, bool) or holding_bars < 1:
        raise ValueError("holding_bars must be a positive integer")
    if not 0.0 < train_fraction < 1.0 or not 0.0 < validation_fraction < 1.0:
        raise ValueError("train and validation fractions must be between 0 and 1")
    if train_fraction + validation_fraction >= 1.0:
        raise ValueError("train and validation fractions must leave a test partition")
    embargo = holding_bars if embargo_bars is None else embargo_bars
    if not isinstance(embargo, int) or isinstance(embargo, bool) or embargo < holding_bars:
        raise ValueError("embargo_bars must be at least holding_bars")
    cost_inputs = (spread_bps_round_trip, commission_bps_round_trip, slippage_bps_per_side)
    if any(not isfinite(value) or value < 0 for value in cost_inputs):
        raise ValueError("all cost assumptions must be finite and non-negative")
    if len(bars) < 30:
        raise ValueError("at least 30 M1 bars are required")
    _validate_bars(bars)

    signals = generate_lsrc_signals(
        bars, swing_left=swing_left, swing_right=swing_right,
        swing_lookback=swing_lookback, sweep_buffer=sweep_buffer,
    )
    train_end = int(len(bars) * train_fraction)
    validation_end = int(len(bars) * (train_fraction + validation_fraction))
    test_start = validation_end + embargo
    if train_end + embargo >= validation_end or test_start >= len(bars):
        raise ValueError("not enough bars after chronological embargo")
    total_cost = (
        spread_bps_round_trip + commission_bps_round_trip
        + 2.0 * slippage_bps_per_side
    ) / 10_000.0

    groups: dict[str, Any] = {}
    all_trades: list[dict[str, Any]] = []
    for variant, events in signals.items():
        for direction in ("BUY", "SELL"):
            candidates = [
                event for event in events
                if event["direction"] == direction
                and event["signal_index"] >= test_start
            ]
            trades: list[dict[str, Any]] = []
            next_available = test_start
            for event in candidates:
                entry_index = int(event["signal_index"]) + 1
                exit_limit = entry_index + holding_bars
                if entry_index < next_available or exit_limit >= len(bars):
                    continue
                entry = float(bars[entry_index]["open"])
                stop = float(event["sweep_extreme"])
                if direction == "BUY" and not 0 < stop < entry:
                    continue
                if direction == "SELL" and not entry < stop:
                    continue
                exit_index = exit_limit
                exit_price = float(bars[exit_index]["close"])
                exit_reason = "TIME_EXIT"
                for index in range(entry_index, exit_limit + 1):
                    candle = bars[index]
                    opening = float(candle["open"])
                    if direction == "BUY" and float(candle["low"]) <= stop:
                        exit_index = index
                        exit_price = min(stop, opening) if opening < stop else stop
                        exit_reason = "STRUCTURAL_STOP"
                        break
                    if direction == "SELL" and float(candle["high"]) >= stop:
                        exit_index = index
                        exit_price = max(stop, opening) if opening > stop else stop
                        exit_reason = "STRUCTURAL_STOP"
                        break
                gross = exit_price / entry - 1.0 if direction == "BUY" else entry / exit_price - 1.0
                net = gross - total_cost
                trade = {
                    "variant": variant, "direction": direction,
                    "signal_time": int(event["signal_time"]),
                    "entry_time": int(bars[entry_index]["time"]),
                    "exit_time": int(bars[exit_index]["time"]),
                    "entry_price": entry, "exit_price": exit_price,
                    "stop_price": stop, "exit_reason": exit_reason,
                    "gross_return": gross, "estimated_cost_return": total_cost,
                    "net_return": net,
                }
                trades.append(trade)
                all_trades.append(trade)
                next_available = exit_index + 1
            gross_metrics = _return_metrics([trade["gross_return"] for trade in trades])
            net_metrics = _return_metrics([trade["net_return"] for trade in trades])
            groups[f"{variant}:{direction}"] = {
                "trade_count": len(trades),
                "gross_metrics": gross_metrics,
                "net_metrics": net_metrics,
                "trades": trades,
            }

    return {
        "method": "LSRC_NEXT_BAR_OPEN_STRUCTURAL_STOP_FIXED_HORIZON",
        "execution_mode": "READ_ONLY_RESEARCH",
        "bars_count": len(bars),
        "train_end_time": int(bars[train_end - 1]["time"]),
        "validation_end_time": int(bars[validation_end - 1]["time"]),
        "test_start_time": int(bars[test_start]["time"]),
        "test_start_index": test_start,
        "holding_bars": holding_bars,
        "embargo_bars": embargo,
        "cost_assumptions_bps": {
            "spread_bps_round_trip": spread_bps_round_trip,
            "commission_bps_round_trip": commission_bps_round_trip,
            "slippage_bps_per_side": slippage_bps_per_side,
            "total_round_trip_bps": total_cost * 10_000.0,
            "status": "ESTIMATED_NOT_BROKER_OBSERVED",
        },
        "groups": groups,
        "trade_count": len(all_trades),
        "interpretation": (
            "Only untouched chronological test-period trades are reported. "
            "OHLC stop fills and basis-point costs are estimates, not broker fills."
        ),
    }
