from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from kvr_rapid_fire.execution import DemoExecutionEngine


class FakeMT5:
    TRADE_ACTION_DEAL = 1
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    ORDER_TIME_GTC = 0
    ORDER_FILLING_RETURN = 2
    SYMBOL_FILLING_IOC = 2
    SYMBOL_FILLING_FOK = 1
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_PLACED = 10008
    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1

    def __init__(self, adapter, fail=False):
        self.adapter = adapter
        self.fail = fail

    def positions_get(self, ticket):
        rows = [p for p in self.adapter.open_positions if p["ticket"] == ticket]
        return [
            SimpleNamespace(
                ticket=p["ticket"], magic=p["magic"], symbol=p["symbol"],
                type=self.POSITION_TYPE_BUY if p["type"] == "BUY" else self.POSITION_TYPE_SELL,
                volume=p["volume"],
            )
            for p in rows
        ]

    def symbol_info(self, symbol):
        return SimpleNamespace(visible=True, trade_tick_size=0.01, point=0.01,
                               digits=2, filling_mode=0)

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(bid=100.00, ask=100.02, time_msc=int(time.time() * 1000))

    def order_check(self, request):
        return SimpleNamespace(retcode=0, comment="ok")

    def order_send(self, request):
        if self.fail:
            return SimpleNamespace(retcode=10030, comment="simulated close failure")
        self.adapter.open_positions = [
            p for p in self.adapter.open_positions if p["ticket"] != request["position"]
        ]
        return SimpleNamespace(retcode=self.TRADE_RETCODE_DONE, comment="done")


class FakeAdapter:
    def __init__(self, positions=None, mode="DEMO", fail_close=False):
        self.open_positions = list(positions or [])
        self.mode = mode
        self._mt5 = FakeMT5(self, fail=fail_close)

    def _require_connection(self):
        return None

    def account_snapshot(self):
        return {"trade_mode": self.mode, "currency": "USD"}

    def positions(self):
        return list(self.open_positions)

    def pending_orders(self):
        return []

    def calculate_profit(self, direction, symbol, volume, entry, stop):
        return -1.0

    def tick(self, symbol):
        return {"ask": 100.02, "bid": 100.00, "time_msc": 0}

    def symbol_info(self, symbol):
        return {"visible": True, "trade_allowed": True, "volume_min": 0.01,
                "volume_step": 0.01, "volume_max": 1.0}

    def submit_market_order(self, **kwargs):
        return {"success": True, "ticket": 900}


def pos(ticket, magic=26112901, profit=3.0, swap=0.0):
    return {"ticket": ticket, "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
            "price_open": 99.0, "price_current": 100.0, "sl": 98.0, "tp": 102.0,
            "magic": magic, "profit": profit, "swap": swap}


def test_global_target_closes_all_kvr_positions_and_leaves_foreign_positions():
    adapter = FakeAdapter([pos(1, profit=5.1), pos(2, profit=5.0), pos(3, magic=77, profit=20)])
    engine = DemoExecutionEngine(adapter)
    report = engine.process([])

    assert report["basket_harvest"]["complete"] is True
    assert [p["ticket"] for p in adapter.open_positions] == [3]
    assert report["submitted"] == 0


def test_default_basket_profit_target_is_ten():
    engine = DemoExecutionEngine(FakeAdapter())
    assert engine.basket_profit_target_usd == 10.0


def test_target_is_not_triggered_below_ten():
    adapter = FakeAdapter([pos(1, profit=4.9), pos(2, profit=4.9)])
    engine = DemoExecutionEngine(adapter)
    report = engine.process([])

    assert "basket_harvest" not in report
    assert len(adapter.open_positions) == 2


def test_failed_close_latches_harvest_and_blocks_new_entries_until_reconciled():
    adapter = FakeAdapter([pos(1, profit=10.2)], fail_close=True)
    engine = DemoExecutionEngine(adapter)
    report = engine.process([])

    assert report["basket_harvest"]["complete"] is False
    assert report["blocked"][0]["reason"] == "BASKET_HARVEST_PENDING"
    assert engine._harvest_pending is True


def test_harvest_is_demo_only():
    engine = DemoExecutionEngine(FakeAdapter([pos(1, profit=6.0)], mode="REAL"))
    with pytest.raises(RuntimeError, match="not DEMO"):
        engine.process([])



def test_pending_harvest_latch_is_restored_after_service_restart(tmp_path):
    journal = tmp_path / "execution_journal.jsonl"
    journal.write_text(
        '{"event":"BASKET_HARVEST_TRIGGERED"}\n'
        '{"event":"BASKET_HARVEST_PENDING","remaining_tickets":[77]}\n',
        encoding="utf-8",
    )

    engine = DemoExecutionEngine(FakeAdapter([pos(77)]), journal_path=str(journal))

    assert engine._harvest_pending is True


def test_completed_harvest_clears_restored_pending_latch(tmp_path):
    journal = tmp_path / "execution_journal.jsonl"
    journal.write_text(
        '{"event":"BASKET_HARVEST_TRIGGERED"}\n'
        '{"event":"BASKET_HARVEST_PENDING"}\n'
        '{"event":"BASKET_HARVEST_COMPLETE"}\n',
        encoding="utf-8",
    )

    engine = DemoExecutionEngine(FakeAdapter(), journal_path=str(journal))

    assert engine._harvest_pending is False



