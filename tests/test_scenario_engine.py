from kvr_rapid_fire.scenario_engine import build_scenario_hypotheses


def context(**overrides):
    base = {
        "status": "READY",
        "alignment": "FULLY_ALIGNED",
        "m15_ema_bias": "BULLISH",
        "m15_structure_bias": "BULLISH",
        "m5_structure_bias": "BULLISH",
        "m1_ema_bias": "BULLISH",
        "m5_structure_event": "BOS_BULLISH",
        "m5_liquidity_sweep": "NONE",
        "m5_displacement": "BULLISH",
        "m5_equal_high_liquidity": False,
        "m5_equal_low_liquidity": False,
    }
    base.update(overrides)
    return base


def test_bullish_continuation_requires_multiple_independent_evidence_sources():
    report = build_scenario_hypotheses(
        context(),
        [{
            "ema": "EMA21",
            "reaction_state": "REJECTION_CONFIRMED",
            "reaction_direction": "UP",
        }],
    )
    assert report["status"] == "OBSERVATION_ONLY"
    assert report["favored_scenario"] == "BULLISH_CONTINUATION"
    top = report["scenarios"][0]
    assert top["scenario"] == "BULLISH_CONTINUATION"
    assert top["status"] == "CANDIDATE"
    assert len(top["supporting_evidence"]) >= 4


def test_bullish_reversal_uses_sell_side_sweep_mss_and_displacement():
    report = build_scenario_hypotheses(
        context(
            m15_ema_bias="BEARISH",
            m5_structure_bias="BEARISH",
            m1_ema_bias="BULLISH",
            m5_structure_event="MSS_BULLISH",
            m5_liquidity_sweep="SELL_SIDE_LIQUIDITY_SWEPT",
            m5_displacement="BULLISH",
        ),
        [{
            "ema": "EMA21",
            "reaction_state": "RECLAIM_CONFIRMED",
            "reaction_direction": "UP",
        }],
    )
    assert report["favored_scenario"] == "BULLISH_REVERSAL"
    top = report["scenarios"][0]
    assert any("sell-side liquidity" in item["evidence"] for item in top["supporting_evidence"])
    assert any("bullish MSS" in item["evidence"] for item in top["supporting_evidence"])


def test_conflicting_market_context_returns_no_clear_edge():
    report = build_scenario_hypotheses(context(
        m15_ema_bias="BULLISH",
        m5_structure_bias="BEARISH",
        m1_ema_bias="NEUTRAL",
        m5_structure_event="NONE",
        m5_liquidity_sweep="NONE",
        m5_displacement="NONE",
    ))
    assert report["favored_scenario"] == "NO_CLEAR_EDGE"
    assert report["calibration_status"] == "NOT_CALIBRATED"


def test_missing_mtf_data_returns_insufficient_without_scenario_ranking():
    report = build_scenario_hypotheses({"status": "INSUFFICIENT_DATA"}, [])
    assert report["status"] == "INSUFFICIENT_DATA"
    assert report["favored_scenario"] == "NO_CLEAR_EDGE"
    assert report["scenarios"] == []


def test_scenario_scores_are_explicitly_not_probabilities():
    report = build_scenario_hypotheses(context())
    assert report["ranking_method"] == "UNWEIGHTED_EVIDENCE_POINTS_NOT_PROBABILITY"
    assert "probability" not in report["scenarios"][0]
    assert "expected_return" not in report["scenarios"][0]


def test_bullish_displacement_alone_is_not_reversal_confirmation():
    report = build_scenario_hypotheses(context(
        m15_ema_bias="BEARISH",
        m5_structure_bias="BEARISH",
        m1_ema_bias="NEUTRAL",
        m5_structure_event="NONE",
        m5_liquidity_sweep="NONE",
        m5_displacement="BULLISH",
    ))
    reversal = next(
        item for item in report["scenarios"]
        if item["scenario"] == "BULLISH_REVERSAL"
    )
    assert not any(
        "displacement" in item["evidence"]
        for item in reversal["supporting_evidence"]
    )
