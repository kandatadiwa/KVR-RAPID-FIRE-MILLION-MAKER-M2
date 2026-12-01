from __future__ import annotations

import pytest

from kvr_rapid_fire.portfolio_confidence import summarize_bootstrap_edge_confidence


def _curve(returns: list[float]) -> list[dict[str, float | int]]:
    equity = 100.0
    points: list[dict[str, float | int]] = [{"time": 100, "equity": equity}]
    for index, value in enumerate(returns, start=1):
        equity *= 1 + value
        points.append({"time": 100 + index, "equity": equity})
    return points


def _folds(count: int) -> list[dict[str, int]]:
    return [{"fold": index, "trade_count": 10} for index in range(count)]


def test_bootstrap_confidence_is_deterministic_and_reports_intervals() -> None:
    curve = _curve([0.01, 0.015, -0.002, 0.012, 0.008] * 24)
    first = summarize_bootstrap_edge_confidence(curve, _folds(5), bootstrap_replicates=500)
    second = summarize_bootstrap_edge_confidence(curve, _folds(5), bootstrap_replicates=500)
    assert first == second
    assert first["observation_count"] == 120
    assert first["net_return_ci_95"]["lower"] <= first["net_return_ci_95"]["upper"]
    assert 0 <= first["probability_positive_net_return"] <= 1
    assert first["bootstrap_max_drawdown_p95"] >= 0


def test_positive_observed_return_does_not_bypass_minimum_evidence() -> None:
    report = summarize_bootstrap_edge_confidence(
        _curve([0.02] * 20),
        _folds(2),
        bootstrap_replicates=300,
    )
    assert report["status"] == "NOT_QUALIFIED"
    assert "INSUFFICIENT_EXIT_EVENT_OBSERVATIONS" in report["qualification_reasons"]
    assert "INSUFFICIENT_QUALIFIED_FOLD_COUNT" in report["qualification_reasons"]


def test_confidence_gate_requires_positive_lower_interval() -> None:
    report = summarize_bootstrap_edge_confidence(
        _curve([0.02, -0.03, 0.01, -0.025, 0.015] * 24),
        _folds(5),
        bootstrap_replicates=500,
    )
    assert report["status"] == "NOT_QUALIFIED"
    assert report["net_return_ci_95"]["lower"] <= 0


def test_invalid_or_non_monotonic_equity_is_rejected() -> None:
    report = summarize_bootstrap_edge_confidence(
        [{"time": 100, "equity": 100.0}, {"time": 100, "equity": 101.0}],
        _folds(5),
    )
    assert report["status"] == "INVALID_EQUITY_SEQUENCE"


def test_bootstrap_configuration_is_validated() -> None:
    with pytest.raises(ValueError, match="at least 100"):
        summarize_bootstrap_edge_confidence(_curve([0.01] * 10), _folds(5), bootstrap_replicates=50)


def _symbol_result(symbol: str, returns: list[float]) -> dict:
    trades = [
        {"time": 1000 + index * 10, "net_forward_return": value}
        for index, value in enumerate(returns)
    ]
    folds = [
        {"fold": fold, "test_trades": trades[fold * 20:(fold + 1) * 20]}
        for fold in range(5)
    ]
    return {"symbol": symbol, "status": "COMPLETED", "report": {"folds": folds}}


def test_multiple_testing_applies_holm_adjustment_across_symbols() -> None:
    from kvr_rapid_fire.portfolio_significance import summarize_multiple_testing_edge_significance

    report = summarize_multiple_testing_edge_significance([
        _symbol_result("STRONG", [0.02] * 100),
        _symbol_result("WEAK", [0.001, -0.001] * 50),
    ], bootstrap_replicates=500)
    assert report["family_size"] == 2
    strong = next(row for row in report["results"] if row["symbol"] == "STRONG")
    assert strong["raw_one_sided_p_value"] <= 0.01
    assert strong["holm_adjusted_p_value"] >= strong["raw_one_sided_p_value"]


