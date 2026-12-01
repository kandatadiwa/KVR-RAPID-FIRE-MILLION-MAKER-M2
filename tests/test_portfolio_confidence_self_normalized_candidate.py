from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from statistics import NormalDist

import pytest

from kvr_rapid_fire.portfolio_confidence_self_normalized_candidate import (
    CANDIDATE_ALPHA,
    SELF_NORMALIZED_CRITICAL,
    _self_normalized_mean_statistic,
    summarize_self_normalized_log_return_gate,
)



_RUNNER_PATH = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "run_portfolio_gate_self_normalized_candidate_calibration.py"
)
_RUNNER_SPEC = importlib.util.spec_from_file_location(
    "run_portfolio_gate_self_normalized_candidate_calibration", _RUNNER_PATH
)
if _RUNNER_SPEC is None or _RUNNER_SPEC.loader is None:
    raise RuntimeError("Could not load the self-normalized calibration runner.")
_RUNNER = importlib.util.module_from_spec(_RUNNER_SPEC)
_RUNNER_SPEC.loader.exec_module(_RUNNER)


def test_calibration_runner_uses_full_wilson_z_multiplier() -> None:
    lower, upper = _RUNNER._wilson_interval(
        10, 400, NormalDist().inv_cdf(0.975)
    )

    assert lower == pytest.approx(0.0136350917, abs=1e-10)
    assert upper == pytest.approx(0.0454015879, abs=1e-10)

def _folds(count: int = 5) -> list[dict[str, int]]:
    return [{"trade_count": 20} for _ in range(count)]


def test_self_normalized_statistic_is_invariant_to_positive_scale() -> None:
    values = [
        math.sin(index / 4.0) + 0.2 * math.cos(index / 7.0)
        for index in range(100)
    ]
    first = _self_normalized_mean_statistic(values)
    second = _self_normalized_mean_statistic([3.0 * value for value in values])

    assert second[0] == pytest.approx(3.0 * first[0])
    assert second[1] == pytest.approx(3.0 * first[1])
    assert second[2] == pytest.approx(first[2], rel=1e-12)


def test_self_normalized_gate_uses_predeclared_critical_value() -> None:
    returns = [
        0.10 + (index % 7 - 3) * 0.0001
        for index in range(100)
    ]
    report = summarize_self_normalized_log_return_gate(returns, _folds())

    assert report["status"] == "CANDIDATE_QUALIFIED_FOR_FURTHER_DEMO_RESEARCH"
    assert report["alpha_one_sided"] == CANDIDATE_ALPHA == 0.025
    assert report["self_normalized_critical_value"] == SELF_NORMALIZED_CRITICAL == 6.82
    assert report["reference_distribution"] == "GAUSSIAN_RANDOM_WALK_SELF_NORMALIZED"
    assert report["candidate_method"] == (
        "SELF_NORMALIZED_PARTIAL_SUM_BRIDGE_ON_MEAN_LOG_RETURN"
    )
    assert report["production_gate_changed"] is False
    assert report["execution_authorized"] is False


def test_self_normalized_gate_does_not_qualify_negative_mean_returns() -> None:
    returns = [
        -0.01 + (index % 7 - 3) * 0.0001
        for index in range(100)
    ]
    report = summarize_self_normalized_log_return_gate(returns, _folds())

    assert report["status"] == "NOT_QUALIFIED"
    assert report["lower_mean_log_return"] < 0


def test_self_normalized_gate_rejects_unvalidated_sample_size() -> None:
    returns = [
        0.01 + (index % 7 - 3) * 0.0001
        for index in range(150)
    ]
    report = summarize_self_normalized_log_return_gate(returns, _folds())

    assert report["status"] == "UNVALIDATED_SAMPLE_SIZE"
    assert report["supported_sample_sizes"] == [100, 250]


def test_self_normalized_gate_rejects_invalid_simple_returns() -> None:
    report = summarize_self_normalized_log_return_gate(
        [0.01, -1.0, 0.02], _folds()
    )
    assert report["status"] == "INVALID_RETURN_SEQUENCE"


def test_self_normalized_gate_requires_minimum_observations_and_folds() -> None:
    returns = [
        0.001 + (index % 3) * 0.0001
        for index in range(100)
    ]
    report = summarize_self_normalized_log_return_gate(
        returns, _folds(4), minimum_folds=5
    )

    assert report["status"] == "INSUFFICIENT_EVIDENCE"


def test_self_normalized_gate_rejects_zero_variance() -> None:
    report = summarize_self_normalized_log_return_gate(
        [0.001] * 100, _folds()
    )
    assert report["status"] == "INVALID_VARIANCE"
