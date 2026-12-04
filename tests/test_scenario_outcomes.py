from datetime import UTC, datetime

from kvr_rapid_fire.scenario_outcomes import evaluate_scenario_outcomes


def epoch(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())


def bars_after_observation():
    start = epoch("2026-12-04T12:00:00+00:00")
    closes = [100.0, 100.0, 101.0, 102.0, 98.0, 97.0]
    rows = []
    for index, close in enumerate(closes):
        previous = 100.0 if index == 0 else closes[index - 1]
        rows.append({
            "time": start + index * 60,
            "open": previous,
            "high": max(previous, close) + 0.25,
            "low": min(previous, close) - 0.25,
            "close": close,
        })
    return rows


def snapshot(observed_at="2026-12-04T12:00:30+00:00", quote_mid=100.0):
    return {
        "symbol": "XAUUSD",
        "observed_at": observed_at,
        "m1_bar_time": epoch("2026-12-04T11:59:00+00:00"),
        "quote_mid": quote_mid,
        "scenario_analysis": {
            "scenarios": [
                {
                    "scenario": "BULLISH_CONTINUATION",
                    "direction": "BULLISH",
                    "status": "CANDIDATE",
                    "support_points": 6,
                    "opposition_points": 1,
                    "net_evidence_points": 5,
                    "supporting_evidence": [{"points": 2, "evidence": "M15 bullish context"}],
                    "opposing_evidence": [{"points": 1, "evidence": "Nearby resistance"}],
                    "next_confirmation": "M1 holds bullish EMA structure",
                    "invalidation": "M5 closes below the protected swing low",
                },
                {
                    "scenario": "BEARISH_CONTINUATION",
                    "direction": "BEARISH",
                    "status": "WATCH",
                    "support_points": 1,
                    "opposition_points": 6,
                    "net_evidence_points": -5,
                    "supporting_evidence": [{"points": 1, "evidence": "M1 rejection"}],
                    "opposing_evidence": [{"points": 2, "evidence": "M15 bullish context"}],
                    "next_confirmation": "M5 lower high",
                    "invalidation": "M5 closes above swing high",
                },
                {
                    "scenario": "RANGE_OR_ROTATION",
                    "direction": "NEUTRAL",
                    "status": "WATCH",
                },
            ],
        },
    }


def test_replay_uses_only_whole_m1_bars_opened_after_observation():
    report = evaluate_scenario_outcomes(
        [snapshot()],
        {"XAUUSD": bars_after_observation()},
        {"XAUUSD": 10.0},
        horizons=(3,),
    )
    assert report["status"] == "COMPLETED"
    bullish = next(
        item for item in report["metrics"]
        if item["scenario"] == "BULLISH_CONTINUATION"
    )
    bearish = next(
        item for item in report["metrics"]
        if item["scenario"] == "BEARISH_CONTINUATION"
    )
    # 12:00:00 is already forming at the 12:00:30 observation, so the
    # three-bar horizon is 12:01, 12:02, and 12:03, not the 12:00 bar.
    assert bullish["mean_gross_directional_return_bps"] == 200.0
    assert bullish["mean_net_directional_return_bps"] == 190.0
    assert bullish["positive_net_follow_through_count"] == 1
    assert bearish["mean_gross_directional_return_bps"] == -200.0
    assert bearish["mean_net_directional_return_bps"] == -210.0
    assert report["diagnostics"]["skipped_non_directional_count"] == 1
    assert len(report["observations"]) == 2
    bullish_observation = next(
        item for item in report["observations"]
        if item["scenario"] == "BULLISH_CONTINUATION"
    )
    assert bullish_observation["quote_midpoint_reference"] == 100.0
    assert bullish_observation["m1_source_bar_time"] == snapshot()["m1_bar_time"]
    assert bullish_observation["scenario_status"] == "CANDIDATE"
    assert bullish_observation["direction"] == "BULLISH"
    assert bullish_observation["support_points"] == 6
    assert bullish_observation["opposition_points"] == 1
    assert bullish_observation["supporting_evidence"][0]["evidence"] == "M15 bullish context"
    assert bullish_observation["opposing_evidence"][0]["evidence"] == "Nearby resistance"
    assert bullish_observation["invalidation"] == "M5 closes below the protected swing low"
    assert bullish_observation["future_window_bar_count"] == 3
    assert bullish_observation["future_window_start_time"] == epoch(
        "2026-12-04T12:01:00+00:00"
    )
    assert bullish_observation["future_window_end_time"] == epoch(
        "2026-12-04T12:03:00+00:00"
    )
    assert bullish_observation["outcome_label"] == "POSITIVE_NET_FOLLOW_THROUGH"
    assert bullish_observation["net_directional_return_bps"] == 190.0
    assert report["calibration_status"] == (
        "DESCRIPTIVE_OUTCOME_AUDIT_NOT_PROBABILITY_CALIBRATION"
    )


