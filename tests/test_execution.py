from __future__ import annotations

import json
import tempfile
import time
from uuid import uuid4

import pytest

from kvr_rapid_fire.execution import DemoExecutionEngine


def build_engine(adapter, **kwargs):
    return DemoExecutionEngine(
        adapter,
        journal_path=f"{tempfile.gettempdir()}/kvr_test_execution_{uuid4().hex}.jsonl",
        **kwargs,
    )


class FakeExecutionAdapter:
    def __init__(self, mode="DEMO", positions=None, fail_tick_symbols=None):
        self.mode = mode
        self.open_positions = positions or []
        self.fail_tick_symbols = set(fail_tick_symbols or [])
        self.sent = []
        self.modified = []

    def account_snapshot(self):
        return {"trade_mode": self.mode}

    def positions(self):
        return list(self.open_positions)

    def pending_orders(self):
        return []

    def symbol_info(self, symbol):
        return {
            "visible": True, "trade_allowed": True,
            "volume_min": 0.01, "volume_step": 0.01,
            "volume_max": 1.0,
        }

    def tick(self, symbol):
        if symbol in self.fail_tick_symbols:
            raise RuntimeError("simulated tick failure")
        return {"ask": 100.01, "bid": 100.00, "time_msc": int(time.time() * 1000)}

    def calculate_profit(self, direction, symbol, volume, entry, stop):
        return -abs(entry - stop) * volume * 10.0

    def submit_market_order(self, **kwargs):
        self.sent.append(kwargs)
        self.open_positions.append({
            "ticket": 1000 + len(self.sent), "symbol": kwargs["symbol"],
            "magic": kwargs["magic"], "comment": kwargs.get("comment", ""),
            "type": kwargs["direction"], "volume": kwargs["volume"],
            "price_open": 100.0, "sl": kwargs["stop_loss"], "tp": kwargs["take_profit"],
        })
        return {"success": True, "ticket": 1000 + len(self.sent)}

    def modify_position_stop(self, **kwargs):
        self.modified.append(kwargs)
        return {"success": True, "ticket": kwargs["ticket"], "stop_loss": kwargs["stop_loss"]}


def candidate(symbol, direction="BUY", signal_time=100):
    if direction == "BUY":
        return {
            "symbol": symbol, "setup": True, "direction": direction,
            "signal_bar_time": signal_time, "entry_price": 100.01,
            "stop_loss": 99.50, "take_profit": 101.03, "trigger_price": 99.90, "atr": 1.0,
        }
    return {
        "symbol": symbol, "setup": True, "direction": direction,
        "signal_bar_time": signal_time, "entry_price": 100.00,
        "stop_loss": 100.50, "take_profit": 99.00, "trigger_price": 100.10, "atr": 1.0,
    }


def test_engine_uses_explicit_version_magic_and_separate_journal(tmp_path):
    adapter = FakeExecutionAdapter()
    journal = tmp_path / "M5M15_V1" / "execution_journal.jsonl"
    engine = DemoExecutionEngine(adapter, magic=26120505, journal_path=str(journal))

    assert engine.magic == 26120505
    assert engine.journal_path == journal
    assert not journal.exists()


def test_user_selected_lot_size_is_used_for_all_initial_positions():
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter, risk_per_trade=4.0, max_total_open_risk=15.0)
    engine.selected_lot_size = 0.03

    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 3
    assert [order["volume"] for order in adapter.sent] == [0.03, 0.03, 0.03]


def test_user_selected_lot_size_must_match_broker_volume_step():
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter, risk_per_trade=4.0, max_total_open_risk=15.0)
    engine.selected_lot_size = 0.015

    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert adapter.sent == []
    assert "SELECTED_LOT_NOT_ON_BROKER_STEP" in report["blocked"][0]["reason"]

