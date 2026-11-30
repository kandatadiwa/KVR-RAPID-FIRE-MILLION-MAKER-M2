from __future__ import annotations

from typing import Any


def summarize_drawdown_risk(
    equity_curve: list[dict[str, float | int]],
    trades: list[tuple[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Describe realized-equity drawdown episodes and overlapping losing trades.

    Inputs are frozen held-out test observations. This is descriptive research
    analytics, not a forecast, broker stop-risk estimate, or execution control.
    """
    episodes: list[dict[str, float | int]] = []
    if equity_curve:
        peak_equity = float(equity_curve[0]["equity"])
        peak_time = int(equity_curve[0]["time"])
        active: dict[str, float | int] | None = None
        deepest = 0.0
        for point in equity_curve[1:]:
            timestamp = int(point["time"])
            equity = float(point["equity"])
            if equity >= peak_equity:
                if active is not None:
                    active["recovery_time"] = timestamp
                    active["duration_seconds"] = timestamp - int(active["peak_time"])
                    episodes.append(active)
                    active = None
                peak_equity = equity
                peak_time = timestamp
                continue
            drawdown = (peak_equity - equity) / peak_equity if peak_equity > 0 else 0.0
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
            deepest = max(deepest, drawdown)
        if active is not None:
            active["duration_seconds"] = int(equity_curve[-1]["time"]) - int(active["peak_time"])
            episodes.append(active)

    loss_events: list[tuple[int, int, str]] = []
    for symbol, trade in trades:
        try:
            entry = int(trade["time"])
            exit_time = int(trade["label_end_time"])
            value = float(trade["net_forward_return"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if value < 0 and entry > 0 and exit_time > entry:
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
