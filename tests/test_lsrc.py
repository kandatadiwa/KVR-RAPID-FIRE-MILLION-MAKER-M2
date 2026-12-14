from __future__ import annotations

import pytest

from kvr_rapid_fire.lsrc import generate_lsrc_signals


def candle(time: int, opening: float, high: float, low: float, close: float):
    return {"time": time, "open": opening, "high": high, "low": low, "close": close}


def buy_fixture():
    return [
        candle(1, 10.0, 10.5, 9.8, 10.2),
        candle(2, 10.2, 10.4, 9.5, 10.0),
        candle(3, 10.0, 10.3, 9.7, 10.1),
        candle(4, 10.1, 10.6, 9.9, 10.4),
        candle(5, 10.4, 10.5, 9.6, 9.9),
        candle(6, 9.9, 10.2, 9.4, 10.0),
        candle(7, 10.0, 10.7, 9.8, 10.6),
    ]


def test_c1_reclaim_and_c2_micro_break_are_separate_events():
    signals = generate_lsrc_signals(
        buy_fixture(), swing_left=1, swing_right=1, swing_lookback=10
    )
    assert len(signals["C1_SIMPLE_RECLAIM"]) == 1
    assert signals["C1_SIMPLE_RECLAIM"][0]["direction"] == "BUY"
    assert signals["C1_SIMPLE_RECLAIM"][0]["signal_time"] == 6
    assert len(signals["C2_RECLAIM_MICRO_BREAK"]) == 1
    assert signals["C2_RECLAIM_MICRO_BREAK"][0]["signal_time"] == 7


def test_c2_does_not_confirm_without_next_bar_break():
    bars = buy_fixture()[:-1] + [candle(7, 10.0, 10.2, 9.8, 10.0)]
    signals = generate_lsrc_signals(bars, swing_left=1, swing_right=1, swing_lookback=10)
    assert len(signals["C1_SIMPLE_RECLAIM"]) == 1
    assert signals["C2_RECLAIM_MICRO_BREAK"] == []


def test_sweep_before_swing_confirmation_is_not_retroactively_signalled():
    bars = [
        candle(1, 10.0, 10.5, 9.8, 10.2),
        candle(2, 10.2, 10.4, 9.5, 10.0),
        candle(3, 9.9, 10.1, 9.4, 9.8),
        candle(4, 9.8, 10.2, 9.7, 10.1),
        candle(5, 10.1, 10.4, 9.9, 10.3),
    ]
    signals = generate_lsrc_signals(
        bars, swing_left=1, swing_right=2, swing_lookback=10
    )
    assert signals["C1_SIMPLE_RECLAIM"] == []


@pytest.mark.parametrize("bad", [
    [candle(1, 1, 0.9, 0.8, 0.85)],
    [candle(2, 1, 1.2, 0.8, 1.1), candle(2, 1, 1.2, 0.8, 1.1)],
])
def test_invalid_or_non_chronological_bars_are_rejected(bad):
    with pytest.raises(ValueError):
        generate_lsrc_signals(bad)


def test_invalid_parameters_are_rejected():
    with pytest.raises(ValueError):
        generate_lsrc_signals(buy_fixture(), swing_left=0)
    with pytest.raises(ValueError):
        generate_lsrc_signals(buy_fixture(), sweep_buffer=-0.1)



def make_replay_bars(count: int = 240):
    bars = []
    for index in range(count):
        close = 100 + 0.012 * index + 1.7 * __import__("math").sin(index / 6)
        opening = close - 0.1 * __import__("math").cos(index / 4)
        bars.append({
            "time": (index + 1) * 60,
            "open": opening,
            "high": max(opening, close) + 0.3,
            "low": min(opening, close) - 0.3,
            "close": close,
        })
    return bars


