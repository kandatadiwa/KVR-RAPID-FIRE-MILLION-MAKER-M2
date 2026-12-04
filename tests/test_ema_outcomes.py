from datetime import UTC, datetime

import pytest

from kvr_rapid_fire.ema_outcomes import evaluate_ema_reaction_outcomes


def epoch(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())


def sample_snapshot(
    *,
    observed_at="2026-12-04T12:00:30+00:00",
    source_bar=None,
    quote=100.0,
    interactions=None,
):
    return {
        "symbol": "XAUUSD",
        "observed_at": observed_at,
        "m1_bar_time": source_bar if source_bar is not None else epoch("2026-12-04T12:00:00+00:00"),
        "quote_mid": quote,
        "ema_interactions": interactions if interactions is not None else [
            {
                "ema": "EMA9",
                "event": "TOUCH",
                "reaction_state": "REJECTION_CONFIRMED",
                "reaction_direction": "UP",
                "origin_side": "BELOW",
                "touch_count": 1,
                "distance_atr": 0.12,
            }
        ],
    }


def future_bars():
    start = epoch("2026-12-04T12:00:00+00:00")
    closes = [100.0, 101.0, 102.0, 99.0, 98.0, 103.0]
    rows = []
    for index, close in enumerate(closes):
        previous = closes[index - 1] if index else close
        rows.append({
            "time": start + index * 60,
            "open": previous,
            "high": max(previous, close) + 0.2,
            "low": min(previous, close) - 0.2,
            "close": close,
        })
    return rows


def test_replay_uses_only_future_closed_bars_and_charges_explicit_costs():
    report = evaluate_ema_reaction_outcomes(
        [sample_snapshot()],
        {"XAUUSD": future_bars()},
        {"XAUUSD": 10.0},
        horizons=(1, 2),
    )

    assert report["status"] == "COMPLETED"
    assert report["calibration_status"] == (
        "DESCRIPTIVE_EMA_REACTION_AUDIT_NOT_PROBABILITY_CALIBRATION"
    )
    one_bar = next(item for item in report["metrics"] if item["horizon_m1_bars"] == 1)
    assert one_bar["ema"] == "EMA9"
    assert one_bar["reaction_state"] == "REJECTION_CONFIRMED"
    assert one_bar["observation_count"] == 1
    assert one_bar["positive_net_follow_through_count"] == 1
    assert one_bar["negative_net_follow_through_count"] == 0
    assert one_bar["flat_after_costs_count"] == 0
    assert one_bar["mean_gross_directional_return_bps"] == 100.0
    assert one_bar["mean_net_directional_return_bps"] == 90.0
    row = next(item for item in report["observations"] if item["horizon_m1_bars"] == 1)
    assert row["future_window_start_time"] == epoch("2026-12-04T12:01:00+00:00")
    assert row["future_window_end_time"] == epoch("2026-12-04T12:01:00+00:00")
    assert row["outcome_label"] == "POSITIVE_NET_FOLLOW_THROUGH"


def test_replay_measures_downward_penetration_direction_separately():
    interaction = {
        "ema": "EMA21", "event": "CROSS_DOWN",
        "reaction_state": "PENETRATION_CONFIRMED", "reaction_direction": "DOWN",
        "origin_side": "ABOVE", "touch_count": 1, "distance_atr": -0.2,
    }
    report = evaluate_ema_reaction_outcomes(
        [sample_snapshot(interactions=[interaction])],
        {"XAUUSD": future_bars()},
        {"XAUUSD": 10.0},
        horizons=(1,),
    )
    metric = report["metrics"][0]
    assert metric["ema"] == "EMA21"
    assert metric["reaction_direction"] == "DOWN"
    assert metric["positive_net_follow_through_count"] == 0
    assert metric["negative_net_follow_through_count"] == 1
    assert metric["flat_after_costs_count"] == 0
    assert metric["mean_gross_directional_return_bps"] == -100.0
    assert metric["mean_net_directional_return_bps"] == -110.0


def test_unconfirmed_touches_are_not_misreported_as_directional_reactions():
    interactions = [
        {
            "ema": "EMA9", "event": "TOUCH",
            "reaction_state": "PENDING", "reaction_phase": "WATCHING",
            "reaction_direction": "NONE",
        },
        {
            "ema": "EMA21", "event": "CLEAR",
            "reaction_state": "NONE", "reaction_phase": "IDLE",
            "reaction_direction": "NONE",
        },
    ]
    report = evaluate_ema_reaction_outcomes(
        [sample_snapshot(interactions=interactions)],
        {"XAUUSD": future_bars()},
        {"XAUUSD": 0.0},
        horizons=(1,),
    )
    assert report["status"] == "NO_CONFIRMED_EMA_REACTIONS"
    assert report["metrics"] == []
    assert report["diagnostics"]["skipped_unconfirmed_reaction_count"] == 1