def test_multiple_testing_keeps_underpowered_symbols_unassessed() -> None:
    from kvr_rapid_fire.portfolio_significance import summarize_multiple_testing_edge_significance

    report = summarize_multiple_testing_edge_significance([
        _symbol_result("SHORT", [0.01] * 20),
    ], bootstrap_replicates=200)
    assert report["family_size"] == 1
    assert report["assessable_count"] == 0
    assert report["unassessed"][0]["symbol"] == "SHORT"
    assert report["unassessed"][0]["status"] == "INSUFFICIENT_EVIDENCE"
    assert report["unassessed"][0]["holm_placeholder_p_value"] == 1.0
    assert report["unassessed"][0]["holm_p_value_is_placeholder"] is True


def test_holm_adjustment_is_monotonic_in_sorted_p_value_order() -> None:
    from kvr_rapid_fire.portfolio_significance import _holm_adjust

    adjusted = _holm_adjust({"A": 0.001, "B": 0.02, "C": 0.03})
    assert adjusted["A"] <= adjusted["B"] <= adjusted["C"]
    assert all(value <= 1 for value in adjusted.values())


def test_malformed_equity_points_are_rejected_instead_of_silently_dropped() -> None:
    curve = _curve([0.01, 0.02, 0.01])
    curve.insert(2, {"time": 102, "equity": float("nan")})
    report = summarize_bootstrap_edge_confidence(curve, _folds(5), bootstrap_replicates=100)
    assert report["status"] == "INVALID_EQUITY_SEQUENCE"
    assert report["invalid_point_index"] == 2


def test_fractional_and_boolean_timestamps_are_rejected() -> None:
    for timestamp in (101.5, True):
        report = summarize_bootstrap_edge_confidence(
            [{"time": 100, "equity": 100.0}, {"time": timestamp, "equity": 101.0}],
            _folds(5),
            bootstrap_replicates=100,
        )
        assert report["status"] == "INVALID_EQUITY_SEQUENCE"


def test_malformed_fold_counts_are_rejected() -> None:
    report = summarize_bootstrap_edge_confidence(
        _curve([0.01, 0.02, 0.01]),
        [{"fold": 1, "trade_count": True}],
        bootstrap_replicates=100,
    )
    assert report["status"] == "INVALID_FOLD_DATA"
    assert report["invalid_fold_index"] == 0


def test_fold_count_is_based_only_on_validated_active_folds() -> None:
    report = summarize_bootstrap_edge_confidence(
        _curve([0.01, 0.02, 0.01, 0.02]),
        [{"fold": 1, "trade_count": 2}, {"fold": 2, "trade_count": 0}],
        bootstrap_replicates=100,
    )
    assert report["fold_count"] == 1
    assert report["status"] == "NOT_QUALIFIED"
    assert "INSUFFICIENT_QUALIFIED_FOLD_COUNT" in report["qualification_reasons"]


def test_significance_rejects_malformed_trade_returns_without_dropping_them() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    result = _symbol_result("BROKEN", [0.01] * 100)
    result["report"]["folds"][2]["test_trades"][0]["net_forward_return"] = float("nan")
    report = summarize_multiple_testing_edge_significance(
        [result],
        bootstrap_replicates=200,
    )
    assert report["family_size"] == 1
    assert report["assessable_count"] == 0
    assert report["invalid_count"] == 1
    assert report["invalid"][0]["holm_placeholder_p_value"] == 1.0
    assert report["invalid"][0]["symbol"] == "BROKEN"
    assert report["invalid"][0]["status"] == "INVALID_EVIDENCE_DATA"


def test_significance_rejects_fractional_and_boolean_timestamps() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    for timestamp in (1001.5, True):
        result = _symbol_result("BAD_TIME", [0.01] * 100)
        result["report"]["folds"][0]["test_trades"][0]["time"] = timestamp
        report = summarize_multiple_testing_edge_significance(
            [result],
            bootstrap_replicates=200,
        )
        assert report["family_size"] == 1
        assert report["assessable_count"] == 0
        assert report["invalid_count"] == 1
        assert report["invalid"][0]["status"] == "INVALID_EVIDENCE_DATA"


