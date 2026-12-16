from __future__ import annotations

import time

import pytest

from kvr_rapid_fire.execution import DemoExecutionEngine


class FakeExecutionAdapter:
    def __init__(self, mode="DEMO", positions=None, fail_tick_symbols=None):
        self.mode = mode
        self.open_positions = positions or []
        self.fail_tick_symbols = set(fail_tick_symbols or [])
        self.sent = []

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
    engine = DemoExecutionEngine(adapter, risk_per_trade=1.0, max_total_open_risk=5.0)
    report = engine.process([candidate("EURUSD"), candidate("XAUUSD", "SELL")])

    assert report["submitted"] == 4
    assert report["setups_completed"] == 2
    assert {order["symbol"] for order in report["orders"]} == {"EURUSD", "XAUUSD"}
    assert len(adapter.sent) == 4
    for symbol in {"EURUSD", "XAUUSD"}:
        legs = [
            order["setup_leg"] for order in report["orders"]
            if order["symbol"] == symbol
        ]
        assert legs == [1, 2]


def test_second_setup_leg_failure_rolls_back_first_leg():
    class FailSecondLegAdapter(FakeExecutionAdapter):
        def submit_market_order(self, **kwargs):
            if len(self.sent) == 1:
                self.sent.append(kwargs)
                return {"success": False, "error": "simulated second-leg rejection"}
            return super().submit_market_order(**kwargs)

        def close_position(self, ticket):
            return {"success": True, "ticket": ticket}

    adapter = FailSecondLegAdapter()
    report = DemoExecutionEngine(adapter).process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["orders"] == []
    assert report["open_positions_after_cycle"] == 0
    assert report["blocked"][0]["reason"].startswith(
        "TWO_POSITION_SETUP_NOT_COMPLETED"
    )


def test_engine_blocks_real_account():
    engine = DemoExecutionEngine(FakeExecutionAdapter(mode="REAL"))
    with pytest.raises(RuntimeError, match="not DEMO"):
        engine.process([candidate("EURUSD")])


def test_engine_rejects_minimum_volume_when_fixed_dollar_risk_is_exceeded():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter, risk_per_trade=0.01, max_total_open_risk=1.0)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "BROKER_MINIMUM_VOLUME_EXCEEDS_PER_TRADE_RISK"
    assert adapter.sent == []