def test_lsrc_backtest_reports_variants_separately_and_uses_test_period_only():
    from kvr_rapid_fire.lsrc import backtest_lsrc

    bars = make_replay_bars()
    report = backtest_lsrc(
        bars, holding_bars=3, swing_left=2, swing_right=2,
        swing_lookback=30, spread_bps_round_trip=2,
        commission_bps_round_trip=1, slippage_bps_per_side=0.5,
    )
    assert report["execution_mode"] == "READ_ONLY_RESEARCH"
    assert report["test_start_index"] > int(len(bars) * 0.85)
    assert set(report["groups"]) == {
        "C1_SIMPLE_RECLAIM:BUY", "C1_SIMPLE_RECLAIM:SELL",
        "C2_RECLAIM_MICRO_BREAK:BUY", "C2_RECLAIM_MICRO_BREAK:SELL",
    }
    for group in report["groups"].values():
        for trade in group["trades"]:
            assert trade["entry_time"] > trade["signal_time"]
            assert trade["net_return"] < trade["gross_return"]
            assert trade["exit_reason"] in {"TIME_EXIT", "STRUCTURAL_STOP"}


@pytest.mark.parametrize("kwargs", [
    {"holding_bars": 0},
    {"holding_bars": 3, "embargo_bars": 2},
    {"holding_bars": 3, "spread_bps_round_trip": -1},
])
def test_lsrc_backtest_rejects_invalid_parameters(kwargs):
    from kvr_rapid_fire.lsrc import backtest_lsrc

    parameters = {
        "holding_bars": 3, "swing_left": 2, "swing_right": 2,
        "swing_lookback": 30, "spread_bps_round_trip": 1,
        "commission_bps_round_trip": 0, "slippage_bps_per_side": 0,
    }
    parameters.update(kwargs)
    with pytest.raises(ValueError):
        backtest_lsrc(make_replay_bars(), **parameters)


def make_test_partition_signal_bars():
    bars = [
        candle(index * 60 + 60, 100.0, 101.0, 99.0, 100.0)
        for index in range(240)
    ]
    overrides = {
        208: candle(208 * 60 + 60, 99.5, 100.5, 98.0, 99.5),
        209: candle(209 * 60 + 60, 99.8, 100.7, 99.0, 100.0),
        210: candle(210 * 60 + 60, 100.0, 100.8, 99.1, 100.1),
        211: candle(211 * 60 + 60, 99.5, 100.3, 97.5, 99.0),
        212: candle(212 * 60 + 60, 99.8, 100.6, 99.2, 100.3),
        213: candle(213 * 60 + 60, 100.4, 101.2, 100.1, 101.0),
        214: candle(214 * 60 + 60, 101.0, 101.8, 100.8, 101.5),
        215: candle(215 * 60 + 60, 101.5, 102.2, 101.2, 102.0),
        216: candle(216 * 60 + 60, 102.0, 102.7, 101.8, 102.5),
    }
    for index, bar in overrides.items():
        bars[index] = bar
    return bars


def test_lsrc_backtest_has_nonzero_c1_and_c2_test_trades_and_applies_costs():
    from kvr_rapid_fire.lsrc import backtest_lsrc

    report = backtest_lsrc(
        make_test_partition_signal_bars(),
        holding_bars=3,
        swing_left=2,
        swing_right=2,
        swing_lookback=30,
        spread_bps_round_trip=2,
        commission_bps_round_trip=1,
        slippage_bps_per_side=0.5,
    )
    c1 = report["groups"]["C1_SIMPLE_RECLAIM:BUY"]
    c2 = report["groups"]["C2_RECLAIM_MICRO_BREAK:BUY"]
    assert c1["trade_count"] == 1
    assert c2["trade_count"] == 1
    for group in (c1, c2):
        trade = group["trades"][0]
        assert trade["signal_time"] >= report["test_start_time"]
        assert trade["entry_time"] > trade["signal_time"]
        assert trade["gross_return"] > 0
        assert trade["net_return"] < trade["gross_return"]
        assert trade["estimated_cost_return"] == 0.0004


def test_lsrc_signal_generator_mirrors_sell_reclaim_and_micro_break():
    bars = [
        {
            "time": item["time"],
            "open": 20.0 - item["open"],
            "high": 20.0 - item["low"],
            "low": 20.0 - item["high"],
            "close": 20.0 - item["close"],
        }
        for item in buy_fixture()
    ]
    signals = generate_lsrc_signals(
        bars, swing_left=1, swing_right=1, swing_lookback=10
    )
    assert len(signals["C1_SIMPLE_RECLAIM"]) == 1
    assert signals["C1_SIMPLE_RECLAIM"][0]["direction"] == "SELL"
    assert len(signals["C2_RECLAIM_MICRO_BREAK"]) == 1
    assert signals["C2_RECLAIM_MICRO_BREAK"][0]["direction"] == "SELL"
