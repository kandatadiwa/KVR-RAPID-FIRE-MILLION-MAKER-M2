from __future__ import annotations

from math import comb

import pytest

from kvr_rapid_fire.bootstrap_calibration import (
    _exact_mcnemar_p_value,
    _hac_mean_standard_error,
    _paired_rejection_difference_interval,
    _studentized_block_bootstrap_p_value,
    calibrate_studentized_bootstrap_null,
)


def test_hac_standard_error_is_positive_for_nonconstant_series() -> None:
    assert _hac_mean_standard_error([1.0, -1.0, 0.5, -0.5] * 10) > 0


def test_hac_standard_error_validates_explicit_bandwidth() -> None:
    values = [1.0, -1.0, 0.5, -0.5] * 10
    assert _hac_mean_standard_error(values, lag_count=0) > 0
    with pytest.raises(ValueError, match="lag_count"):
        _hac_mean_standard_error(values, lag_count=40)
    with pytest.raises(ValueError, match="integer"):
        _hac_mean_standard_error(values, lag_count=True)


def test_studentized_bootstrap_is_deterministic_and_valid() -> None:
    values = [0.01, -0.005, 0.02, -0.01, 0.004] * 20
    first = _studentized_block_bootstrap_p_value(
        values, replicates=120, seed=7
    )
    second = _studentized_block_bootstrap_p_value(
        values, replicates=120, seed=7
    )
    assert first == second
    assert first[0] == pytest.approx(sum(values) / len(values))
    assert 0 < first[1] <= 1
    assert first[2] >= 2


def test_studentized_bootstrap_rejects_bad_evidence_and_configuration() -> None:
    with pytest.raises(ValueError, match="at least 20"):
        _studentized_block_bootstrap_p_value([0.1] * 10, replicates=100, seed=1)
    with pytest.raises(ValueError, match="at least 100"):
        _studentized_block_bootstrap_p_value([0.1] * 20, replicates=99, seed=1)
    with pytest.raises(ValueError, match="finite"):
        _studentized_block_bootstrap_p_value([0.1] * 19 + [float("nan")], replicates=100, seed=1)


def test_calibration_comparison_is_deterministic_and_reports_both_methods() -> None:
    kwargs = {
        "simulation_replicates": 100,
        "bootstrap_replicates": 100,
        "sample_sizes": (30,),
        "autocorrelations": (0.0, 0.5),
        "distributions": ("GAUSSIAN", "STUDENT_T5"),
        "seed": 41,
    }
    first = calibrate_studentized_bootstrap_null(**kwargs)
    second = calibrate_studentized_bootstrap_null(**kwargs)
    assert first == second
    assert first["production_method_changed"] is False
    assert len(first["scenarios"]) == 8
    assert len(first["paired_comparisons"]) == 4
    for row in first["paired_comparisons"]:
        total = (
            row["both_reject"]
            + row["raw_only_reject"]
            + row["studentized_only_reject"]
            + row["neither_reject"]
        )
        assert total == row["simulations"]
        assert 0.0 <= row["exact_mcnemar_p_value"] <= 1.0
    assert {row["method"] for row in first["scenarios"]} == {
        "CENTERED_RAW_MEAN",
        "HAC_STUDENTIZED",
    }
    for row in first["scenarios"]:
        assert row["monte_carlo_95_ci_lower"] <= row["empirical_type_i_error"]
        assert row["empirical_type_i_error"] <= row["monte_carlo_95_ci_upper"]


