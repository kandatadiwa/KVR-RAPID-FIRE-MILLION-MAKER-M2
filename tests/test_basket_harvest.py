from __future__ import annotations

import json

from kvr_rapid_fire.basket_harvest import (
    PerSymbolBasketHarvester,
    summarize_basket_journal,
)


class FakeBasketAdapter:
    def __init__(self, positions):
        self.open_positions = list(positions)
        self.symbols = sorted({p["symbol"] for p in positions})
        self.closed = []
        self.realised = {}
        self.fail_tickets = set()

    def account_snapshot(self):
        return {"trade_mode": "DEMO", "currency": "USD"}

    def positions(self):
        return list(self.open_positions)

    def market_watch_symbols(self):
        return self.symbols

    def tick(self, symbol):
        return {"bid": 99.99, "ask": 100.01}

    def symbol_info(self, symbol):
        return {"point": 0.01}

    def calculate_profit(self, direction, symbol, volume, entry, exit_price):
        return (
            (exit_price - entry) * volume * 100
            if direction == "BUY"
            else (entry - exit_price) * volume * 100
        )

    def close_position(self, position):
        ticket = position["ticket"]
        if ticket in self.fail_tickets:
            return {"success": False, "error": "SIMULATED_BROKER_REJECT"}
        self.closed.append(ticket)
        self.realised[position["symbol"]] = self.realised.get(position["symbol"], 0.0) + (
            position.get("profit", 0.0)
            + position.get("swap", 0.0)
            + position.get("commission", 0.0)
        )
        self.open_positions = [p for p in self.open_positions if p["ticket"] != ticket]
        return {"success": True, "slippage_points": -0.5}

    def realised_net_for_symbol(self, symbol):
        return self.realised.get(symbol, 0.0)


def position(ticket, symbol, profit, *, swap=0.0, commission=0.0, side="BUY"):
    return {
        "ticket": ticket, "symbol": symbol, "type": side, "volume": 0.01,
        "profit": profit, "swap": swap, "commission": commission,
    }


def test_harvests_profitable_symbol_without_touching_losing_symbol(tmp_path):
    adapter = FakeBasketAdapter([
        position(1, "XAUUSD", 2.30, commission=-0.20),
        position(2, "EURUSD", -1.50),
    ])
    manager = PerSymbolBasketHarvester(2.0, tmp_path / "baskets.jsonl")

    report = manager.process(adapter)
    by_symbol = {item["symbol"]: item for item in report["baskets"]}

    assert adapter.closed == [1]
    assert by_symbol["XAUUSD"]["harvest_status"] == "HARVESTED"
    assert by_symbol["XAUUSD"]["floating_net_pnl"] == 0.0
    assert by_symbol["XAUUSD"]["last_basket_realised_pnl"] == 2.10
    assert by_symbol["XAUUSD"]["realised_pnl"] == 2.10
    assert by_symbol["XAUUSD"]["completed_baskets"] == 1
    assert by_symbol["EURUSD"]["harvest_status"] == "ACTIVE"
    assert by_symbol["EURUSD"]["floating_net_pnl"] == -1.50
    assert adapter.open_positions == [position(2, "EURUSD", -1.50)]


def test_net_target_includes_swap_and_commission():
    adapter = FakeBasketAdapter([
        position(1, "GBPUSD", 2.25, swap=-0.05, commission=-0.25),
    ])
    report = PerSymbolBasketHarvester(2.0).process(adapter)
    basket = report["baskets"][0]

    assert basket["floating_net_pnl"] == 1.95
    assert basket["harvest_status"] == "ACTIVE"
    assert adapter.closed == []


def test_partial_close_failure_retries_without_losing_harvest_state(tmp_path):
    adapter = FakeBasketAdapter([
        position(1, "XAUUSD", 1.20),
        position(2, "XAUUSD", 1.10),
    ])
    adapter.fail_tickets.add(2)
    manager = PerSymbolBasketHarvester(2.0, tmp_path / "baskets.jsonl")

    first = manager.process(adapter)
    assert first["harvesting_symbols"] == ["XAUUSD"]
    assert first["baskets"][0]["harvest_status"] == "CLOSE_PARTIAL_FAILURE"
    assert [p["ticket"] for p in adapter.open_positions] == [2]

    adapter.fail_tickets.clear()
    second = manager.process(adapter)
    basket = second["baskets"][0]
    assert basket["harvest_status"] == "HARVESTED"
    assert basket["open_positions"] == 0
    assert basket["completed_baskets"] == 1
    assert second["harvesting_symbols"] == []
    assert adapter.open_positions == []


