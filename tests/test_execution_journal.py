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



def test_journal_summary_reports_independent_engine_performance(tmp_path):
    journal = ExecutionJournal(str(tmp_path / "journal.jsonl"))
    journal.record("SIGNAL", engine_id="EMA_TREND_PULLBACK_V1", symbol="XAUUSD")
    journal.record("ENTRY_BLOCKED", engine_id="EMA_TREND_PULLBACK_V1", symbol="XAUUSD")
    journal.record("ORDER_ACCEPTED", engine_id="EMA_TREND_PULLBACK_V1", fill_confirmed=True)
    journal.record("ENTRY", engine_id="EMA_TREND_PULLBACK_V1", symbol="XAUUSD")
    journal.record("ENTRY", engine_id="EMA_TREND_PULLBACK_V1", symbol="EURUSD")
    journal.record("SIGNAL", engine_id="LSRC_C1_RESEARCH", symbol="XAUUSD")
    journal.record("ENTRY_BLOCKED", engine_id="LSRC_C1_RESEARCH", symbol="XAUUSD")
    journal.record("ENTRY", engine_id="LSRC_C1_RESEARCH", symbol="XAUUSD")
    journal.record(
        "BASKET_HARVEST", engine_id="EMA_TREND_PULLBACK_V1",
        symbol="XAUUSD", position_count=2, realised_pnl=2.0,
    )
    journal.record(
        "BASKET_HARVEST", engine_id="EMA_TREND_PULLBACK_V1",
        symbol="EURUSD", position_count=2, realised_pnl=-1.0,
    )
    journal.record(
        "BASKET_HARVEST", engine_id="LSRC_C1_RESEARCH",
        symbol="XAUUSD", position_count=1, realised_pnl=3.0,
    )

    report = journal.summary()
    ema = report["engine_performance"]["EMA_TREND_PULLBACK_V1"]
    lsrc = report["engine_performance"]["LSRC_C1_RESEARCH"]
    assert ema["signal_count"] == 1
    assert ema["entry_blocked_count"] == 1
    assert ema["order_accepted_count"] == 1
    assert ema["confirmed_fill_count"] == 1
    assert ema["entry_count"] == 2
    assert ema["completed_baskets"] == 2
    assert ema["completed_positions"] == 4
    assert ema["realised_net_pnl"] == 1.0
    assert ema["win_rate"] == 0.5
    assert ema["expectancy"] == 0.5
    assert ema["profit_factor"] == 2.0
    assert ema["max_realised_drawdown"] == 1.0
    assert lsrc["signal_count"] == 1
    assert lsrc["entry_blocked_count"] == 1
    assert lsrc["order_accepted_count"] == 0
    assert lsrc["entry_count"] == 1
    assert lsrc["completed_positions"] == 1
    assert lsrc["realised_net_pnl"] == 3.0
    assert lsrc["win_rate"] == 1.0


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
