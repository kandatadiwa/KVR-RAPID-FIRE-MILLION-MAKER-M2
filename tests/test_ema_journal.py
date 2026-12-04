from kvr_rapid_fire.ema_journal import EMAInteractionJournal


def test_journal_persists_touch_and_active_reaction_samples(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    count = journal.append(
        symbol="XAUUSD",
        observed_at="2026-12-04T12:00:00+00:00",
        tick_time_msc=1_700_000_000_123,
        atr_value=2.0,
        interactions=[
            {
                "ema": "EMA9", "event": "TOUCH", "reaction_state": "PENDING",
                "reaction_phase": "WATCHING", "reaction_direction": "NONE",
                "origin_side": "ABOVE", "touch_count": 1, "confirmation_count": 0,
                "price_mid": 100.0, "level": 100.0, "distance": 0.0,
                "distance_atr": 0.0, "absorption_assessment": "UNAVAILABLE_QUOTE_ONLY",
            },
            {
                "ema": "EMA21", "event": "CLEAR", "reaction_state": "NONE",
                "reaction_phase": "IDLE",
            },
        ],
    )

    assert count == 1
    records = journal.read_records()
    assert len(records) == 1
    assert records[0]["symbol"] == "XAUUSD"
    assert records[0]["reaction_state"] == "PENDING"
    assert records[0]["source"] == "MT5_ONE_SECOND_QUOTE_SAMPLE"
    assert journal.last_modified is not None


def test_journal_retains_pending_reaction_samples_away_from_touch_band(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    count = journal.append(
        symbol="EURUSD",
        observed_at="2026-12-04T12:00:01+00:00",
        tick_time_msc=1_700_000_001_123,
        atr_value=0.001,
        interactions=[{
            "ema": "EMA21", "event": "CLEAR", "reaction_state": "PENDING",
            "reaction_phase": "WATCHING", "distance_atr": 0.12,
        }],
    )
    assert count == 1


def test_journal_skips_clear_idle_observations(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    count = journal.append(
        symbol="XAUUSD",
        observed_at="2026-12-04T12:00:02+00:00",
        tick_time_msc=1_700_000_002_123,
        atr_value=1.0,
        interactions=[{
            "ema": "EMA50", "event": "CLEAR", "reaction_state": "NONE",
            "reaction_phase": "IDLE",
        }],
    )
    assert count == 0
    assert journal.read_records() == []


def test_journal_keeps_final_confirmation_after_price_leaves_ema_band(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    count = journal.append(
        symbol="XAUUSD",
        observed_at="2026-12-04T12:00:03+00:00",
        tick_time_msc=1_700_000_003_123,
        atr_value=1.0,
        interactions=[{
            "ema": "EMA9", "event": "CLEAR",
            "reaction_state": "REJECTION_CONFIRMED", "reaction_phase": "RESOLVED",
            "reaction_direction": "UP", "origin_side": "ABOVE",
            "touch_count": 1, "confirmation_count": 0,
            "price_mid": 100.2, "level": 100.0, "distance": 0.2,
            "distance_atr": 0.2, "absorption_assessment": "UNAVAILABLE_QUOTE_ONLY",
        }],
    )
    assert count == 1
    assert journal.read_records()[0]["reaction_state"] == "REJECTION_CONFIRMED"
