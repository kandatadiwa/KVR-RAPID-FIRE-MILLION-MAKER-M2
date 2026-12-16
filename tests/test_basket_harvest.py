from __future__ import annotations

from kvr_rapid_fire.basket_harvest import IndependentBasketHarvester


class FakeBasketAdapter:
    def __init__(self, positions, *, fail_tickets=None, unavailable_history=False):
        self.open_positions = list(positions)
        self.fail_tickets = set(fail_tickets or [])
        self.raise_tickets = set()
        self.unavailable_history = unavailable_history
        self.closed = []
        self.mode = "DEMO"

    def tick(self, symbol):
        return {"bid": 100.0, "ask": 100.01}

    def account_snapshot(self):
        return {"trade_mode": self.mode}

    def positions(self):
        return list(self.open_positions)

    def close_position(self, ticket):
        if ticket in self.raise_tickets:
            raise RuntimeError("simulated transport failure")
        if ticket in self.fail_tickets:
            return {"success": False, "error": "simulated broker rejection"}
        position = next(p for p in self.open_positions if p["ticket"] == ticket)
        self.open_positions.remove(position)
        self.closed.append(ticket)
        return {"success": True, "ticket": ticket}

    def position_deals(self, position_id):
        if self.unavailable_history:
            return None
        return [{"profit": 2.1, "commission": -0.05, "swap": -0.05}]


def pos(ticket, symbol, profit, *, commission=-0.02, swap=0.0, side="BUY"):
    return {
        "ticket": ticket, "identifier": ticket, "symbol": symbol, "type": side,
        "profit": profit, "commission": commission, "swap": swap,
        "magic": 26112901,
    }


def test_harvests_only_symbol_that_reaches_net_target():
    adapter = FakeBasketAdapter([
        pos(1, "XAUUSD", 1.10), pos(2, "XAUUSD", 1.00),
        pos(3, "EURUSD", -1.50),
    ])
    report = IndependentBasketHarvester(adapter).manage()
    rows = {row["symbol"]: row for row in report["symbols"]}
    assert adapter.closed == [1, 2]
    assert rows["XAUUSD"]["harvest_status"] == "HARVESTED"
    assert rows["XAUUSD"]["completed_baskets"] == 1
    assert rows["EURUSD"]["harvest_status"] == "ACTIVE"
    assert rows["EURUSD"]["open_positions"] == 1


def test_net_target_includes_commission_and_swap():
    adapter = FakeBasketAdapter([pos(1, "GBPUSD", 2.03, commission=-0.02, swap=-0.02)])
    report = IndependentBasketHarvester(adapter).manage()
    assert adapter.closed == []
    assert report["symbols"][0]["floating_net_pnl"] == 1.99


def test_partial_close_failure_is_retried_without_losing_closed_position_id():
    adapter = FakeBasketAdapter([
        pos(1, "XAUUSD", 1.2), pos(2, "XAUUSD", 1.0),
    ], fail_tickets={2})
    engine = IndependentBasketHarvester(adapter)
    first = engine.manage()["symbols"][0]
    assert adapter.closed == [1]
    assert first["harvest_status"] == "CLOSE_PARTIAL_FAILURE"
    assert first["open_positions"] == 1
    adapter.fail_tickets.clear()
    second = engine.manage()["symbols"][0]
    assert second["harvest_status"] == "HARVESTED"
    assert second["completed_baskets"] == 1


def test_closed_basket_waits_for_actual_deal_reconciliation():
    adapter = FakeBasketAdapter([pos(1, "XAUUSD", 2.1)], unavailable_history=True)
    engine = IndependentBasketHarvester(adapter)
    first = engine.manage()["symbols"][0]
    assert first["harvest_status"] == "CLOSED_PENDING_RECONCILIATION"
    assert first["completed_baskets"] == 0
    adapter.unavailable_history = False
    second = engine.manage()["symbols"][0]
    assert second["harvest_status"] == "HARVESTED"
    assert second["realised_pnl"] == 2.0



def test_global_five_dollar_target_closes_all_symbols_without_cross_symbol_leakage():
    adapter = FakeBasketAdapter([
        pos(1, "XAUUSD", 1.45), pos(2, "EURUSD", 1.35),
        pos(3, "GBPUSD", 2.30),
    ])
    report = IndependentBasketHarvester(adapter).manage()
    assert sorted(adapter.closed) == [1, 2, 3]
    assert report["global_portfolio"]["harvest_status"] == "HARVESTED"
    assert report["global_portfolio"]["target_usd"] == 5.0
    assert report["global_portfolio"]["completed_global_harvests"] == 1
    assert all(row["open_positions"] == 0 for row in report["symbols"])