def test_calibration_runs_block_length_and_bandwidth_sensitivity() -> None:
    result = calibrate_studentized_bootstrap_null(
        simulation_replicates=100,
        bootstrap_replicates=100,
        sample_sizes=(30,),
        autocorrelations=(0.0,),
        distributions=("GAUSSIAN",),
        block_lengths=(3, 6),
        hac_lag_counts=(1, 4),
        seed=99,
    )
    assert len(result["scenarios"]) == 8
    assert {row["block_length"] for row in result["scenarios"]} == {3, 6}
    assert {row["hac_lag_count"] for row in result["scenarios"]} == {1, 4}
    raw_rows = [
        row for row in result["scenarios"] if row["method"] == "CENTERED_RAW_MEAN"
    ]
    for block_length in (3, 6):
        paired_raw_rates = {
            row["empirical_type_i_error"]
            for row in raw_rows
            if row["block_length"] == block_length
        }
        assert len(paired_raw_rates) == 1
    assert result["production_method_changed"] is False
    assert len(result["paired_comparisons"]) == 4
    for row in result["paired_comparisons"]:
        total = (
            row["both_reject"]
            + row["raw_only_reject"]
            + row["studentized_only_reject"]
            + row["neither_reject"]
        )
        assert total == row["simulations"]
    for row in result["scenarios"]:
        assert row["monte_carlo_95_ci_lower"] <= row["empirical_type_i_error"]
        assert row["empirical_type_i_error"] <= row["monte_carlo_95_ci_upper"]


def test_calibration_comparison_validates_grid() -> None:
    with pytest.raises(ValueError, match="sample_sizes"):
        calibrate_studentized_bootstrap_null(sample_sizes=(10,))
    with pytest.raises(ValueError, match="autocorrelations"):
        calibrate_studentized_bootstrap_null(autocorrelations=(1.0,))
    with pytest.raises(ValueError, match="block_lengths"):
        calibrate_studentized_bootstrap_null(block_lengths=(0,))
    with pytest.raises(ValueError, match="hac_lag_counts"):
        calibrate_studentized_bootstrap_null(hac_lag_counts=(-1,))


def test_exact_mcnemar_p_value_handles_discordant_pairs() -> None:
    assert _exact_mcnemar_p_value(0, 0) == 1.0
    assert _exact_mcnemar_p_value(10, 0) == pytest.approx(2 / 2**10)
    assert _exact_mcnemar_p_value(0, 10) == pytest.approx(2 / 2**10)
    assert _exact_mcnemar_p_value(5, 5) == 1.0
    assert _exact_mcnemar_p_value(8, 2) == pytest.approx(
        2 * sum(comb(10, k) for k in range(3)) / 2**10
    )


def test_paired_rejection_difference_interval_uses_discordant_pairs() -> None:
    difference, standard_error, lower, upper = _paired_rejection_difference_interval(
        20, 10, 100
    )
    assert difference == pytest.approx(0.1)
    assert standard_error > 0
    assert lower < difference < upper
    assert -1.0 <= lower <= upper <= 1.0


def test_paired_rejection_difference_interval_handles_no_discordance() -> None:
    assert _paired_rejection_difference_interval(0, 0, 100) == (0.0, 0.0, 0.0, 0.0)


def test_paired_rejection_difference_interval_validates_counts() -> None:
    with pytest.raises(ValueError, match="simulations"):
        _paired_rejection_difference_interval(0, 0, 1)
    with pytest.raises(ValueError, match="discordant pairs"):
        _paired_rejection_difference_interval(51, 50, 100)
    with pytest.raises(ValueError, match="raw_only"):
        _paired_rejection_difference_interval(-1, 0, 100)


def test_multi_bandwidth_hac_matches_individual_standard_errors() -> None:
    from kvr_rapid_fire.bootstrap_calibration import (
        _hac_mean_standard_error,
        _hac_mean_standard_errors,
    )

    values = [0.012, -0.004, 0.006, -0.009, 0.003] * 20
    bandwidths = (0, 1, 4, 8, 12)
    combined = _hac_mean_standard_errors(values, lag_counts=bandwidths)
    for bandwidth in bandwidths:
        assert combined[bandwidth] == pytest.approx(
            _hac_mean_standard_error(values, lag_count=bandwidth),
            rel=1e-12,
            abs=1e-15,
        )


def test_multi_bandwidth_hac_rejects_invalid_bandwidths() -> None:
    from kvr_rapid_fire.bootstrap_calibration import _hac_mean_standard_errors

    with pytest.raises(ValueError, match="must not be empty"):
        _hac_mean_standard_errors([1.0, 2.0], lag_counts=())
    with pytest.raises(ValueError, match="integers"):
        _hac_mean_standard_errors([1.0, 2.0], lag_counts=(True,))
    with pytest.raises(ValueError, match="between zero"):
        _hac_mean_standard_errors([1.0, 2.0], lag_counts=(2,))