def test_replay_selects_latest_snapshot_per_symbol_and_source_m1_bar():
    older = snapshot(observed_at="2026-12-04T12:00:10+00:00", quote_mid=99.0)
    latest = snapshot(observed_at="2026-12-04T12:00:50+00:00", quote_mid=100.0)
    report = evaluate_scenario_outcomes(
        [older, latest],
        {"XAUUSD": bars_after_observation()},
        {"XAUUSD": 0.0},
        horizons=(3,),
    )
    assert report["diagnostics"]["journal_snapshot_count"] == 2
    assert report["diagnostics"]["unique_source_bar_count"] == 1
    bullish = next(
        item for item in report["metrics"]
        if item["scenario"] == "BULLISH_CONTINUATION"
    )
    assert bullish["mean_gross_directional_return_bps"] == 200.0


def test_replay_marks_insufficient_future_horizon_without_filling_missing_bars():
    report = evaluate_scenario_outcomes(
        [snapshot()],
        {"XAUUSD": bars_after_observation()[:4]},
        {"XAUUSD": 10.0},
        horizons=(5,),
    )
    assert report["status"] == "INSUFFICIENT_FUTURE_DATA"
    assert report["metrics"] == []
    assert report["diagnostics"]["incomplete_hypothesis_count"] == 2


def test_replay_requires_explicit_symbol_cost_assumption():
    report = evaluate_scenario_outcomes(
        [snapshot()],
        {"XAUUSD": bars_after_observation()},
        {},
        horizons=(3,),
    )
    assert report["status"] == "INSUFFICIENT_FUTURE_DATA"
    assert report["metrics"] == []
    assert report["diagnostics"]["missing_cost_count"] == 1


def test_replay_rejects_invalid_cost_assumptions():
    import pytest

    with pytest.raises(ValueError, match="Invalid round-trip cost"):
        evaluate_scenario_outcomes(
            [snapshot()],
            {"XAUUSD": bars_after_observation()},
            {"XAUUSD": -1.0},
            horizons=(3,),
        )


def test_replay_rejects_unsorted_or_duplicate_horizons():
    import pytest

    for horizons in ((5, 3), (3, 3), (0,)):
        with pytest.raises(ValueError, match="horizons"):
            evaluate_scenario_outcomes(
                [snapshot()],
                {"XAUUSD": bars_after_observation()},
                {"XAUUSD": 0.0},
                horizons=horizons,
            )


def test_replay_reports_missing_future_timestamps_without_lookahead():
    current = bars_after_observation()
    # The only bars are open before or at the observation timestamp.
    report = evaluate_scenario_outcomes(
        [snapshot()],
        {"XAUUSD": current[:2]},
        {"XAUUSD": 0.0},
        horizons=(3,),
    )
    assert report["diagnostics"]["incomplete_hypothesis_count"] == 2
    assert report["metrics"] == []


def test_replay_excludes_overlapping_forward_windows_per_symbol_and_horizon():
    start = epoch("2026-12-04T12:00:00+00:00")
    closes = [100.0 + index for index in range(12)]
    bars = []
    for index, close in enumerate(closes):
        previous = closes[index - 1] if index else close
        bars.append({
            "time": start + index * 60,
            "open": previous,
            "high": max(previous, close) + 0.1,
            "low": min(previous, close) - 0.1,
            "close": close,
        })

    snapshots = []
    for minute_offset in (0, 60, 120, 180):
        observed_time = datetime.fromtimestamp(
            start + minute_offset + 30, tz=UTC,
        ).isoformat()
        item = snapshot(observed_at=observed_time, quote_mid=100.0)
        item["m1_bar_time"] = start + minute_offset
        snapshots.append(item)

    report = evaluate_scenario_outcomes(
        snapshots,
        {"XAUUSD": bars},
        {"XAUUSD": 0.0},
        horizons=(3,),
    )

    assert report["sampling_rule"] == (
        "NON_OVERLAPPING_FUTURE_M1_WINDOWS_PER_SYMBOL_AND_HORIZON"
    )
    assert report["diagnostics"]["unique_source_bar_count"] == 4
    assert report["diagnostics"]["overlapping_snapshot_horizon_skip_count"] == 2
    bullish = next(
        item for item in report["metrics"]
        if item["scenario"] == "BULLISH_CONTINUATION"
    )
    bearish = next(
        item for item in report["metrics"]
        if item["scenario"] == "BEARISH_CONTINUATION"
    )
    assert bullish["observation_count"] == 2
    assert bearish["observation_count"] == 2
    assert report["diagnostics"]["evaluated_hypothesis_count"] == 4
    assert len(report["observations"]) == 4
    assert all(item["sampling_rule"] == (
        "NON_OVERLAPPING_FUTURE_M1_WINDOWS_PER_SYMBOL_AND_HORIZON"
    ) for item in report["observations"])
