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


def test_journal_batches_tick_reaction_records_and_preserves_source_order(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    base = {
        "ema": "EMA9", "event": "TOUCH", "reaction_state": "PENDING",
        "reaction_phase": "WATCHING", "reaction_direction": "NONE",
        "origin_side": "ABOVE", "touch_count": 1, "confirmation_count": 0,
        "price_mid": 100.0, "level": 100.0, "distance": 0.0,
        "distance_atr": 0.0, "absorption_assessment": "UNAVAILABLE_QUOTE_ONLY",
    }
    count = journal.append_many(
        symbol="XAUUSD",
        atr_value=2.0,
        observations=[
            {
                "observed_at": "2026-12-04T12:00:00.100+00:00",
                "tick_time_msc": 1_700_000_000_100,
                "m1_bar_time": 1_700_000_000,
                "interactions": [base],
                "source": "MT5_TICK_HISTORY",
            },
            {
                "observed_at": "2026-12-04T12:00:00.200+00:00",
                "tick_time_msc": 1_700_000_000_200,
                "m1_bar_time": 1_700_000_000,
                "interactions": [{**base, "event": "CROSS_DOWN"}],
                "source": "MT5_TICK_HISTORY",
            },
        ],
    )

    records = journal.read_records()
    assert count == 2
    assert [row["tick_time_msc"] for row in records] == [
        1_700_000_000_100, 1_700_000_000_200,
    ]
    assert {row["source"] for row in records} == {"MT5_TICK_HISTORY"}
    assert {row["m1_bar_time"] for row in records} == {1_700_000_000}


def test_journal_uses_each_tick_aligned_atr_in_a_mixed_m1_batch(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    base = {
        "ema": "EMA21", "event": "TOUCH", "reaction_state": "PENDING",
        "reaction_phase": "WATCHING", "reaction_direction": "NONE",
        "origin_side": "ABOVE", "touch_count": 1, "confirmation_count": 0,
        "price_mid": 100.0, "level": 100.0, "distance": 0.0,
        "distance_atr": 0.0, "absorption_assessment": "UNAVAILABLE_QUOTE_ONLY",
    }
    count = journal.append_many(
        symbol="XAUUSD",
        atr_value=9.0,
        observations=[
            {
                "observed_at": "2026-12-04T12:00:00.100+00:00",
                "tick_time_msc": 1_700_000_000_100,
                "m1_bar_time": 1_700_000_000,
                "atr": 1.25,
                "interactions": [base],
                "source": "MT5_TICK_HISTORY",
            },
            {
                "observed_at": "2026-12-04T12:01:00.100+00:00",
                "tick_time_msc": 1_700_000_060_100,
                "m1_bar_time": 1_700_000_060,
                "atr": 1.75,
                "interactions": [base],
                "source": "MT5_TICK_HISTORY",
            },
        ],
    )
    records = journal.read_records()
    assert count == 2
    assert [record["atr"] for record in records] == [1.25, 1.75]


def _dedupe_observation(*, tick_time_msc, price_mid=100.0, ema="EMA9", source="MT5_TICK_HISTORY"):
    interaction = {
        "ema": ema, "event": "TOUCH", "reaction_state": "PENDING",
        "reaction_phase": "WATCHING", "reaction_direction": "NONE",
        "origin_side": "ABOVE", "touch_count": 1, "confirmation_count": 0,
        "price_mid": price_mid, "level": 100.0, "distance": price_mid - 100.0,
        "distance_atr": 0.0, "absorption_assessment": "UNAVAILABLE_QUOTE_ONLY",
    }
    return {
        "observed_at": "2026-12-04T12:00:00.100+00:00",
        "tick_time_msc": tick_time_msc,
        "m1_bar_time": 1_700_000_000,
        "atr": 1.25,
        "interactions": [interaction],
        "source": source,
    }


def test_journal_deduplicates_same_tick_across_batches_and_process_restart(tmp_path):
    path = tmp_path / "ema.jsonl"
    journal = EMAInteractionJournal(path)
    first = _dedupe_observation(tick_time_msc=1_700_000_000_100)
    assert journal.append_many(
        symbol="XAUUSD", atr_value=9.0, observations=[first, first],
    ) == 1

    # The same broker tick may reappear as a latest-quote catch-up after a
    # service restart. Source labels differ, but the price/reference sample is
    # identical and must remain one journal observation.
    restarted = EMAInteractionJournal(path)
    replay = _dedupe_observation(
        tick_time_msc=1_700_000_000_100,
        source="MT5_LATEST_QUOTE_CATCHUP",
    )
    assert restarted.append_many(
        symbol="XAUUSD", atr_value=9.0, observations=[replay],
    ) == 0
    assert len(restarted.read_records()) == 1


def test_journal_keeps_distinct_quotes_and_ema_rows_at_the_same_millisecond(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    timestamp = 1_700_000_000_100
    records = [
        _dedupe_observation(tick_time_msc=timestamp, price_mid=100.0, ema="EMA9"),
        _dedupe_observation(tick_time_msc=timestamp, price_mid=100.02, ema="EMA9"),
        _dedupe_observation(tick_time_msc=timestamp, price_mid=100.0, ema="EMA21"),
    ]
    assert journal.append_many(
        symbol="XAUUSD", atr_value=1.0, observations=records,
    ) == 3
    assert len(journal.read_records()) == 3


def test_journal_rejects_older_ticks_after_the_latest_persisted_sample(tmp_path):
    journal = EMAInteractionJournal(tmp_path / "ema.jsonl")
    latest = _dedupe_observation(tick_time_msc=1_700_000_000_200)
    older = _dedupe_observation(
        tick_time_msc=1_700_000_000_100,
        price_mid=99.95,
    )
    assert journal.append_many(
        symbol="XAUUSD", atr_value=1.0, observations=[latest, older],
    ) == 1
    records = journal.read_records()
    assert len(records) == 1
    assert records[0]["tick_time_msc"] == 1_700_000_000_200