def test_global_target_ignores_previously_realised_symbol_harvests():
    adapter = FakeBasketAdapter([
        pos(2, "EURUSD", 1.60), pos(3, "GBPUSD", 1.45),
    ])
    journal = FakeJournal()
    journal.events.append({
        "event": "BASKET_HARVEST", "symbol": "XAUUSD", "realised_pnl": 2.10,
    })
    engine = IndependentBasketHarvester(adapter, journal=journal)
    report = engine.manage()
    assert adapter.closed == []
    assert report["global_portfolio"]["harvest_status"] == "ACTIVE"
    assert report["global_portfolio"]["floating_net_pnl"] == 3.01
    assert report["global_portfolio"]["combined_net_pnl"] == 3.01
    assert report["global_portfolio"]["completed_global_harvests"] == 0


def test_global_five_dollar_target_uses_only_current_open_position_net_pnl():
    adapter = FakeBasketAdapter([
        pos(2, "EURUSD", 3.00), pos(3, "GBPUSD", 2.30),
    ])
    journal = FakeJournal()
    journal.events.append({
        "event": "BASKET_HARVEST", "symbol": "XAUUSD", "realised_pnl": 20.00,
    })
    report = IndependentBasketHarvester(adapter, journal=journal).manage()
    assert sorted(adapter.closed) == [2, 3]
    assert report["global_portfolio"]["triggered_at_net_pnl"] == 5.26
    assert report["global_portfolio"]["completed_global_harvests"] == 1


def test_global_harvest_retries_partial_close_failures_without_reclosing_closed_tickets():
    adapter = FakeBasketAdapter([
        pos(1, "XAUUSD", 2.60), pos(2, "EURUSD", 2.50),
    ], fail_tickets={2})
    engine = IndependentBasketHarvester(adapter)
    first = engine.manage()["global_portfolio"]
    assert first["harvest_status"] == "CLOSE_PARTIAL_FAILURE"
    assert adapter.closed == [1]
    adapter.fail_tickets.clear()
    second = engine.manage()["global_portfolio"]
    assert second["harvest_status"] == "HARVESTED"
    assert adapter.closed == [1, 2]
    assert second["completed_global_harvests"] == 1


def test_global_harvest_waits_for_deal_history_reconciliation():
    adapter = FakeBasketAdapter([
        pos(1, "XAUUSD", 2.60), pos(2, "EURUSD", 2.50),
    ], unavailable_history=True)
    engine = IndependentBasketHarvester(adapter)
    first = engine.manage()["global_portfolio"]
    assert first["harvest_status"] == "CLOSED_PENDING_RECONCILIATION"
    assert first["completed_global_harvests"] == 0
    adapter.unavailable_history = False
    second = engine.manage()["global_portfolio"]
    assert second["harvest_status"] == "HARVESTED"
    assert second["completed_global_harvests"] == 1


def test_global_harvest_cycle_resets_after_successful_portfolio_close():
    adapter = FakeBasketAdapter([
        pos(1, "XAUUSD", 2.60), pos(2, "EURUSD", 2.50),
    ])
    engine = IndependentBasketHarvester(adapter)
    first = engine.manage()["global_portfolio"]
    assert first["harvest_status"] == "HARVESTED"
    assert first["realised_pnl_since_last_harvest"] == 0.0
    adapter.open_positions = [pos(3, "GBPUSD", 0.50)]
    second = engine.manage()["global_portfolio"]
    assert second["harvest_status"] == "ACTIVE"
    assert second["combined_net_pnl"] == 0.48

def test_real_account_is_rejected():
    adapter = FakeBasketAdapter([pos(1, "XAUUSD", 3.0)])
    adapter.mode = "REAL"
    try:
        IndependentBasketHarvester(adapter).manage()
    except RuntimeError as exc:
        assert "not DEMO" in str(exc)
    else:
        raise AssertionError("REAL account must be rejected")


def test_one_position_close_exception_does_not_abort_other_symbols():
    adapter = FakeBasketAdapter([
        pos(1, "XAUUSD", 1.2), pos(2, "XAUUSD", 1.0),
        pos(3, "EURUSD", 2.1),
    ])
    adapter.raise_tickets.add(1)
    report = IndependentBasketHarvester(adapter).manage()
    rows = {row["symbol"]: row for row in report["symbols"]}
    assert rows["XAUUSD"]["harvest_status"] == "CLOSE_PARTIAL_FAILURE"
    assert rows["EURUSD"]["harvest_status"] == "HARVESTED"
    assert adapter.closed == [2, 3]


class FakeJournal:
    def __init__(self):
        self.events = []

    def record(self, event, **fields):
        self.events.append({"event": event, **fields})

    def rows(self):
        return list(self.events)


