from __future__ import annotations

from kvr_rapid_fire.execution_journal import ExecutionJournal


def test_journal_appends_events_and_exports_csv(tmp_path):
    journal = ExecutionJournal(str(tmp_path / "journal.jsonl"))
    journal.record("ENTRY", symbol="XAUUSD", spread_cost_usd=0.12)
    journal.record(
        "BASKET_HARVEST",
        symbol="XAUUSD",
        realised_pnl=2.05,
        time_to_target_seconds=18.0,
    )

    rows = journal.rows()
    assert len(rows) == 2
    assert rows[0]["symbol"] == "XAUUSD"
    assert "spread_cost_usd" in journal.export_csv()


def test_journal_summary_calculates_basket_statistics(tmp_path):
    journal = ExecutionJournal(str(tmp_path / "journal.jsonl"))
    for value, timestamp in zip(
        (2.0, 2.2, -1.0),
        ("2026-12-08T10:00:00+00:00", "2026-12-08T11:00:00+00:00", "2026-12-08T12:00:00+00:00"),
        strict=True,
    ):
        journal.record(
            "BASKET_HARVEST", realised_pnl=value, position_count=2,
            time_to_target_seconds=10, recorded_at=timestamp,
        )
    journal.record("ENTRY", spread_cost_usd=0.1, slippage_cost_usd=0.02)

    report = journal.summary()
    assert report["completed_baskets"] == 3
    assert report["completed_positions"] == 6
    assert report["remaining_to_target"] == 494
    assert report["win_rate"] == 2 / 3
    assert round(report["expectancy"], 4) == 1.0667
    assert report["max_realised_drawdown"] == 1.0
    assert report["average_spread_cost_usd"] == 0.1
    assert report["average_slippage_cost_usd"] == 0.02
    assert report["harvest_frequency_per_hour"] == 1.5



def test_journal_summary_counts_signal_rejections_and_position_closes(tmp_path):
    journal = ExecutionJournal(str(tmp_path / "journal.jsonl"))
    journal.record("SIGNAL", symbol="XAUUSD", signal_bar_time=123)
    journal.record("ENTRY_BLOCKED", symbol="EURUSD", reason="SPREAD_TOO_HIGH")
    journal.record("ORDER_ACCEPTED", symbol="XAUUSD", fill_confirmed=True)
    journal.record("ENTRY", symbol="XAUUSD", fill_confirmed=True)
    journal.record("POSITION_CLOSE_ACCEPTED", symbol="XAUUSD", ticket=77)
    journal.record("SCAN_ERROR", symbol="GBPUSD", error="history unavailable")
    journal.record("BASKET_HARVEST", symbol="XAUUSD", position_count=2, realised_pnl=1.8)

    report = journal.summary()

    assert report["signal_count"] == 1
    assert report["entry_blocked_count"] == 1
    assert report["entry_count"] == 1
    assert report["order_accepted_count"] == 1
    assert report["confirmed_fill_count"] == 1
    assert report["position_close_event_count"] == 1
    assert report["scan_error_count"] == 1
    assert report["completed_positions"] == 2
    assert report["remaining_to_target"] == 498


def test_journal_summary_ranks_only_realised_engine_attribution(tmp_path):
    journal = ExecutionJournal(str(tmp_path / "journal.jsonl"))
    journal.record(
        "POSITION_EXIT_RECONCILED", symbol="EURUSD", position_id=101,
        realised_pnl=0.75, engine="B", setup_id="b-1",
    )
    journal.record(
        "POSITION_EXIT_RECONCILED", symbol="EURUSD", position_id=102,
        realised_pnl=0.75, engine="B", setup_id="b-1",
    )
    journal.record(
        "BASKET_HARVEST", symbol="EURUSD", position_count=2, realised_pnl=1.5,
        engine_realised_pnl={"B": 1.5},
    )
    journal.record(
        "POSITION_EXIT_RECONCILED", symbol="GBPUSD", position_id=201,
        realised_pnl=-0.5, engine="A", setup_id="a-1",
    )
    journal.record(
        "BASKET_HARVEST", symbol="GBPUSD", position_count=1, realised_pnl=-0.5,
        engine_realised_pnl={"A": -0.5},
    )
    report = journal.summary()
    assert report["engine_performance"]["B"]["completed_baskets"] == 1
    assert report["engine_performance"]["B"]["completed_trades"] == 2
    assert report["engine_performance"]["B"]["realised_net_pnl"] == 1.5
    assert report["engine_performance"]["B"]["win_rate"] == 1.0
    assert report["engine_performance"]["A"]["completed_trades"] == 1
    assert report["engine_performance"]["A"]["realised_net_pnl"] == -0.5
    assert report["engine_performance"]["C"]["completed_baskets"] == 0