def test_significance_rejects_missing_trade_fields_and_bad_fold_shapes() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    missing_field = _symbol_result("MISSING", [0.01] * 100)
    del missing_field["report"]["folds"][0]["test_trades"][0]["net_forward_return"]
    malformed_fold = _symbol_result("BAD_FOLD", [0.01] * 100)
    malformed_fold["report"]["folds"][1]["test_trades"] = None

    report = summarize_multiple_testing_edge_significance(
        [missing_field, malformed_fold],
        bootstrap_replicates=200,
    )
    assert report["family_size"] == 2
    assert report["assessable_count"] == 0
    assert report["invalid_count"] == 2
    assert all(row["holm_placeholder_p_value"] == 1.0 for row in report["invalid"])
    assert {row["symbol"] for row in report["invalid"]} == {"MISSING", "BAD_FOLD"}


def test_significance_rejects_non_chronological_held_out_trades() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    result = _symbol_result("OUT_OF_ORDER", [0.01] * 100)
    result["report"]["folds"][2]["test_trades"][0]["time"] = 500
    report = summarize_multiple_testing_edge_significance(
        [result],
        bootstrap_replicates=200,
    )
    assert report["family_size"] == 1
    assert report["assessable_count"] == 0
    assert report["invalid"][0]["holm_placeholder_p_value"] == 1.0
    assert report["invalid"][0]["reason"] == (
        "HELD_OUT_TRADE_TIMESTAMPS_NOT_CHRONOLOGICAL"
    )


def test_significance_rejects_boolean_configuration_values() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    result = _symbol_result("VALID", [0.01] * 100)
    with pytest.raises(ValueError, match="integer of at least 100"):
        summarize_multiple_testing_edge_significance(
            [result],
            bootstrap_replicates=True,
        )
    with pytest.raises(ValueError, match="alpha must be finite"):
        summarize_multiple_testing_edge_significance(
            [result],
            alpha=float("nan"),
        )


def test_holm_resolution_reports_when_significance_is_unattainable() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    results = [
        _symbol_result(f"ASSET_{index}", [0.01, 0.02])
        for index in range(6)
    ]
    report = summarize_multiple_testing_edge_significance(
        results,
        bootstrap_replicates=100,
        minimum_observations=2,
        minimum_folds=1,
    )
    assert report["family_size"] == 6
    assert report["minimum_attainable_raw_p_value"] == pytest.approx(1 / 101)
    assert report["minimum_attainable_holm_adjusted_p_value"] == pytest.approx(6 / 101)
    assert report["minimum_bootstrap_replicates_for_holm_alpha"] == 119
    assert report["holm_resolution_limited"] is True


def test_holm_resolution_is_not_limited_for_small_test_family() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    report = summarize_multiple_testing_edge_significance(
        [
            _symbol_result("ASSET_A", [0.01, 0.02]),
            _symbol_result("ASSET_B", [0.01, 0.02]),
        ],
        bootstrap_replicates=200,
        minimum_observations=2,
        minimum_folds=1,
    )
    assert report["minimum_attainable_holm_adjusted_p_value"] == pytest.approx(2 / 201)
    assert report["minimum_bootstrap_replicates_for_holm_alpha"] == 39
    assert report["holm_resolution_limited"] is False


def test_holm_family_includes_assessable_underpowered_and_invalid_symbols() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    strong = _symbol_result("STRONG", [0.02] * 100)
    underpowered = _symbol_result("SHORT", [0.01] * 20)
    invalid = _symbol_result("BROKEN", [0.01] * 100)
    invalid["report"]["folds"][0]["test_trades"][0]["net_forward_return"] = float("nan")

    report = summarize_multiple_testing_edge_significance(
        [strong, underpowered, invalid],
        bootstrap_replicates=500,
    )

    assert report["family_size"] == 3
    assert report["assessable_count"] == 1
    strong_row = report["results"][0]
    assert strong_row["symbol"] == "STRONG"
    assert strong_row["holm_adjusted_p_value"] >= (
        strong_row["raw_one_sided_p_value"] * 3
    )
    assert report["unassessed"][0]["holm_placeholder_p_value"] == 1.0
    assert report["invalid"][0]["holm_placeholder_p_value"] == 1.0


