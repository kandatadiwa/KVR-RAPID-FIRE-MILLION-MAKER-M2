from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal


def sample(**overrides):
    value = {
        "symbol": "XAUUSD",
        "observed_at": "2026-12-04T13:00:00+00:00",
        "m1_bar_time": 1_700_000_000,
        "m5_bar_time": 1_699_999_800,
        "m15_bar_time": 1_699_999_200,
        "m1_close": 2000.0,
        "multi_timeframe_context": {
            "status": "READY", "alignment": "FULLY_ALIGNED",
            "directional_bias": "BULLISH", "m15_ema_bias": "BULLISH",
            "m5_structure_bias": "BULLISH", "m1_ema_bias": "BULLISH",
            "m5_structure_event": "BOS_BULLISH",
            "m5_liquidity_sweep": "NONE",
        },
        "scenario_analysis": {
            "status": "OBSERVATION_ONLY", "favored_scenario": "BULLISH_CONTINUATION",
            "calibration_status": "NOT_CALIBRATED",
            "ranking_method": "UNWEIGHTED_EVIDENCE_POINTS_NOT_PROBABILITY",
            "scenarios": [
                {
                    "scenario": "BULLISH_CONTINUATION", "status": "CANDIDATE",
                    "support_points": 8, "opposition_points": 1,
                    "net_evidence_points": 7,
                },
                {
                    "scenario": "BEARISH_CONTINUATION", "status": "WATCH",
                    "support_points": 0, "opposition_points": 7,
                    "net_evidence_points": -7,
                },
            ],
        },
        "ema_interactions": [{
            "ema": "EMA21", "event": "TOUCH", "reaction_state": "PENDING",
            "reaction_direction": "NONE", "touch_count": 1,
        }],
    }
    value.update(overrides)
    return value


def append(journal, **overrides):
    item = sample(**overrides)
    return journal.append_snapshot(
        symbol=item["symbol"],
        observed_at=item["observed_at"],
        m1_bar_time=item["m1_bar_time"],
        m5_bar_time=item["m5_bar_time"],
        m15_bar_time=item["m15_bar_time"],
        m1_close=item["m1_close"],
        quote_mid=100.0,
        multi_timeframe_context=item["multi_timeframe_context"],
        scenario_analysis=item["scenario_analysis"],
        ema_interactions=item["ema_interactions"],
    )


def test_journal_persists_source_bar_times_and_scenario_evidence(tmp_path):
    journal = ScenarioHypothesisJournal(tmp_path / "scenarios.jsonl")
    assert append(journal) is True
    records = journal.read_records()
    assert len(records) == 1
    record = records[0]
    assert record["symbol"] == "XAUUSD"
    assert record["m1_bar_time"] == 1_700_000_000
    assert record["quote_mid"] == 100.0
    assert record["multi_timeframe_context"]["alignment"] == "FULLY_ALIGNED"
    assert record["scenario_analysis"]["calibration_status"] == "NOT_CALIBRATED"
    assert record["signature"]
    assert journal.last_modified is not None


def test_journal_deduplicates_identical_scenario_snapshots(tmp_path):
    journal = ScenarioHypothesisJournal(tmp_path / "scenarios.jsonl")
    assert append(journal) is True
    assert append(journal) is False
    assert len(journal.read_records()) == 1


def test_journal_appends_when_a_new_completed_m1_bar_arrives(tmp_path):
    journal = ScenarioHypothesisJournal(tmp_path / "scenarios.jsonl")
    assert append(journal) is True
    assert append(journal, m1_bar_time=1_700_000_060) is True
    assert len(journal.read_records()) == 2


def test_journal_appends_when_ema_reaction_changes_within_same_m1_bar(tmp_path):
    journal = ScenarioHypothesisJournal(tmp_path / "scenarios.jsonl")
    assert append(journal) is True
    changed = sample()
    changed["ema_interactions"][0]["reaction_state"] = "REJECTION_CONFIRMED"
    changed["ema_interactions"][0]["reaction_direction"] = "UP"
    assert journal.append_snapshot(
        symbol=changed["symbol"],
        observed_at="2026-12-04T13:00:01+00:00",
        m1_bar_time=changed["m1_bar_time"],
        m5_bar_time=changed["m5_bar_time"],
        m15_bar_time=changed["m15_bar_time"],
        m1_close=changed["m1_close"],
        multi_timeframe_context=changed["multi_timeframe_context"],
        scenario_analysis=changed["scenario_analysis"],
        ema_interactions=changed["ema_interactions"],
    ) is True
    assert len(journal.read_records()) == 2


def test_journal_restores_deduplication_after_restart(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    first = ScenarioHypothesisJournal(path)
    assert append(first) is True
    restarted = ScenarioHypothesisJournal(path)
    assert append(restarted) is False
    assert len(restarted.read_records()) == 1
