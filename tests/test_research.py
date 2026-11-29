import pytest

from kvr_rapid_fire.research import (
    chronological_partition,
    evaluate_out_of_sample,
    summarize_forward_returns,
)


def make_records(count=100):
    return [{"time": index + 1, "forward_return": 0.01 if index % 3 else -0.005}
            for index in range(count)]


def test_chronological_partition_preserves_order_and_embargo():
    parts = chronological_partition(make_records(), embargo_bars=2)
    assert parts["train"][-1]["time"] < parts["validation"][0]["time"]
    assert parts["validation"][-1]["time"] < parts["test"][0]["time"]
    assert parts["validation"][0]["time"] - parts["train"][-1]["time"] == 3
    assert parts["test"][0]["time"] - parts["validation"][-1]["time"] == 3


def test_split_rejects_unsorted_or_duplicate_timestamps():
    records = make_records()
    records[20] = {**records[20], "time": records[19]["time"]}
    with pytest.raises(ValueError, match="strictly increasing"):
        chronological_partition(records)


def test_split_rejects_non_finite_forward_returns():
    records = make_records()
    records[5] = {**records[5], "forward_return": float("nan")}
    with pytest.raises(ValueError, match="finite"):
        chronological_partition(records)


def test_split_rejects_invalid_embargo_and_fractions():
    with pytest.raises(ValueError, match="embargo"):
        chronological_partition(make_records(), embargo_bars=-1)
    with pytest.raises(ValueError, match="leave a test"):
        chronological_partition(make_records(), train_fraction=0.8, validation_fraction=0.2)


def test_metrics_are_computed_from_supplied_out_of_sample_returns():
    metrics = summarize_forward_returns([
        {"forward_return": 0.10},
        {"forward_return": -0.05},
        {"forward_return": 0.02},
    ])
    assert metrics["sample_count"] == 3
    assert metrics["win_rate"] == pytest.approx(2 / 3)
    assert metrics["profit_factor"] == pytest.approx(2.4)
    assert metrics["compounded_return"] == pytest.approx(1.10 * 0.95 * 1.02 - 1)


def test_evaluation_reports_only_test_partition_metrics():
    result = evaluate_out_of_sample(make_records(100), embargo_bars=3)
    assert result["method"] == "CHRONOLOGICAL_TRAIN_VALIDATION_TEST"
    assert result["train_count"] == 70
    assert result["validation_count"] == 12
    assert result["test_count"] == 12
    assert result["test_metrics"]["sample_count"] == 12
    assert "not net of spread" in result["interpretation"]


def test_drawdown_is_non_negative_and_zero_for_monotonic_gains():
    metrics = summarize_forward_returns([
        {"forward_return": 0.01},
        {"forward_return": 0.02},
        {"forward_return": 0.03},
    ])
    assert metrics["max_drawdown"] == 0