def test_real_account_is_rejected_before_any_close():
    adapter = FakeBasketAdapter([position(1, "XAUUSD", 3.0)])
    adapter.account_snapshot = lambda: {"trade_mode": "REAL"}

    try:
        PerSymbolBasketHarvester().process(adapter)
    except RuntimeError as exc:
        assert "not DEMO" in str(exc)
    else:
        raise AssertionError("REAL account must be rejected")
    assert adapter.closed == []


def test_completed_basket_journal_survives_manager_restart(tmp_path):
    journal = tmp_path / "basket-harvest.jsonl"
    adapter = FakeBasketAdapter([position(1, "XAUUSD", 2.40, commission=-0.20)])
    manager = PerSymbolBasketHarvester(journal_path=journal)
    manager.record_entry_context("XAUUSD", {
        "direction": "BUY",
        "ema9": 2350.0,
        "ema21": 2349.0,
        "entry_vs_ema9_atr": 0.18,
    })
    manager.process(adapter)

    restarted = PerSymbolBasketHarvester(journal_path=journal)
    report = restarted.process(adapter)
    basket = next(item for item in report["baskets"] if item["symbol"] == "XAUUSD")

    assert basket["completed_baskets"] == 1
    assert basket["realised_pnl"] == 2.20
    assert basket["last_basket_realised_pnl"] == 2.20
    assert len(journal.read_text(encoding="utf-8").splitlines()) == 1
    record = json.loads(journal.read_text(encoding="utf-8"))
    assert record["mfe_net_pnl"] == 2.20
    assert record["mae_net_pnl"] == 0.0
    assert record["time_to_target_seconds"] >= 0.0
    assert record["realised_minus_trigger_pnl"] == 0.0
    assert record["entry_contexts"][0]["ema9"] == 2350.0
    assert record["entry_contexts"][0]["entry_vs_ema9_atr"] == 0.18
    assert abs(record["spread_points_at_trigger"] - 2.0) < 1e-6
    assert abs(record["spread_cost_estimate_usd"] - 0.01) < 1e-6
    assert record["close_slippage_points"] == -0.5

    summary = summarize_basket_journal(journal)
    assert summary["completed_baskets"] == 1
    assert summary["remaining_to_target"] == 499
    assert summary["win_rate"] == 1.0
    assert summary["expectancy_usd"] == 2.2
    assert summary["research_status"] == "COLLECTING_DEMO_BASKETS"


def test_new_symbol_basket_can_start_after_previous_basket_is_reset(tmp_path):
    adapter = FakeBasketAdapter([position(1, "XAUUSD", 2.30, commission=-0.20)])
    manager = PerSymbolBasketHarvester(
        journal_path=tmp_path / "basket-harvest.jsonl"
    )
    first = manager.process(adapter)
    assert first["baskets"][0]["harvest_status"] == "HARVESTED"

    adapter.open_positions.append(position(2, "XAUUSD", 0.40))
    second = manager.process(adapter)
    basket = next(item for item in second["baskets"] if item["symbol"] == "XAUUSD")
    assert basket["harvest_status"] == "ACTIVE"
    assert basket["open_positions"] == 1
    assert basket["completed_baskets"] == 1
    assert basket["realised_pnl"] == 2.10


def test_actual_realised_net_below_target_is_reported_not_hidden(tmp_path):
    adapter = FakeBasketAdapter([position(1, "EURUSD", 2.30)])
    adapter.realised_net_for_symbol = lambda symbol: 1.84
    report = PerSymbolBasketHarvester(
        journal_path=tmp_path / "basket-harvest.jsonl"
    ).process(adapter)
    basket = report["baskets"][0]

    assert basket["harvest_status"] == "HARVESTED_BELOW_TARGET"
    assert basket["last_basket_realised_pnl"] == 1.84
    assert basket["completed_baskets"] == 1