def test_stale_pending_latch_is_cleared_when_broker_has_no_kvr_positions(tmp_path):
    journal = tmp_path / "execution_journal.jsonl"
    journal.write_text(
        '{"event":"BASKET_HARVEST_TRIGGERED"}\n'
        '{"event":"BASKET_HARVEST_PENDING"}\n',
        encoding="utf-8",
    )

    engine = DemoExecutionEngine(FakeAdapter([pos(2, magic=999)]), journal_path=str(journal))

    assert engine._harvest_pending is False



def test_close_exception_keeps_harvest_latched_and_blocks_new_entries():
    adapter = FakeAdapter([pos(1, profit=32.2)])
    adapter._mt5.order_send = lambda request: (_ for _ in ()).throw(
        RuntimeError("simulated terminal transport failure")
    )
    engine = DemoExecutionEngine(adapter)

    report = engine.process([])

    assert report["basket_harvest"]["complete"] is False
    assert report["basket_harvest"]["entries_blocked"] is True
    assert report["basket_harvest"]["close_requests"][0]["error"].startswith(
        "CLOSE_EXCEPTION: RuntimeError:"
    )
    assert report["blocked"][0]["reason"] == "BASKET_HARVEST_PENDING"
    assert engine._harvest_pending is True
    assert [p["ticket"] for p in adapter.open_positions] == [1]


def test_position_reconciliation_exception_keeps_harvest_latched():
    adapter = FakeAdapter([pos(1, profit=32.2)])
    original_positions = adapter.positions
    calls = 0

    def fail_reconciliation():
        nonlocal calls
        calls += 1
        if calls >= 3:
            raise RuntimeError("simulated position snapshot failure")
        return original_positions()

    adapter.positions = fail_reconciliation
    engine = DemoExecutionEngine(adapter)

    report = engine.process([])

    assert report["basket_harvest"]["complete"] is False
    assert report["basket_harvest"]["entries_blocked"] is True
    assert "simulated position snapshot failure" in report["basket_harvest"]["reconciliation_error"]
    assert report["blocked"][0]["reason"] == "BASKET_HARVEST_PENDING"
    assert engine._harvest_pending is True



def test_global_loss_limit_closes_all_kvr_positions_and_leaves_foreign_positions(tmp_path):
    adapter = FakeAdapter([
        pos(1, profit=-12.0), pos(2, profit=-8.0),
        pos(3, magic=77, profit=-100.0),
    ])
    engine = DemoExecutionEngine(
        adapter, max_basket_loss_usd=20.0,
        journal_path=str(tmp_path / "loss_limit_monitor.jsonl"),
    )
    report = engine.manage_positions([])
    assert report["basket_harvest"]["complete"] is True
    assert report["basket_harvest"]["reason"] == "GLOBAL_FLOAT_LOSS_LIMIT_REACHED"
    assert report["basket_floating_pnl"] == -20.0
    assert [item["ticket"] for item in adapter.open_positions] == [3]


def test_global_loss_limit_triggers_from_entry_processing_too(tmp_path):
    adapter = FakeAdapter([pos(1, profit=-20.0)])
    engine = DemoExecutionEngine(
        adapter, max_basket_loss_usd=20.0,
        journal_path=str(tmp_path / "entry_processing_loss_limit.jsonl"),
    )
    report = engine.process([])
    assert report["basket_harvest"]["complete"] is True
    assert report["basket_harvest"]["reason"] == "GLOBAL_FLOAT_LOSS_LIMIT_REACHED"
    assert adapter.open_positions == []


def test_global_loss_limit_does_not_trigger_above_threshold(tmp_path):
    adapter = FakeAdapter([pos(1, profit=-19.99)])
    engine = DemoExecutionEngine(
        adapter, max_basket_loss_usd=20.0,
        journal_path=str(tmp_path / "above_loss_limit.jsonl"),
    )
    report = engine.manage_positions([])
    assert "basket_harvest" not in report
    assert len(adapter.open_positions) == 1


def test_default_basket_loss_limit_is_twenty():
    engine = DemoExecutionEngine(FakeAdapter())
    assert engine.max_basket_loss_usd == 20.0


def test_independent_monitor_harvests_at_thirty_without_scan_process(tmp_path):
    adapter = FakeAdapter([pos(1, profit=32.2), pos(2, magic=777, profit=50.0)])
    engine = DemoExecutionEngine(adapter, journal_path=str(tmp_path / "monitor.jsonl"))
    report = engine.manage_positions([])
    assert report["basket_harvest"]["complete"] is True
    assert report["basket_harvest"]["reason"] == "INDEPENDENT_GLOBAL_FLOAT_TARGET_REACHED"
    assert [item["ticket"] for item in adapter.open_positions] == [2]


def test_independent_monitor_retries_pending_harvest_and_never_submits_entries(tmp_path):
    adapter = FakeAdapter([pos(1, profit=32.2)], fail_close=True)
    engine = DemoExecutionEngine(adapter, journal_path=str(tmp_path / "retry.jsonl"))
    report = engine.manage_positions([])
    assert report["basket_harvest"]["complete"] is False
    assert report["entries_blocked"] is True