def test_repeated_snapshots_with_overlapping_forward_windows_are_skipped():
    first = sample_snapshot()
    second = sample_snapshot(
        observed_at="2026-12-04T12:01:30+00:00",
        source_bar=epoch("2026-12-04T12:01:00+00:00"),
    )
    report = evaluate_ema_reaction_outcomes(
        [first, second],
        {"XAUUSD": future_bars()},
        {"XAUUSD": 0.0},
        horizons=(2,),
    )
    assert report["diagnostics"]["overlapping_window_skip_count"] == 1
    assert len(report["observations"]) == 1


def test_same_source_bar_keeps_latest_observation_of_each_confirmed_reaction():
    older = sample_snapshot(observed_at="2026-12-04T12:00:10+00:00", quote=99.0)
    latest = sample_snapshot(observed_at="2026-12-04T12:00:50+00:00", quote=100.0)
    report = evaluate_ema_reaction_outcomes(
        [older, latest],
        {"XAUUSD": future_bars()},
        {"XAUUSD": 0.0},
        horizons=(1,),
    )
    assert report["diagnostics"]["confirmed_reaction_count"] == 1
    assert report["observations"][0]["quote_midpoint_reference"] == 100.0


def test_replay_reports_empty_history_and_missing_cost_without_fabricating_results():
    report = evaluate_ema_reaction_outcomes(
        [sample_snapshot()],
        {"XAUUSD": future_bars()},
        {},
        horizons=(1,),
    )
    assert report["status"] == "INSUFFICIENT_FUTURE_DATA"
    assert report["metrics"] == []
    assert report["diagnostics"]["missing_cost_count"] == 1


@pytest.mark.parametrize("cost", [-1.0, float("nan"), float("inf")])
def test_replay_rejects_invalid_cost_assumptions(cost):
    with pytest.raises(ValueError, match="Invalid round-trip cost"):
        evaluate_ema_reaction_outcomes(
            [sample_snapshot()],
            {"XAUUSD": future_bars()},
            {"XAUUSD": cost},
            horizons=(1,),
        )


@pytest.mark.parametrize("horizons", [(2, 1), (1, 1), (0,), ()])
def test_replay_rejects_invalid_horizon_sequences(horizons):
    with pytest.raises(ValueError, match="horizons"):
        evaluate_ema_reaction_outcomes(
            [sample_snapshot()],
            {"XAUUSD": future_bars()},
            {"XAUUSD": 0.0},
            horizons=horizons,
        )


def test_replay_accepts_individual_tick_journal_rows_with_m1_context_and_price_mid():
    tick_event = {
        "symbol": "XAUUSD",
        "observed_at": "2026-12-04T12:00:30.250+00:00",
        "tick_time_msc": epoch("2026-12-04T12:00:30+00:00") * 1000 + 250,
        "m1_bar_time": epoch("2026-12-04T12:00:00+00:00"),
        "ema": "EMA21",
        "event": "CLEAR",
        "reaction_state": "REJECTION_CONFIRMED",
        "reaction_phase": "RESOLVED",
        "reaction_direction": "UP",
        "origin_side": "BELOW",
        "touch_count": 2,
        "distance_atr": 0.2,
        "price_mid": 100.0,
    }
    report = evaluate_ema_reaction_outcomes(
        [tick_event],
        {"XAUUSD": future_bars()},
        {"XAUUSD": 10.0},
        horizons=(1,),
    )

    assert report["status"] == "COMPLETED"
    assert report["diagnostics"]["confirmed_reaction_count"] == 1
    assert report["observations"][0]["ema"] == "EMA21"
    assert report["observations"][0]["quote_midpoint_reference"] == 100.0
    assert report["observations"][0]["future_window_start_time"] == (
        epoch("2026-12-04T12:01:00+00:00")
    )


def test_replay_reports_flat_after_costs_count_explicitly():
    report = evaluate_ema_reaction_outcomes(
        [sample_snapshot(quote=101.0)],
        {"XAUUSD": future_bars()},
        {"XAUUSD": 0.0},
        horizons=(1,),
    )
    metric = report["metrics"][0]
    assert metric["observation_count"] == 1
    assert metric["positive_net_follow_through_count"] == 0
    assert metric["negative_net_follow_through_count"] == 0
    assert metric["flat_after_costs_count"] == 1
    assert (
        metric["positive_net_follow_through_count"]
        + metric["negative_net_follow_through_count"]
        + metric["flat_after_costs_count"]
        == metric["observation_count"]
    )