def test_engine_executes_qualifying_setups_across_multiple_market_watch_assets():
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter, risk_per_trade=1.0, max_total_open_risk=5.0)
    report = engine.process([candidate("EURUSD"), candidate("GBPUSD", "SELL")])

    assert report["submitted"] == 6
    assert {order["symbol"] for order in report["orders"]} == {"EURUSD", "GBPUSD"}
    assert len(adapter.sent) == 6
    assert {order["volume"] for order in adapter.sent} == {0.01}
    assert all(order["stop_loss"] > 0.0 for order in adapter.sent)
    assert all(order["take_profit"] > 0.0 for order in adapter.sent)

    with open(engine.journal_path, encoding="utf-8") as handle:
        events = [json.loads(line) for line in handle]
    submitted = [event for event in events if event["event"] == "ORDER_SUBMITTED"]
    assert len(submitted) == 6
    assert {event["campaign_id"] for event in submitted} == {
        "KVR-EURUSD-BUY-100",
        "KVR-GBPUSD-SELL-100",
    }
    assert all(event["signal_bar_time"] == 100 for event in submitted)
    assert all(event["requested_volume"] == event["volume"] for event in submitted)
    assert all(event["signal_reference_price"] > 0 for event in submitted)
    assert all(event["signal_stop_loss"] > 0 for event in submitted)
    assert all(event["signal_take_profit"] > 0 for event in submitted)


def test_stale_live_tick_block_includes_quote_age_and_timestamp_diagnostics():
    adapter = FakeExecutionAdapter()
    stale_time_msc = int((time.time() - 180) * 1000)
    adapter.tick = lambda symbol: {
        "ask": 100.01, "bid": 100.00, "time_msc": stale_time_msc,
        "last": 100.005,
    }
    engine = build_engine(adapter)

    report = engine.process([candidate("EURUSD")])

    blocked = report["blocked"][0]
    assert blocked["reason"] == "STALE_LIVE_TICK"
    assert blocked["tick_age_seconds"] == pytest.approx(180, abs=0.1)
    assert blocked["quote_time_msc"] == stale_time_msc
    assert blocked["local_check_time_msc"] > stale_time_msc
    assert blocked["quote_bid"] == 100.00
    assert blocked["quote_ask"] == 100.01
    assert adapter.sent == []

    with open(engine.journal_path, encoding="utf-8") as handle:
        events = [json.loads(line) for line in handle]
    blocked_event = next(item for item in events if item["event"] == "ORDER_BLOCKED")
    assert blocked_event["tick_age_seconds"] == pytest.approx(180, abs=0.1)


def test_ema_touch_candidate_does_not_require_a_breakout_trigger():
    adapter = FakeExecutionAdapter()
    item = candidate("EURUSD")
    item["trigger_price"] = 0.0
    engine = build_engine(adapter)

    report = engine.process([item])

    assert report["submitted"] == 3
    assert len(adapter.sent) == 3


@pytest.mark.parametrize(
    ("symbol", "asset_class_name", "path", "direction", "expected_reason"),
    [
        ("Boom 1000 Index", "Boom 1000 Index", "Crash Boom Indices", "SELL",
         "DIRECTION_NOT_PERMITTED_FOR_ASSET"),
        ("Crash 1000 Index", "Crash 1000 Index", "Crash Boom Indices", "BUY",
         "DIRECTION_NOT_PERMITTED_FOR_ASSET"),
        ("Boom 1000 Index", "Boom 1000 Index", "Crash Boom Indices", "BUY", None),
        ("Crash 1000 Index", "Crash 1000 Index", "Crash Boom Indices", "SELL", None),
    ],
)
def test_execution_enforces_boom_buy_only_and_crash_sell_only(
    symbol, asset_class_name, path, direction, expected_reason,
):
    adapter = FakeExecutionAdapter()
    adapter.symbol_info = lambda requested: {
        "name": asset_class_name,
        "path": f"{path}{chr(92)}{asset_class_name}",
        "visible": True,
        "trade_allowed": True,
        "volume_min": 0.01,
        "volume_step": 0.01,
        "volume_max": 1.0,
    }
    engine = build_engine(adapter)
    report = engine.process([candidate(symbol, direction)])

    if expected_reason:
        assert report["submitted"] == 0
        assert adapter.sent == []
        assert report["blocked"][0]["reason"] == expected_reason
    else:
        assert report["submitted"] == 3
        assert len(adapter.sent) == 3
        assert all(order["direction"] == direction for order in adapter.sent)


@pytest.mark.parametrize("symbol", ["BTCUSD", "EURGBP", "US30"])
def test_execution_blocks_symbols_outside_approved_universe(symbol):
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter)

    report = engine.process([candidate(symbol)])

    assert report["submitted"] == 0
    assert adapter.sent == []
    assert report["blocked"][0]["reason"] == "ASSET_NOT_IN_APPROVED_UNIVERSE"


