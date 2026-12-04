from __future__ import annotations

from math import isfinite
from typing import Any


def summarize_drawdown_risk(
    equity_curve: list[dict[str, float | int]],
    trades: list[tuple[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Describe realized-equity drawdown episodes and overlapping losing trades.

    Inputs are frozen held-out test observations. Malformed equity or trade rows
    raise ValueError; risk diagnostics never silently discard part of the sample.
    This is descriptive research analytics, not a forecast, broker stop-risk
    estimate, or execution control.
    """
    if not isinstance(equity_curve, list) or not equity_curve:
        raise ValueError("equity_curve must be a non-empty list")
    if not isinstance(trades, list):
        raise ValueError("trades must be a list")

    normalized_curve: list[tuple[int, float]] = []
    previous_time = 0
    for index, point in enumerate(equity_curve):
        if not isinstance(point, dict):
            raise ValueError(f"equity point {index} must be an object")
        timestamp = point.get("time")
        equity = point.get("equity")
        if (
            not isinstance(timestamp, int)
            or isinstance(timestamp, bool)
            or timestamp <= previous_time
        ):
            raise ValueError(
                f"equity point {index} timestamp must be a strictly increasing positive integer"
            )
        if (
            not isinstance(equity, (int, float))
            or isinstance(equity, bool)
            or not isfinite(float(equity))
            or float(equity) <= 0
        ):
            raise ValueError(f"equity point {index} equity must be finite and positive")
        normalized_curve.append((timestamp, float(equity)))
        previous_time = timestamp

    normalized_trades: list[tuple[str, int, int, float]] = []
    intervals_by_symbol: dict[str, list[tuple[int, int]]] = {}
    for index, item in enumerate(trades):
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError(f"trade row {index} must be a (symbol, trade) tuple")
        symbol, trade = item
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError(f"trade row {index} symbol must be a non-empty string")
        if not isinstance(trade, dict):
            raise ValueError(f"trade row {index} trade must be an object")

        entry = trade.get("time")
        exit_time = trade.get("label_end_time")
        value = trade.get("net_forward_return")
        if (
            not isinstance(entry, int)
            or isinstance(entry, bool)
            or not isinstance(exit_time, int)
            or isinstance(exit_time, bool)
        ):
            raise ValueError(f"trade row {index} timestamps must be integers")
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not isfinite(float(value))
            or float(value) <= -1.0
        ):
            raise ValueError(
                f"trade row {index} net_forward_return must be finite and greater than -100%"
            )
        if entry <= 0 or exit_time <= entry:
            raise ValueError(f"trade row {index} must have a valid positive interval")

        normalized_trades.append((symbol, entry, exit_time, float(value)))
        intervals_by_symbol.setdefault(symbol, []).append((entry, exit_time))

    for symbol, intervals in intervals_by_symbol.items():
        intervals.sort()
        previous_exit = 0
        for entry, exit_time in intervals:
            if entry < previous_exit:
                raise ValueError(
                    f"trades for {symbol} overlap; fixed-sleeve diagnostics require non-overlap"
                )
            previous_exit = exit_time

    episodes: list[dict[str, float | int]] = []
    peak_equity = normalized_curve[0][1]
    peak_time = normalized_curve[0][0]
    active: dict[str, float | int] | None = None
    for timestamp, equity in normalized_curve[1:]:
        if equity >= peak_equity:
            if active is not None:
                active["recovery_time"] = timestamp
                active["recovered"] = 1
                active["duration_seconds"] = timestamp - int(active["peak_time"])
                episodes.append(active)
                active = None
            peak_equity = equity
            peak_time = timestamp
            continue
        drawdown = (peak_equity - equity) / peak_equity
        if active is None:
            active = {
                "peak_time": peak_time,
                "trough_time": timestamp,
                "recovery_time": 0,
                "peak_equity": peak_equity,
                "trough_equity": equity,
                "depth": drawdown,
                "duration_seconds": 0,
                "recovered": 0,
            }
        elif drawdown > float(active["depth"]):
            active["trough_time"] = timestamp
            active["trough_equity"] = equity
            active["depth"] = drawdown
    if active is not None:
        active["duration_seconds"] = (
            normalized_curve[-1][0] - int(active["peak_time"])
        )
        episodes.append(active)

    loss_events: list[tuple[int, int, str]] = []
    for symbol, entry, exit_time, value in normalized_trades:
        if value < 0:
            loss_events.append((entry, 1, symbol))
            loss_events.append((exit_time, -1, symbol))
    loss_events.sort(key=lambda event: (event[0], event[1]))
    active_losses = 0
    max_concurrent_losses = 0
    max_concurrent_loss_time: int | None = None
    for timestamp, change, _ in loss_events:
        active_losses += change
        if active_losses > max_concurrent_losses:
            max_concurrent_losses = active_losses
            max_concurrent_loss_time = timestamp

    return {
        "drawdown_episode_count": len(episodes),
        "drawdown_episodes": episodes,
        "longest_drawdown_seconds": max(
            (int(item["duration_seconds"]) for item in episodes),
            default=0,
        ),
        "average_drawdown_depth": (
            sum(float(item["depth"]) for item in episodes) / len(episodes)
            if episodes else 0.0
        ),
        "worst_drawdown_depth": max(
            (float(item["depth"]) for item in episodes),
            default=0.0,
        ),
        "unrecovered_drawdown_at_test_end": bool(
            episodes and int(episodes[-1]["recovered"]) == 0
        ),
        "max_simultaneous_losing_positions": max_concurrent_losses,
        "max_simultaneous_losing_positions_at": max_concurrent_loss_time,
        "measurement": "REALIZED_HELD_OUT_TEST_EXIT_EQUITY_AND_TRADE_INTERVALS",
        "interpretation": (
            "Drawdown episodes are measured only at realized trade exits, so "
            "intratrade equity excursions are not observed. Concurrent losing "
            "positions count overlapping negative-return trade intervals; they "
            "do not estimate simultaneous dollar stop exposure or margin."
        ),
    }
