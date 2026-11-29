import pytest

from kvr_rapid_fire.research import (
    audit_ohlc_history,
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


def test_history_audit_reports_large_gaps_without_calendar_assumptions():
    bars = [
        {"time": 100, "open": 1, "high": 1.2, "low": 0.9, "close": 1.1},
        {"time": 160, "open": 1.1, "high": 1.3, "low": 1.0, "close": 1.2},
        {"time": 3600, "open": 1.2, "high": 1.4, "low": 1.1, "close": 1.3},
    ]
    report = audit_ohlc_history(bars)
    assert report["bar_count"] == 3
    assert report["gap_count"] == 1
    assert report["max_gap_seconds"] == 3440
    assert report["calendar_adjustment_applied"] is False


def test_history_audit_counts_duplicates_out_of_order_and_invalid_ohlc():
    bars = [
        {"time": 100, "open": 1, "high": 1.2, "low": 0.9, "close": 1.1},
        {"time": 100, "open": 1, "high": 1.2, "low": 0.9, "close": 1.1},
        {"time": 90, "open": 1, "high": 0.8, "low": 0.9, "close": 1.1},
    ]
    report = audit_ohlc_history(bars)
    assert report["duplicate_timestamp_count"] == 1
    assert report["out_of_order_timestamp_count"] == 1
    assert report["invalid_ohlc_count"] == 1


def test_history_audit_rejects_non_positive_gap_configuration():
    with pytest.raises(ValueError, match="positive"):
        audit_ohlc_history([], expected_interval_seconds=0)