def test_engine_allows_multiple_positions_on_same_asset_below_per_asset_cap():
    existing = [{
        "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = DemoExecutionEngine(adapter, max_positions_per_asset=2)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "MAX_POSITIONS_PER_ASSET_REACHED"


def test_engine_blocks_account_with_unprotected_open_position():
    existing = [{
        "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 0.0, "tp": 101.0,
    }]
    engine = DemoExecutionEngine(FakeExecutionAdapter(positions=existing))
    report = engine.process([candidate("XAUUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "OPEN_POSITION_HAS_NO_VERIFIABLE_STOP"



def test_one_asset_execution_error_does_not_block_other_market_watch_assets():
    adapter = FakeExecutionAdapter(fail_tick_symbols={"XAUUSD"})
    engine = DemoExecutionEngine(adapter)
    report = engine.process([candidate("XAUUSD"), candidate("GBPUSD")])

    assert report["submitted"] == 2
    assert {order["symbol"] for order in report["orders"]} == {"GBPUSD"}
    assert report["blocked"][0]["symbol"] == "XAUUSD"
    assert "simulated tick failure" in report["blocked"][0]["reason"]


def test_pending_orders_block_new_automated_entries():
    adapter = FakeExecutionAdapter()
    adapter.pending_orders = lambda: [{"symbol": "GBPUSD", "ticket": 55}]
    engine = DemoExecutionEngine(adapter)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["pending_orders"] == 1
    assert report["blocked"][0]["reason"] == "PENDING_ORDERS_PRESENT_UNASSESSED"


def test_engine_rechecks_live_spread_before_order_submission():
    adapter = FakeExecutionAdapter()
    adapter.tick = lambda symbol: {
        "ask": 101.0, "bid": 100.0, "time_msc": int(time.time() * 1000)
    }
    engine = DemoExecutionEngine(adapter, max_spread_atr_fraction=0.15)
    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "LIVE_SPREAD_TOO_HIGH_RELATIVE_TO_ATR"
    assert adapter.sent == []


def test_engine_caps_each_asset_at_two_open_positions_independently():
    existing = [
        {
            "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
            "price_open": 100.0, "sl": 99.5, "tp": 101.0,
        }
        for _ in range(2)
    ]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = DemoExecutionEngine(adapter, max_positions_per_asset=2)
    report = engine.process([candidate("EURUSD"), candidate("XAUUSD")])

    assert report["submitted"] == 2
    assert {order["symbol"] for order in report["orders"]} == {"XAUUSD"}
    assert sum(
        item["symbol"] == "EURUSD"
        and item["reason"] == "MAX_POSITIONS_PER_ASSET_REACHED"
        for item in report["blocked"]
    ) == 1



def test_engine_never_exceeds_six_total_positions_across_candidate_batch():
    existing = [
        {
            "symbol": symbol, "type": "BUY", "volume": 0.01,
            "price_open": 100.0, "sl": 99.5, "tp": 101.0,
        }
        for symbol, count in (("EURUSD", 2), ("GBPUSD", 2), ("XAUUSD", 1))
        for _ in range(count)
    ]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = DemoExecutionEngine(adapter, max_total_open_positions=6)
    report = engine.process([
        candidate("EURUSD", signal_time=201),
        candidate("GBPUSD", signal_time=202),
    ])

    assert report["submitted"] == 0
    assert report["open_positions_after_cycle"] == 5
    assert len(adapter.sent) == 0
    assert report["blocked"][0]["reason"] == "INSUFFICIENT_ACCOUNT_SLOTS_FOR_TWO_POSITION_SETUP"


def test_engine_blocks_all_new_entries_when_six_positions_already_open():
    existing = [
        {
            "symbol": symbol, "type": "BUY", "volume": 0.01,
            "price_open": 100.0, "sl": 99.5, "tp": 101.0,
        }
        for symbol in ("EURUSD", "EURUSD", "GBPUSD", "GBPUSD", "XAUUSD", "XAUUSD")
    ]
    adapter = FakeExecutionAdapter(positions=existing)
    report = DemoExecutionEngine(adapter).process([candidate("XAUUSD")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "INSUFFICIENT_ACCOUNT_SLOTS_FOR_TWO_POSITION_SETUP"
    assert adapter.sent == []


def test_engine_rejects_configuration_that_raises_hard_position_caps():
    with pytest.raises(ValueError, match="2-per-symbol / 6-total"):
        DemoExecutionEngine(FakeExecutionAdapter(), max_positions_per_asset=3)
    with pytest.raises(ValueError, match="2-per-symbol / 6-total"):
        DemoExecutionEngine(FakeExecutionAdapter(), max_total_open_positions=7)

def test_deriv_synthetics_are_outside_the_three_asset_universe():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter)
    report = engine.process([
        candidate("Boom 1000 Index", "BUY"),
        candidate("Crash 1000 Index", "SELL", 101),
        candidate("Volatility 75 Index", "BUY", 102),
    ])

    assert report["submitted"] == 0
    assert len(report["blocked"]) == 3
    assert all(
        item["reason"] == "SYMBOL_NOT_IN_APPROVED_TRADING_UNIVERSE"
        for item in report["blocked"]
    )
    assert adapter.sent == []


def test_opposite_direction_is_blocked_when_symbol_basket_is_open():
    existing = [{
        "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0,
    }]
    adapter = FakeExecutionAdapter(positions=existing)
    engine = DemoExecutionEngine(adapter)
    report = engine.process([candidate("EURUSD", "SELL")])
    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == (
        "OPPOSITE_DIRECTION_POSITION_ALREADY_OPEN"
    )


def test_symbol_reservation_blocks_new_setup_while_mt5_position_snapshot_lags():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter)

    first = engine.process([candidate("EURUSD", signal_time=501)])
    assert first["submitted"] == 2

    # Simulate order acknowledgements arriving before MT5 exposes positions.
    second = engine.process([candidate("EURUSD", signal_time=502)])
    assert second["submitted"] == 0
    assert second["blocked"][0]["reason"] == (
        "SYMBOL_BASKET_RESERVED_PENDING_BROKER_RECONCILIATION"
    )
    assert len(adapter.sent) == 2


def test_symbol_reservation_releases_only_after_open_then_confirmed_flat():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter)

    first = engine.process([candidate("EURUSD", signal_time=601)])
    assert first["submitted"] == 2

    adapter.open_positions = [
        {
            "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
            "price_open": 100.0, "sl": 99.5, "tp": 101.0,
        },
        {
            "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
            "price_open": 100.0, "sl": 99.5, "tp": 101.0,
        },
    ]
    while_open = engine.process([candidate("EURUSD", signal_time=602)])
    assert while_open["submitted"] == 0
    assert while_open["blocked"][0]["reason"] == (
        "SYMBOL_BASKET_RESERVED_PENDING_BROKER_RECONCILIATION"
    )

    adapter.open_positions = []
    after_flat = engine.process([candidate("EURUSD", signal_time=603)])
    assert after_flat["submitted"] == 2


def test_symbol_reservation_is_not_released_while_close_reconciliation_is_pending():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter)
    assert engine.process([candidate("GBPUSD", signal_time=701)])["submitted"] == 2
    adapter.open_positions = [{
        "symbol": "GBPUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0,
    }]
    engine.process([candidate("GBPUSD", signal_time=702)])
    adapter.open_positions = []

    pending = engine.process(
        [candidate("GBPUSD", signal_time=703)],
        blocked_symbols={"GBPUSD"},
    )
    assert pending["submitted"] == 0
    assert pending["blocked"][0]["reason"] == (
        "PREVIOUS_BASKET_AWAITING_BROKER_RECONCILIATION"
    )

    released = engine.process([candidate("GBPUSD", signal_time=704)])
    assert released["submitted"] == 2


def test_entries_wait_until_previous_basket_deal_history_is_reconciled():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter)
    report = engine.process(
        [candidate("XAUUSD")],
        blocked_symbols={"XAUUSD"},
    )
    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == (
        "PREVIOUS_BASKET_AWAITING_BROKER_RECONCILIATION"
    )
    assert adapter.sent == []


class FakeJournal:
    def __init__(self):
        self.events = []

    def record(self, event, **fields):
        self.events.append({"event": event, **fields})


def test_successful_entry_records_ema_spread_and_slippage_diagnostics():
    adapter = FakeExecutionAdapter()
    journal = FakeJournal()
    setup = candidate("EURUSD")
    setup.update({"ema9": 100.0, "ema21": 99.8, "ema50": 99.5, "score": 8.0})
    report = DemoExecutionEngine(adapter, journal=journal).process([setup])
    assert report["submitted"] == 2
    event = next(row for row in journal.events if row["event"] == "ENTRY")
    assert event["event"] == "ENTRY"
    assert event["symbol"] == "EURUSD"
    assert event["ema9_touch_distance_atr"] is not None
    assert event["spread_cost_usd"] is not None



def test_engine_blocks_symbols_outside_approved_universe():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter)
    report = engine.process([candidate("AAPL.OQ")])

    assert report["submitted"] == 0
    assert report["blocked"][0]["reason"] == "SYMBOL_NOT_IN_APPROVED_TRADING_UNIVERSE"
    assert adapter.sent == []


def test_repeated_ready_signal_is_reported_instead_of_silently_skipped():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(adapter)
    setup = candidate("EURUSD", signal_time=777)

    first = engine.process([setup])
    second = engine.process([setup])

    assert first["submitted"] == 2
    assert second["submitted"] == 0
    assert second["blocked"] == [{
        "symbol": "EURUSD",
        "reason": "SYMBOL_BASKET_RESERVED_PENDING_BROKER_RECONCILIATION",
    }]
    assert len(adapter.sent) == 2


def test_selected_lot_is_not_silently_changed_when_risk_is_too_high():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(
        adapter,
        risk_per_trade=4.0,
        max_total_open_risk=15.0,
        requested_volume=0.8,
    )

    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert report["orders"] == []
    assert report["blocked"] == [{
        "symbol": "EURUSD",
        "reason": "SELECTED_LOT_EXCEEDS_PER_POSITION_RISK_CAP",
    }]
    assert adapter.sent == []


def test_selected_lot_is_kept_when_it_fits_risk_cap():
    adapter = FakeExecutionAdapter()
    engine = DemoExecutionEngine(
        adapter,
        risk_per_trade=5.0,
        max_total_open_risk=15.0,
        requested_volume=0.8,
    )

    report = engine.process([candidate("EURUSD")])

    assert report["submitted"] == 2
    assert [order["volume"] for order in report["orders"]] == [0.8, 0.8]
    assert all(order["lot_fallback_used"] is False for order in report["orders"])



def test_partial_setup_journals_accepted_first_leg_and_rollback_close():
    class Journal:
        def __init__(self):
            self.events = []

        def record(self, event, **fields):
            self.events.append({"event": event, **fields})

    class FailSecondLegAdapter(FakeExecutionAdapter):
        def submit_market_order(self, **kwargs):
            if len(self.sent) == 1:
                self.sent.append(kwargs)
                return {"success": False, "error": "second leg rejected"}
            return super().submit_market_order(**kwargs)

        def close_position(self, ticket):
            return {"success": True, "ticket": ticket, "deal": 9001}

    journal = Journal()
    adapter = FailSecondLegAdapter()
    report = DemoExecutionEngine(adapter, journal=journal).process([candidate("EURUSD")])

    assert report["submitted"] == 0
    assert [row["event"] for row in journal.events] == [
        "ORDER_ACCEPTED", "ROLLBACK_CLOSE_ACCEPTED"
    ]
    assert journal.events[0]["ticket"] == 1001
    assert journal.events[1]["close_deal_ticket"] == 9001


def test_fast_harvested_basket_releases_from_deal_history_without_position_snapshot():
    class FastClosedDealAdapter(FakeExecutionAdapter):
        def submit_market_order(self, **kwargs):
            result = super().submit_market_order(**kwargs)
            result["deal_ticket"] = 5000 + len(self.sent)
            return result

        def position_id_for_deal(self, deal_ticket):
            return deal_ticket + 10000

        def position_is_fully_closed(self, position_id):
            return True

    adapter = FastClosedDealAdapter()
    engine = DemoExecutionEngine(adapter)

    first = engine.process([candidate("EURUSD", signal_time=801)])
    assert first["submitted"] == 2
    assert adapter.open_positions == []

    # Both legs opened and were harvested between scans; positions_get never
    # exposed them, but broker deal history confirms both are fully closed.
    second = engine.process([candidate("EURUSD", signal_time=802)])
    assert second["submitted"] == 2
    assert len(adapter.sent) == 4



def test_observed_flat_snapshot_releases_reservation_when_deal_history_lags():
    class HistoryLagAdapter(FakeExecutionAdapter):
        def submit_market_order(self, **kwargs):
            result = super().submit_market_order(**kwargs)
            result["deal_ticket"] = result["ticket"] + 5000
            return result

        def position_id_for_deal(self, deal_ticket):
            return None

        def position_is_fully_closed(self, position_id):
            return None

    adapter = HistoryLagAdapter()
    engine = DemoExecutionEngine(adapter)
    assert engine.process([candidate("EURUSD", signal_time=801)])["submitted"] == 2

    adapter.open_positions = [{
        "symbol": "EURUSD", "type": "BUY", "volume": 0.01,
        "price_open": 100.0, "sl": 99.5, "tp": 101.0,
    }]
    engine.process([candidate("EURUSD", signal_time=802)])
    adapter.open_positions = []

    released = engine.process([candidate("EURUSD", signal_time=803)])
    assert released["submitted"] == 2