def test_broker_closed_positions_are_pruned_before_the_next_basket():
    class HistoryAdapter(FakeBasketAdapter):
        def __init__(self, positions):
            super().__init__(positions)
            self.closed_ids = set()

        def position_is_fully_closed(self, position_id):
            return position_id in self.closed_ids

        def position_deals(self, position_id):
            if position_id in {1, 2}:
                return [{"profit": -5.0, "commission": 0.0, "swap": 0.0}]
            return [{"profit": 2.1, "commission": -0.05, "swap": -0.05}]

    adapter = HistoryAdapter([
        pos(1, "XAUUSD", 0.20), pos(2, "XAUUSD", 0.20),
    ])
    journal = FakeJournal()
    engine = IndependentBasketHarvester(adapter, journal=journal)

    first = engine.manage()["symbols"][0]
    assert first["position_ids"] == [1, 2]
    assert first["harvest_status"] == "ACTIVE"

    # Broker SL/TP closes the first pair; a new pair is already open when
    # the next harvester poll runs. Historical losses must be pruned.
    adapter.closed_ids.update({1, 2})
    adapter.open_positions = [
        pos(3, "XAUUSD", 1.20), pos(4, "XAUUSD", 1.10),
    ]
    second = engine.manage()["symbols"][0]
    assert second["position_ids"] == [3, 4]
    assert second["harvest_status"] == "HARVESTED"

    harvest = [row for row in journal.events if row["event"] == "BASKET_HARVEST"][-1]
    exits = [row for row in journal.events if row["event"] == "POSITION_EXIT_RECONCILED"]
    assert {row["position_id"] for row in exits} == {1, 2, 3, 4}
    broker_exits = [
        row for row in exits
        if row.get("reason") == "BROKER_CLOSED_BEFORE_BASKET_HARVEST"
    ]
    harvested_exits = [
        row for row in exits if row.get("reason") == "KVR_BASKET_HARVEST"
    ]
    assert {row["position_id"] for row in broker_exits} == {1, 2}
    assert {row["position_id"] for row in harvested_exits} == {3, 4}
    assert harvest["position_count"] == 2
    assert harvest["realised_pnl"] == 4.0


def test_harvest_journal_records_excursion_and_time_to_target():
    adapter = FakeBasketAdapter([pos(1, "XAUUSD", 2.1)])
    journal = FakeJournal()
    report = IndependentBasketHarvester(adapter, journal=journal).manage()
    row = report["symbols"][0]
    assert row["harvest_status"] == "HARVESTED"
    event = next(row for row in journal.events if row["event"] == "BASKET_HARVEST")
    assert event["event"] == "BASKET_HARVEST"
    assert any(row["event"] == "POSITION_CLOSE_ACCEPTED" for row in journal.events)
    assert event["realised_pnl"] == 2.0
    assert event["max_favorable_excursion"] >= 2.0
    assert event["time_to_target_seconds"] is not None


def test_per_symbol_realised_totals_restore_from_persistent_journal(tmp_path):
    from kvr_rapid_fire.execution_journal import ExecutionJournal

    journal = ExecutionJournal(str(tmp_path / "journal.jsonl"))
    journal.record("BASKET_HARVEST", symbol="XAUUSD", realised_pnl=2.15)
    journal.record("BASKET_HARVEST", symbol="XAUUSD", realised_pnl=1.95)
    report = IndependentBasketHarvester(
        FakeBasketAdapter([]), journal=journal
    ).manage(["XAUUSD"])
    row = report["symbols"][0]
    assert row["completed_baskets"] == 2
    assert row["realised_pnl"] == 4.1
    assert row["harvest_status"] == "HARVESTED"



def test_harvester_never_closes_manual_or_other_ea_positions():
    kvr = pos(1, "XAUUSD", 2.2)
    manual = {**pos(2, "XAUUSD", 8.0), "magic": 0}
    other_ea = {**pos(3, "EURUSD", 8.0), "magic": 123456}
    unknown = pos(4, "GBPUSD", 8.0)
    unknown.pop("magic")
    adapter = FakeBasketAdapter([kvr, manual, other_ea, unknown])

    report = IndependentBasketHarvester(adapter).manage()

    assert adapter.closed == [1]
    assert {p["ticket"] for p in adapter.open_positions} == {2, 3, 4}
    assert report["symbols"][0]["symbol"] == "XAUUSD"
    assert report["symbols"][0]["harvest_status"] == "HARVESTED"



def test_delayed_position_identity_is_recovered_from_entry_deal_ticket():
    class DelayedIdentityAdapter(FakeBasketAdapter):
        def position_id_for_deal(self, deal_ticket):
            return 505 if deal_ticket == 9005 else None

    adapter = DelayedIdentityAdapter([])
    journal = FakeJournal()
    journal.events.append({
        "event": "ENTRY", "position_id": None, "deal_ticket": 9005,
        "engine": "C", "setup_id": "c-setup-1",
    })
    harvester = IndependentBasketHarvester(adapter, journal=journal)

    attribution = harvester._entry_attribution(505)
    assert attribution == {"engine": "C", "setup_id": "c-setup-1"}
