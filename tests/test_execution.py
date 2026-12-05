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


def test_engine_executes_qualifying_setups_across_multiple_market_watch_assets():
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter, risk_per_trade=1.0, max_total_open_risk=5.0)
    report = engine.process([candidate("EURUSD"), candidate("XAUUSD", "SELL")])

    assert report["submitted"] == 6
    assert {order["symbol"] for order in report["orders"]} == {"EURUSD", "XAUUSD"}
    assert len(adapter.sent) == 6
    assert {order["volume"] for order in adapter.sent} == {0.01}

    with open(engine.journal_path, encoding="utf-8") as handle:
        events = [json.loads(line) for line in handle]
    submitted = [event for event in events if event["event"] == "ORDER_SUBMITTED"]
    assert len(submitted) == 6
    assert {event["campaign_id"] for event in submitted} == {
        "KVR-EURUSD-BUY-100",
        "KVR-XAUUSD-SELL-100",
    }
    assert all(event["signal_bar_time"] == 100 for event in submitted)
    assert all(event["requested_volume"] == event["volume"] for event in submitted)
    assert all(event["signal_reference_price"] > 0 for event in submitted)
    assert all(event["signal_stop_loss"] > 0 for event in submitted)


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


def test_breakout_rejection_records_live_distance_from_trigger():
    adapter = FakeExecutionAdapter()
    adapter.tick = lambda symbol: {
        "ask": 99.89, "bid": 99.88, "time_msc": int(time.time() * 1000),
        "last": 99.885,
    }
    engine = build_engine(adapter)

    report = engine.process([candidate("EURUSD")])

    blocked = report["blocked"][0]
    assert blocked["reason"] == "BREAKOUT_NO_LONGER_ACTIVE"
    assert blocked["breakout_trigger_active"] is False
    assert blocked["execution_entry_quote"] == 99.89
    assert blocked["breakout_trigger_distance"] == pytest.approx(-0.01)
    assert adapter.sent == []


def test_engine_blocks_real_account():
    engine = build_engine(FakeExecutionAdapter(mode="REAL"))
    with pytest.raises(RuntimeError, match="not DEMO"):
        engine.process([candidate("EURUSD")])


def test_engine_rejects_minimum_volume_when_fixed_dollar_risk_is_exceeded():
    adapter = FakeExecutionAdapter()
    engine = build_engine(adapter, risk_per_trade=0.01, max_total_open_risk=1.0)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "BROKER_MINIMUM_VOLUME_EXCEEDS_PER_TRADE_RISK"
    assert adapter.sent == []


def test_same_direction_pyramid_adds_exactly_one_position():
    existing = [{
        "ticket": 700, "magic": 26112901,
        "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, positions_per_setup=2, max_positions_per_asset=3)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 1
    assert all(order["symbol"] == "EURUSD" for order in report["orders"])


def test_engine_blocks_account_with_unprotected_open_position():
    existing = [{
        "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 0.0, "tp": 101.0,
    }]
    engine = build_engine(FakeExecutionAdapter(positions=existing))
    report = engine.process([candidate("XAUUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "OPEN_POSITION_HAS_NO_VERIFIABLE_STOP"



def test_one_asset_execution_error_does_not_block_other_market_watch_assets():
    adapter = FakeExecutionAdapter(fail_tick_symbols={"BROKEN"})
    engine = build_engine(adapter, positions_per_setup=2)
    report = engine.process([candidate("BROKEN"), candidate("HEALTHY")])

    assert report["submitted"] == 2
    assert all(order["symbol"] == "HEALTHY" for order in report["orders"])
    assert report["blocked"][0]["symbol"] == "BROKEN"
    assert "simulated tick failure" in report["blocked"][0]["reason"]


def test_pending_orders_block_new_automated_entries():
    adapter = FakeExecutionAdapter()
    adapter.pending_orders = lambda: [{"symbol": "GBPUSD", "ticket": 55}]
    engine = build_engine(adapter)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["pending_orders"] == 1
    assert report["blocked"][0]["reason"] == "PENDING_ORDERS_PRESENT_UNASSESSED"


def test_engine_rechecks_live_spread_before_order_submission():
    adapter = FakeExecutionAdapter()
    adapter.tick = lambda symbol: {
        "ask": 101.0, "bid": 100.0, "time_msc": int(time.time() * 1000)
    }
    engine = build_engine(adapter, max_spread_atr_fraction=0.15)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "LIVE_SPREAD_TOO_HIGH_RELATIVE_TO_ATR"
    assert adapter.sent == []


def test_optional_per_asset_cap_is_enforced_when_configured():
    existing = [
        {
            "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
            "price_open": 100.0, "sl": 99.5, "tp": 101.0,
        }
        for _ in range(3)
    ]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, positions_per_setup=2, max_positions_per_asset=3)
    report = engine.process([candidate("EURUSD"), candidate("XAUUSD")])

    assert report["submitted"] == 2
    assert all(order["symbol"] == "XAUUSD" for order in report["orders"])
    assert any(
        item["symbol"] == "EURUSD"
        and item["reason"] == "INSUFFICIENT_ASSET_SLOTS_FOR_SETUP_BATCH"
        for item in report["blocked"]
    )


def test_trailing_stop_activates_after_one_r_and_only_tightens_buy_stop():
    existing = [{
        "ticket": 77, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "price_current": 101.2, "sl": 99.0, "tp": 103.0,
        "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, trailing_enabled=True, trailing_atr_multiple=0.5)
    report = engine.process([{"symbol": "EURUSD", "atr": 1.0}])

    assert len(adapter.modified) == 1
    assert adapter.modified[0]["stop_loss"] > existing[0]["sl"]
    assert report["trailing_changes"][0]["success"] is True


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



def test_trailing_stop_activates_after_one_r_and_only_tightens_sell_stop():
    existing = [{
        "ticket": 80, "symbol": "EURUSD", "type": "SELL", "volume": 0.01,
        "price_open": 100.0, "price_current": 98.8, "sl": 101.0, "tp": 97.0,
        "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, trailing_enabled=True, trailing_atr_multiple=0.5)
    report = engine.process([{"symbol": "EURUSD", "atr": 1.0}])

    assert len(adapter.modified) == 1
    assert adapter.modified[0]["stop_loss"] < existing[0]["sl"]
    assert report["trailing_changes"][0]["success"] is True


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
    assert report["blocked"][0]["reason"] == (
        "OPPOSITE_KVR_POSITION_ALREADY_OPEN_FOR_SYMBOL"
    )


def test_engine_allows_same_direction_kvr_add_on_when_risk_and_slots_allow():
    existing = [{
        "ticket": 502, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0, "magic": 26112901,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = build_engine(adapter, positions_per_setup=2, max_positions_per_asset=3)

    report = engine.process([candidate("EURUSD", "BUY")])

    assert report["submitted"] == 1
    assert len(adapter.sent) == 1