@pytest.mark.parametrize(("symbol", "name", "path", "direction"), [
    ("XAUUSD", "XAUUSD", "Metals", "BUY"),
    ("XAUUSD", "XAUUSD", "Metals", "SELL"),
    ("Volatility 75 Index", "Volatility 75 Index", "Volatility Indices", "BUY"),
    ("Volatility 75 Index", "Volatility 75 Index", "Volatility Indices", "SELL"),
    ("Step Index 500", "Step Index 500", "Step Indices", "BUY"),
    ("Step Index 500", "Step Index 500", "Step Indices", "SELL"),
])
def test_execution_allows_gold_and_non_boom_crash_deriv_synthetics(
    symbol, name, path, direction,
):
    adapter = FakeExecutionAdapter()
    adapter.symbol_info = lambda requested: {
        "name": name,
        "path": f"{path}{chr(92)}{name}",
        "visible": True,
        "trade_allowed": True,
        "volume_min": 0.01,
        "volume_step": 0.01,
        "volume_max": 1.0,
    }
    engine = build_engine(adapter)
    report = engine.process([candidate(symbol, direction)])

    assert report["submitted"] == 3
    assert len(adapter.sent) == 3
    assert all(order["direction"] == direction for order in adapter.sent)


def test_engine_blocks_real_account():
    engine = build_engine(FakeExecutionAdapter(mode="REAL"))
    with pytest.raises(RuntimeError, match="not DEMO"):
        engine.process([candidate("EURUSD")])


def test_engine_rejects_position_when_stop_risk_exceeds_per_position_budget():
    adapter = FakeExecutionAdapter()
    item = candidate("EURUSD")
    item["stop_loss"] = 50.0
    engine = build_engine(adapter, risk_per_trade=4.0, max_total_open_risk=15.0)

    report = engine.process([item])

    assert report["submitted"] == 0
    assert adapter.sent == []
    assert report["blocked"][0]["reason"] == "RISK_PER_TRADE_EXCEEDED"


def test_engine_rejects_initial_batch_when_combined_stop_risk_exceeds_budget():
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter, risk_per_trade=4.0, max_total_open_risk=0.10)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert adapter.sent == []
    assert report["blocked"][0]["reason"] == "MAX_TOTAL_OPEN_RISK_EXCEEDED"
    assert report["open_risk_after_cycle"] == 0.0


