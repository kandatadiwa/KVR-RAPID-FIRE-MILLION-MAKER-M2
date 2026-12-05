from kvr_rapid_fire.scenario_outcomes import evaluate_scenario_outcomes


def test_empty_journal_returns_complete_replay_schema():
    report = evaluate_scenario_outcomes([], {}, {}, horizons=(3, 5, 10))
    assert report["status"] == "NO_SCENARIO_SNAPSHOTS"
    assert report["horizons_m1_bars"] == [3, 5, 10]
    assert report["observations"] == []
    assert report["sampling_rule"] == (
        "NON_OVERLAPPING_FUTURE_M1_WINDOWS_PER_SYMBOL_AND_HORIZON"
    )
    assert report["diagnostics"]["overlapping_snapshot_horizon_skip_count"] == 0
    assert report["diagnostics"]["no_future_history_count"] == 0