def test_completed_result_without_symbol_still_counts_in_holm_family() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    report = summarize_multiple_testing_edge_significance(
        [{"status": "COMPLETED", "report": {"folds": []}}],
        bootstrap_replicates=200,
    )

    assert report["family_size"] == 1
    assert report["assessable_count"] == 0
    assert report["invalid_count"] == 1
    assert report["invalid"][0]["reason"] == "COMPLETED_RESULT_REQUIRES_SYMBOL"
    assert report["invalid"][0]["holm_p_value_is_placeholder"] is True



def test_bootstrap_reports_deterministic_block_length_sensitivity() -> None:
    curve = _curve([0.01, 0.015, -0.002, 0.012, 0.008] * 24)
    first = summarize_bootstrap_edge_confidence(
        curve, _folds(5), bootstrap_replicates=300, seed=17
    )
    second = summarize_bootstrap_edge_confidence(
        curve, _folds(5), bootstrap_replicates=300, seed=17
    )
    sensitivity = first["block_length_sensitivity"]
    assert sensitivity == second["block_length_sensitivity"]
    assert sensitivity["method"] == "HALF_BASE_DOUBLE_BASE_BLOCK_LENGTHS"
    assert sensitivity["replicates_per_length"] == 300
    rows = sensitivity["results"]
    assert len(rows) == 3
    assert [row["block_length"] for row in rows] == sorted(
        {
            max(2, first["block_length"] // 2),
            first["block_length"],
            min(first["observation_count"], first["block_length"] * 2),
        }
    )
    assert all(row["replicates"] == 300 for row in rows)
    assert all(
        row["net_return_ci_95_lower"] <= row["net_return_ci_95_upper"]
        for row in rows
    )
    assert first["status"] == second["status"]



def test_significance_block_length_sensitivity_recalculates_holm() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        summarize_multiple_testing_edge_significance,
    )

    results = [
        _symbol_result("EDGE_A", [0.02, 0.01, -0.001, 0.015] * 25),
        _symbol_result("EDGE_B", [0.01, -0.005, 0.008, -0.002] * 25),
    ]
    first = summarize_multiple_testing_edge_significance(
        results, bootstrap_replicates=300, seed=19
    )
    second = summarize_multiple_testing_edge_significance(
        results, bootstrap_replicates=300, seed=19
    )
    assert first["results"] == second["results"]
    assert first["block_length_sensitivity_replicates"] == 300
    for candidate in first["results"]:
        rows = candidate["block_length_sensitivity"]
        assert [row["scenario"] for row in rows] == [
            "HALF_BASE", "BASE", "DOUBLE_BASE"
        ]
        assert all(
            row["holm_adjusted_p_value"] >= row["raw_one_sided_p_value"]
            for row in rows
        )
        assert all(row["family_wise_significant"] is None for row in rows)
        assert all(
            row["nominal_holm_threshold_crossed"]
            == (row["holm_adjusted_p_value"] <= first["alpha"])
            for row in rows
        )
        assert candidate["family_wise_significant"] is None
        assert candidate["status"] == "INFERENCE_UNCALIBRATED"
        assert candidate["nominal_holm_threshold_crossed"] == (
            candidate["holm_adjusted_p_value"] <= first["alpha"]
        )
    assert first["inference_enabled"] is False
    assert first["inference_status"] == "UNCALIBRATED_FOR_TESTED_SYNTHETIC_NULLS"
    assert first["holm_adjusted_p_values_are_diagnostic_only"] is True