def test_initial_batch_opens_three_positions_when_another_asset_has_positions():
    existing = [{
        "ticket": 700, "magic": 26112901,
        "symbol": "XAGUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 0.0,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, max_positions_per_asset=3)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 3
    assert all(order["symbol"] == "EURUSD" for order in report["orders"])


def test_engine_blocks_entries_when_owned_position_stop_risk_is_unverifiable():
    existing = [{
        "ticket": 701, "magic": 26112901, "symbol": "EURUSD", "type": "BUY",
        "volume": 0.01, "price_open": 100.0, "sl": 0.0, "tp": 101.0,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter)
    report = engine.process([candidate("GBPUSD")])

    assert report["submitted"] == 0
    assert adapter.sent == []
    assert report["blocked"][0]["reason"] == "OPEN_POSITION_STOP_RISK_UNVERIFIABLE"


def test_engine_blocks_entries_when_any_open_position_has_no_stop_loss():
    existing = [{
        "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 0.0, "tp": 0.0,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter)
    report = engine.process([candidate("GBPUSD")])

    assert report["submitted"] == 0
    assert adapter.sent == []
    assert report["blocked"][0]["reason"] == "OPEN_POSITION_STOP_RISK_UNVERIFIABLE"



def test_one_asset_execution_error_does_not_block_other_market_watch_assets():
    adapter = FakeExecutionAdapter(fail_tick_symbols={"EURUSD"})
    engine = build_engine(adapter, positions_per_setup=2)
    report = engine.process([candidate("EURUSD"), candidate("GBPUSD")])

    assert report["submitted"] == 2
    assert all(order["symbol"] == "GBPUSD" for order in report["orders"])
    assert report["blocked"][0]["symbol"] == "EURUSD"
    assert "simulated tick failure" in report["blocked"][0]["reason"]


def test_pending_orders_block_new_automated_entries():
    adapter = FakeExecutionAdapter()
    adapter.pending_orders = lambda: [{"symbol": "GBPUSD", "ticket": 55}]
    engine = build_engine(adapter)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["pending_orders"] == 1
    assert report["blocked"][0]["reason"] == "PENDING_ORDERS_PRESENT_UNASSESSED"


def test_engine_does_not_apply_removed_spread_threshold_before_order_submission():
    adapter = FakeExecutionAdapter()
    adapter.tick = lambda symbol: {
        "ask": 101.0, "bid": 100.0, "time_msc": int(time.time() * 1000)
    }
    engine = build_engine(adapter, max_spread_atr_fraction=0.15)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 3
    assert len(adapter.sent) == 3


def test_removed_per_asset_position_ceiling_does_not_block_entries():
    existing = [
        {
            "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
            "price_open": 100.0, "sl": 99.5, "tp": 101.0,
        }
        for _ in range(3)
    ]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, positions_per_setup=2, max_positions_per_asset=3)
    report = engine.process([candidate("EURUSD"), candidate("GBPUSD")])

    assert report["submitted"] == 4
    assert sum(order["symbol"] == "EURUSD" for order in report["orders"]) == 2
    assert sum(order["symbol"] == "GBPUSD" for order in report["orders"]) == 2


def test_trailing_stop_remains_disabled_by_default():
    existing = [{
        "ticket": 77, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "price_current": 101.2, "sl": 99.0, "tp": 103.0,
        "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, trailing_atr_multiple=0.5)
    report = engine.process([{"symbol": "EURUSD", "atr": 1.0}])

    assert adapter.modified == []
    assert report["trailing_changes"] == []


def test_trailing_stop_does_not_touch_manual_or_foreign_magic_positions():
    existing = [{
        "ticket": 78, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "price_current": 102.0, "sl": 99.0, "tp": 103.0,
        "magic": 999,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, trailing_enabled=True)
    engine.process([{"symbol": "EURUSD", "atr": 1.0}])

    assert adapter.modified == []


def test_trailing_stop_disabled_by_default():
    existing = [{
        "ticket": 79, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "price_current": 102.0, "sl": 99.0, "tp": 103.0,
        "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter)
    report = engine.process([{"symbol": "EURUSD", "atr": 1.0}])

    assert adapter.modified == []
    assert report["trailing_changes"] == []



def test_trailing_stop_does_not_modify_sell_stop_after_stop_loss_removal():
    existing = [{
        "ticket": 80, "symbol": "EURUSD", "type": "SELL", "volume": 0.01,
        "price_open": 100.0, "price_current": 98.8, "sl": 0.0, "tp": 97.0,
        "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, trailing_enabled=True, trailing_atr_multiple=0.5)
    report = engine.process([{"symbol": "EURUSD", "atr": 1.0}])

    assert adapter.modified == []
    assert report["trailing_changes"] == []


def test_engine_blocks_opposite_direction_kvr_position_on_same_symbol():
    existing = [{
        "ticket": 501, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0, "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, max_positions_per_asset=3)

    report = engine.process([candidate("EURUSD", "SELL")])

    assert report["submitted"] == 0
    assert adapter.sent == []
    assert report["blocked"][0]["reason"] == "OPPOSITE_DIRECTION_POSITION_EXISTS"


def test_engine_adds_exactly_one_same_direction_pyramid_position():
    existing = [{
        "ticket": 502, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0, "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, positions_per_setup=3, max_positions_per_asset=0)

    report = engine.process([candidate("EURUSD", "BUY")])

    assert report["submitted"] == 1
    assert len(adapter.sent) == 1

def test_setup_position_limit_is_three_for_same_symbol_and_m1_bar():
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter)
    first = engine.process([candidate("EURUSD", signal_time=300)])
    assert first["submitted"] == 3
    restarted = build_engine(adapter)
    repeated = restarted.process([candidate("EURUSD", signal_time=300)])
    assert repeated["submitted"] == 0
    assert repeated["blocked"][0]["reason"] == "SETUP_POSITION_LIMIT_REACHED"
    next_setup = restarted.process([candidate("EURUSD", signal_time=600)])
    assert next_setup["submitted"] == 1
    assert all(order["volume"] == 0.01 for order in next_setup["orders"])