def test_null_calibration_is_deterministic_and_reports_monte_carlo_intervals() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        calibrate_block_bootstrap_null,
    )

    first = calibrate_block_bootstrap_null(
        simulation_replicates=120,
        bootstrap_replicates=100,
        sample_size=40,
        seed=23,
    )
    second = calibrate_block_bootstrap_null(
        simulation_replicates=120,
        bootstrap_replicates=100,
        sample_size=40,
        seed=23,
    )
    assert first == second
    assert first["method"] == "MONTE_CARLO_TYPE_I_ERROR_CALIBRATION"
    assert [row["scenario"] for row in first["scenarios"]] == [
        "IID_GAUSSIAN",
        "STATIONARY_AR1",
    ]
    for row in first["scenarios"]:
        assert 0 <= row["empirical_type_i_error"] <= 1
        assert row["monte_carlo_95_ci_lower"] <= row["empirical_type_i_error"]
        assert row["empirical_type_i_error"] <= row["monte_carlo_95_ci_upper"]
        assert row["rejections"] <= row["simulations"] == 120


def test_null_calibration_rejects_invalid_configuration() -> None:
    from kvr_rapid_fire.portfolio_significance import (
        calibrate_block_bootstrap_null,
    )

    with pytest.raises(ValueError, match="simulation_replicates"):
        calibrate_block_bootstrap_null(simulation_replicates=99)
    with pytest.raises(ValueError, match="autocorrelation"):
        calibrate_block_bootstrap_null(autocorrelation=1.0)
    with pytest.raises(ValueError, match="sample_size"):
        calibrate_block_bootstrap_null(sample_size=10)


def test_production_null_calibration_supports_standardized_student_t5() -> None:
    from kvr_rapid_fire.portfolio_significance import calibrate_block_bootstrap_null

    result = calibrate_block_bootstrap_null(
        simulation_replicates=100,
        bootstrap_replicates=100,
        sample_size=30,
        seed=29,
        distribution="STUDENT_T5",
    )
    assert result["distribution"] == "STUDENT_T5"
    assert result["production_block_length_rule"] == "ceil(sqrt(sample_size))"
    assert [row["scenario"] for row in result["scenarios"]] == [
        "IID_STUDENT_T5",
        "STATIONARY_AR1_STUDENT_T5",
    ]


def test_production_null_calibration_rejects_unknown_distribution() -> None:
    from kvr_rapid_fire.portfolio_significance import calibrate_block_bootstrap_null

    with pytest.raises(ValueError, match="distribution"):
        calibrate_block_bootstrap_null(distribution="UNKNOWN")


def test_portfolio_confidence_gate_can_skip_non_gate_sensitivity_work() -> None:
    from kvr_rapid_fire.portfolio_confidence import summarize_bootstrap_edge_confidence

    equity = 100.0
    curve = [{"time": 1, "equity": equity}]
    for index in range(1, 121):
        equity *= 1.001 if index % 3 else 0.999
        curve.append({"time": index + 1, "equity": equity})
    folds = [{"trade_count": 24} for _ in range(5)]
    normal = summarize_bootstrap_edge_confidence(
        curve, folds, bootstrap_replicates=120, seed=71
    )
    fast = summarize_bootstrap_edge_confidence(
        curve, folds, bootstrap_replicates=120, seed=71, sensitivity_replicates=0
    )
    assert fast["status"] == normal["status"]
    assert fast["net_return_ci_95"] == normal["net_return_ci_95"]
    assert fast["probability_positive_net_return"] == normal["probability_positive_net_return"]
    assert fast["block_length_sensitivity"]["replicates_per_length"] == 0
    assert fast["block_length_sensitivity"]["results"] == []
    assert fast["block_length_sensitivity"]["lower_interval_sign_consistent"] is None


def test_centered_production_bootstrap_compares_null_mean_with_zero() -> None:
    from kvr_rapid_fire.portfolio_significance import _bootstrap_null_p_value

    observed_mean, p_value, block_length = _bootstrap_null_p_value(
        [1.0, 1.0, 1.0, 1.0, -1.0],
        replicates=999,
        seed=1,
        block_length=1,
    )
    assert observed_mean == pytest.approx(0.6)
    assert block_length == 1
    # The centered null distribution is compared with zero, not the observed
    # positive sample mean. The incorrect comparison produces a tiny p-value.
    assert p_value > 0.5
