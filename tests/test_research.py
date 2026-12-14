import math

import pytest

from kvr_rapid_fire.research import (
    apply_transaction_costs,
    audit_ohlc_history,
    build_causal_feature_dataset,
    build_forward_return_records,
    chronological_partition,
    evaluate_cost_adjusted_out_of_sample,
    evaluate_ema_parameter_stability,
    evaluate_out_of_sample,
    evaluate_predictive_model,
    evaluate_predictive_walk_forward,
    run_ema_backtest,
    run_entry_engine_backtest,
    summarize_directional_trade_metrics,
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


def test_walk_forward_folds_expand_training_and_advance_test_windows():
    from kvr_rapid_fire.research import walk_forward_splits

    folds = walk_forward_splits(
        make_records(100), initial_train_fraction=0.5,
        test_fraction=0.1, step_fraction=0.1, embargo_bars=2,
    )
    assert len(folds) == 4
    assert len(folds[1]["train"]) > len(folds[0]["train"])
    assert folds[0]["train"][-1]["time"] < folds[0]["test"][0]["time"]
    assert folds[0]["test"][-1]["time"] < folds[1]["test"][0]["time"]


def test_walk_forward_evaluation_reports_individual_test_folds():
    from kvr_rapid_fire.research import evaluate_walk_forward

    report = evaluate_walk_forward(make_records(100), embargo_bars=1)
    assert report["method"] == "EXPANDING_WINDOW_WALK_FORWARD"
    assert report["fold_count"] == len(report["folds"])
    assert all(fold["metrics"]["sample_count"] == fold["test_count"]
               for fold in report["folds"])


def test_walk_forward_rejects_invalid_test_fraction():
    from kvr_rapid_fire.research import walk_forward_splits

    with pytest.raises(ValueError, match="test_fraction"):
        walk_forward_splits(make_records(100), test_fraction=0)



def make_bars(count=12):
    return [
        {"time": (index + 1) * 60, "open": 100 + index, "high": 102 + index,
         "low": 99 + index, "close": 100 + index}
        for index in range(count)
    ]


def test_forward_labels_calculate_buy_and_sell_returns_from_future_close():
    bars = make_bars(5)
    signals = {60: "BUY", 120: "SELL"}
    labels = build_forward_return_records(bars, signals, horizon_bars=2)
    assert labels[0]["forward_return"] == pytest.approx(102 / 100 - 1)
    assert labels[0]["label_end_time"] == 180
    assert labels[0]["signal"] == "BUY"
    assert labels[1]["forward_return"] == pytest.approx(101 / 103 - 1)
    assert labels[1]["signal"] == "SELL"
    assert labels[0]["horizon_bars"] == 2


def test_forward_labels_skip_neutral_missing_and_incomplete_horizons():
    labels = build_forward_return_records(
        make_bars(5),
        {60: "NEUTRAL", 120: "BUY", 240: "SELL", 300: "BUY"},
        horizon_bars=2,
    )
    assert [record["time"] for record in labels] == [120]
    assert labels[0]["label_end_time"] == 240


def test_forward_labels_reject_invalid_horizon_timestamps_and_closes():
    with pytest.raises(ValueError, match="positive integer"):
        build_forward_return_records(make_bars(), {60: "BUY"}, horizon_bars=0)
    with pytest.raises(ValueError, match="strictly increasing"):
        bars = make_bars()
        bars[2]["time"] = bars[1]["time"]
        build_forward_return_records(bars, {}, horizon_bars=1)
    with pytest.raises(ValueError, match="finite and positive"):
        bars = make_bars()
        bars[1]["close"] = float("nan")
        build_forward_return_records(bars, {}, horizon_bars=1)


def test_forward_labels_reject_unknown_signal_values():
    with pytest.raises(ValueError, match="unsupported signal"):
        build_forward_return_records(make_bars(), {60: "LONG"}, horizon_bars=1)


def test_partition_rejects_forward_label_overlap_across_boundaries():
    records = make_records(100)
    for record in records:
        record["label_end_time"] = record["time"] + 1
    with pytest.raises(ValueError, match="training labels overlap"):
        chronological_partition(records, embargo_bars=0)


def test_partition_accepts_labels_that_end_before_next_partition():
    records = make_records(100)
    for record in records:
        record["label_end_time"] = record["time"]
    parts = chronological_partition(records, embargo_bars=1)
    assert parts["train"][-1]["label_end_time"] < parts["validation"][0]["time"]
    assert parts["validation"][-1]["label_end_time"] < parts["test"][0]["time"]



def test_transaction_costs_subtract_spread_commission_and_two_sided_slippage():
    adjusted = apply_transaction_costs(
        [{"time": 1, "forward_return": 0.01}],
        spread_bps_round_trip=2.0,
        commission_bps_round_trip=1.0,
        slippage_bps_per_side=0.5,
    )
    assert adjusted[0]["gross_forward_return"] == pytest.approx(0.01)
    assert adjusted[0]["estimated_cost_return"] == pytest.approx(0.0004)
    assert adjusted[0]["net_forward_return"] == pytest.approx(0.0096)
    assert adjusted[0]["cost_assumptions_bps"]["total_round_trip_bps"] == 4.0


@pytest.mark.parametrize("value", [-0.1, float("nan"), float("inf")])
def test_transaction_costs_reject_negative_or_non_finite_assumptions(value):
    with pytest.raises(ValueError, match="finite non-negative"):
        apply_transaction_costs(
            [{"forward_return": 0.01}],
            spread_bps_round_trip=value,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )


def test_transaction_costs_reject_non_finite_returns():
    with pytest.raises(ValueError, match="finite"):
        apply_transaction_costs(
            [{"forward_return": float("nan")}],
            spread_bps_round_trip=1,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )


def test_cost_adjusted_evaluation_uses_only_test_partition():
    report = evaluate_cost_adjusted_out_of_sample(
        make_records(100),
        spread_bps_round_trip=2,
        commission_bps_round_trip=1,
        slippage_bps_per_side=0.5,
        embargo_bars=2,
    )
    assert report["method"] == "COST_ADJUSTED_CHRONOLOGICAL_OUT_OF_SAMPLE"
    assert report["test_count"] == report["net_test_metrics"]["sample_count"]
    assert report["gross_test_metrics"]["mean_forward_return"] > (
        report["net_test_metrics"]["mean_forward_return"]
    )
    assert report["cost_assumptions_bps"]["total_round_trip_bps"] == 4
    assert "broker fills" in report["interpretation"]



def test_ema_parameter_stability_uses_shared_test_window_and_explicit_costs():
    bars = []
    for index in range(300):
        close = 100 + 0.02 * index + 2 * math.sin(index / 8)
        bars.append({
            "time": (index + 1) * 60,
            "open": close - 0.1,
            "high": close + 0.3,
            "low": close - 0.3,
            "close": close,
        })
    report = evaluate_ema_parameter_stability(
        bars,
        [
            {"fast_period": 3, "medium_period": 5, "slow_period": 8},
            {"fast_period": 5, "medium_period": 8, "slow_period": 13},
            {"fast_period": 9, "medium_period": 21, "slow_period": 50},
        ],
        horizon_bars=3,
        spread_bps_round_trip=2,
        commission_bps_round_trip=1,
        slippage_bps_per_side=0.5,
        min_test_samples=1,
    )
    assert report["method"] == "EMA_PARAMETER_STABILITY_SHARED_CHRONOLOGICAL_TEST"
    assert report["configuration_count"] == 3
    assert len({item["test_signal_count"] for item in report["configurations"]}) >= 1
    assert all(item["test_signal_count"] >= 1 for item in report["configurations"])
    assert all(item["sufficient_test_sample"] for item in report["configurations"])
    assert report["positive_net_configuration_fraction"] is not None
    assert report["cost_assumptions_bps"]["spread_bps_round_trip"] == 2


def test_ema_parameter_stability_flags_insufficient_test_samples():
    bars = []
    for index in range(180):
        close = 100 + 0.03 * index + __import__("math").sin(index / 5)
        bars.append({
            "time": (index + 1) * 60,
            "open": close - 0.1,
            "high": close + 0.2,
            "low": close - 0.2,
            "close": close,
        })
    report = evaluate_ema_parameter_stability(
        bars,
        [{"fast_period": 3, "medium_period": 5, "slow_period": 8}],
        horizon_bars=2,
        spread_bps_round_trip=1,
        commission_bps_round_trip=0,
        slippage_bps_per_side=0,
        min_test_samples=10_000,
    )
    assert report["qualified_configuration_count"] == 0
    assert report["positive_net_configuration_fraction"] is None
    assert not report["configurations"][0]["sufficient_test_sample"]


def test_ema_parameter_stability_rejects_invalid_period_order():
    bars = make_bars(100)
    with pytest.raises(ValueError, match="fast < medium < slow"):
        evaluate_ema_parameter_stability(
            bars,
            [{"fast_period": 9, "medium_period": 5, "slow_period": 21}],
            horizon_bars=2,
            spread_bps_round_trip=1,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )



def test_ema_backtest_enters_next_bar_and_uses_non_overlapping_trades():
    bars = []
    for index in range(240):
        close = 100 + 0.025 * index + 1.8 * math.sin(index / 7)
        open_price = close - 0.15 * math.cos(index / 4)
        bars.append({
            "time": (index + 1) * 60,
            "open": open_price,
            "high": max(open_price, close) + 0.25,
            "low": min(open_price, close) - 0.25,
            "close": close,
        })
    report = run_ema_backtest(
        bars,
        fast_period=3,
        medium_period=5,
        slow_period=8,
        holding_bars=2,
        spread_bps_round_trip=2,
        commission_bps_round_trip=1,
        slippage_bps_per_side=0.5,
        test_start_fraction=0.5,
    )
    assert report["method"] == "NEXT_BAR_OPEN_FIXED_HORIZON_NON_OVERLAPPING_EMA_BACKTEST"
    assert report["trade_count"] == len(report["trades"])
    assert report["trade_count"] > 0
    for index, trade in enumerate(report["trades"]):
        assert trade["entry_time"] > trade["signal_time"]
        assert trade["net_forward_return"] < trade["gross_forward_return"]
        if index:
            assert report["trades"][index - 1]["exit_time"] <= trade["signal_time"]


def test_ema_backtest_rejects_bad_history_and_invalid_parameters():
    bars = make_bars(100)
    with pytest.raises(ValueError, match="valid, strictly ordered"):
        invalid = make_bars(100)
        invalid[10]["high"] = 0.1
        run_ema_backtest(
            invalid,
            fast_period=3,
            medium_period=5,
            slow_period=8,
            holding_bars=2,
            spread_bps_round_trip=1,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )
    with pytest.raises(ValueError, match="fast < medium < slow"):
        run_ema_backtest(
            bars,
            fast_period=9,
            medium_period=5,
            slow_period=21,
            holding_bars=2,
            spread_bps_round_trip=1,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )


def test_ema_backtest_rejects_insufficient_test_history():
    with pytest.raises(ValueError, match="not enough bars"):
        run_ema_backtest(
            make_bars(20),
            fast_period=3,
            medium_period=5,
            slow_period=8,
            holding_bars=5,
            spread_bps_round_trip=1,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
            test_start_fraction=0.8,
        )



def test_directional_trade_metrics_separate_buy_and_sell_gross_and_net():
    trades = [
        {"direction": "BUY", "gross_forward_return": 0.02, "net_forward_return": 0.018},
        {"direction": "BUY", "gross_forward_return": -0.01, "net_forward_return": -0.012},
        {"direction": "SELL", "gross_forward_return": 0.015, "net_forward_return": 0.013},
    ]
    report = summarize_directional_trade_metrics(trades)
    assert report["BUY"]["trade_count"] == 2
    assert report["SELL"]["trade_count"] == 1
    assert report["BUY"]["gross_metrics"]["sample_count"] == 2
    assert report["BUY"]["net_metrics"]["mean_forward_return"] < (
        report["BUY"]["gross_metrics"]["mean_forward_return"]
    )
    assert report["SELL"]["net_metrics"]["sample_count"] == 1



def make_feature_bars(count=120):
    bars = []
    for index in range(count):
        close = 100 + 0.03 * index + math.sin(index / 5)
        open_price = close - 0.15 * math.cos(index / 3)
        bars.append({
            "time": (index + 1) * 60,
            "open": open_price,
            "high": max(open_price, close) + 0.25,
            "low": min(open_price, close) - 0.25,
            "close": close,
        })
    return bars


def test_causal_feature_dataset_uses_only_past_and_current_bars():
    bars = make_feature_bars(120)
    records = build_causal_feature_dataset(
        bars, horizon_bars=5, min_history_bars=50
    )
    assert records
    assert records[0]["time"] == bars[49]["time"]
    assert records[0]["label_end_time"] == bars[54]["time"]
    assert records[0]["horizon_bars"] == 5
    separation = records[0]["regime_separation_atr"]
    assert separation >= 0
    assert records[0]["regime"] == (
        "TRENDING" if separation >= 0.8
        else "RANGING" if separation <= 0.25
        else "TRANSITIONAL"
    )
    assert records[0]["forward_return"] == pytest.approx(
        bars[54]["close"] / bars[49]["close"] - 1.0
    )
    assert set(records[0]["features"]) == {
        "return_1", "return_5", "return_15",
        "ema9_distance", "ema21_distance", "ema50_distance",
        "ema9_21_spread", "ema21_50_spread", "atr14_fraction",
        "volatility20", "candle_body_fraction", "upper_wick_fraction",
        "lower_wick_fraction", "range_atr",
    }

    changed_future = make_feature_bars(120)
    for index in range(50, len(changed_future)):
        changed_future[index]["open"] *= 1.5
        changed_future[index]["high"] *= 1.5
        changed_future[index]["low"] *= 1.5
        changed_future[index]["close"] *= 1.5
    changed_records = build_causal_feature_dataset(
        changed_future, horizon_bars=5, min_history_bars=50
    )
    assert changed_records[0]["features"] == records[0]["features"]
    assert changed_records[0]["regime"] == records[0]["regime"]
    assert changed_records[0]["regime_separation_atr"] == pytest.approx(separation)
    assert changed_records[0]["forward_return"] != records[0]["forward_return"]


def test_causal_feature_dataset_rejects_invalid_history_and_warmup():
    bars = make_feature_bars(120)
    with pytest.raises(ValueError, match="valid, strictly ordered OHLC"):
        invalid = make_feature_bars(120)
        invalid[60]["high"] = invalid[60]["close"] - 1
        build_causal_feature_dataset(invalid)
    with pytest.raises(ValueError, match="not enough bars"):
        build_causal_feature_dataset(make_feature_bars(52), horizon_bars=5)
    with pytest.raises(ValueError, match="at least 50"):
        build_causal_feature_dataset(bars, min_history_bars=20)


def test_causal_feature_dataset_rejects_bad_horizon_and_non_finite_prices():
    bars = make_feature_bars(120)
    with pytest.raises(ValueError, match="positive integer"):
        build_causal_feature_dataset(bars, horizon_bars=0)
    with pytest.raises(ValueError, match="valid, strictly ordered OHLC"):
        invalid = make_feature_bars(120)
        invalid[70]["close"] = float("nan")
        build_causal_feature_dataset(invalid)



def make_model_records(count=1000):
    records = []
    regimes = ("TRENDING", "RANGING", "TRANSITIONAL")
    for index in range(count):
        direction = 1.0 if index % 10 < 5 else -1.0
        noise = ((index * 17) % 11 - 5) * 0.0002
        records.append({
            "time": (index + 1) * 60,
            "label_end_time": (index + 6) * 60,
            "horizon_bars": 5,
            "forward_return": direction * 0.004 + noise,
            "regime": regimes[index % len(regimes)],
            "features": {
                "momentum": direction,
                "volatility": (index % 7) / 10.0,
            },
        })
    return records


def test_predictive_model_fits_train_only_and_reports_untouched_test_metrics():
    records = make_model_records()
    report = evaluate_predictive_model(
        records,
        spread_bps_round_trip=1.0,
        commission_bps_round_trip=0.5,
        slippage_bps_per_side=0.5,
        embargo_bars=5,
        min_validation_trades=5,
        min_test_trades=5,
    )
    assert report["model"] == "STANDARDIZED_LOGISTIC_REGRESSION"
    assert report["method"] == "TRAIN_ONLY_FIT_VALIDATION_THRESHOLD_UNTOUCHED_TEST"
    assert report["training"]["sample_count"] > report["validation"]["sample_count"]
    assert report["validation"]["selected_confidence_threshold"] is not None
    assert report["test"]["classification"]["sample_count"] == (
        report["split"]["test_end_time"] // 60
        - report["split"]["test_start_time"] // 60
        + 1
    )
    assert report["test"]["selected_threshold_trade_count"] >= 5
    assert report["test"]["net_trade_metrics"]["mean_forward_return"] > 0
    assert report["promotion_gate"]["execution_authorized"] is False
    assert all(
        trade["label_end_time"] > trade["time"]
        for trade in report["test"]["trades"]
    )
    for previous, current in zip(
        report["test"]["trades"], report["test"]["trades"][1:], strict=False
    ):
        assert previous["label_end_time"] <= current["time"]


def test_predictive_model_test_labels_do_not_change_validation_threshold():
    records = make_model_records()
    original = evaluate_predictive_model(
        records,
        spread_bps_round_trip=0,
        commission_bps_round_trip=0,
        slippage_bps_per_side=0,
        embargo_bars=5,
        min_validation_trades=5,
        min_test_trades=5,
    )
    changed = [dict(row, features=dict(row["features"])) for row in records]
    test_start = original["split"]["test_start_time"]
    for row in changed:
        if row["time"] >= test_start:
            row["forward_return"] *= -1
    revised = evaluate_predictive_model(
        changed,
        spread_bps_round_trip=0,
        commission_bps_round_trip=0,
        slippage_bps_per_side=0,
        embargo_bars=5,
        min_validation_trades=5,
        min_test_trades=5,
    )
    assert revised["validation"]["selected_confidence_threshold"] == (
        original["validation"]["selected_confidence_threshold"]
    )


def test_predictive_model_rejects_bad_labels_features_and_overlapping_embargo():
    records = make_model_records(300)
    with pytest.raises(ValueError, match="embargo"):
        evaluate_predictive_model(
            records,
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
            embargo_bars=1,
        )
    invalid = make_model_records(300)
    invalid[10]["features"]["momentum"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        evaluate_predictive_model(
            invalid,
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
            embargo_bars=5,
        )
    with pytest.raises(ValueError, match="spread_bps_round_trip"):
        evaluate_predictive_model(
            records,
            spread_bps_round_trip=-1,
            commission_bps_round_trip=2,
            slippage_bps_per_side=0,
            embargo_bars=5,
        )
    one_class = make_model_records(300)
    for row in one_class:
        row["forward_return"] = abs(row["forward_return"])
    with pytest.raises(ValueError, match="both positive and negative"):
        evaluate_predictive_model(
            one_class,
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
            embargo_bars=5,
        )


def test_predictive_walk_forward_uses_expanding_training_and_disjoint_test_folds():
    report = evaluate_predictive_walk_forward(
        make_model_records(1000),
        spread_bps_round_trip=1.0,
        commission_bps_round_trip=0.5,
        slippage_bps_per_side=0.5,
        initial_train_fraction=0.40,
        validation_fraction=0.10,
        test_fraction=0.10,
        step_fraction=0.10,
        embargo_bars=5,
        min_validation_trades=5,
        min_test_trades=5,
        model_epochs=30,
    )
    assert report["status"] == "COMPLETED"
    assert report["fold_count"] >= 3
    assert report["test_folds_non_overlapping"] is True
    assert report["pooled_net_test_metrics"] is not None
    assert report["total_test_trades"] >= 15
    assert report["regime_definition"]["method"] == "ABS_EMA9_EMA50_SEPARATION_DIVIDED_BY_ATR14"
    regime_coverage = report["heldout_regime_sample_counts"]
    assert set(regime_coverage) == {"TRENDING", "RANGING", "TRANSITIONAL"}
    assert sum(row["sample_count"] for row in regime_coverage.values()) == sum(
        fold["test_count"] for fold in report["folds"]
    )
    regime_trades = report["heldout_regime_trade_metrics"]
    assert sum(row["trade_count"] for row in regime_trades.values()) == report["total_test_trades"]
    assert all(row["net_metrics"] is not None for row in regime_trades.values())
    scenarios = report["cost_stress"]
    assert [row["cost_multiplier"] for row in scenarios] == [1.0, 1.5, 2.0, 3.0]
    assert scenarios[0]["pooled_net_test_metrics"]["mean_forward_return"] == pytest.approx(
        report["pooled_net_test_metrics"]["mean_forward_return"]
    )
    assert all(
        scenarios[index]["pooled_net_test_metrics"]["mean_forward_return"]
        > scenarios[index + 1]["pooled_net_test_metrics"]["mean_forward_return"]
        for index in range(len(scenarios) - 1)
    )
    assert len({row["total_test_trades"] for row in scenarios}) == 1
    for scenario in scenarios:
        assert sum(
            row["trade_count"] for row in scenario["regime_trade_metrics"].values()
        ) == scenario["total_test_trades"]
    for previous, current in zip(report["folds"], report["folds"][1:], strict=False):
        assert previous["train_count"] < current["train_count"]
        assert previous["test_end_time"] < current["test_start_time"]
        assert previous["next_test_start_time"] == current["test_start_time"]
        assert previous["selected_confidence_threshold"] is not None
        assert sum(
            row["sample_count"]
            for row in previous["test_regime_sample_counts"].values()
        ) == previous["test_count"]


def test_walk_forward_threshold_is_not_selected_using_its_test_labels():
    records = make_model_records(1000)
    original = evaluate_predictive_walk_forward(
        records,
        spread_bps_round_trip=0,
        commission_bps_round_trip=0,
        slippage_bps_per_side=0,
        initial_train_fraction=0.40,
        validation_fraction=0.10,
        test_fraction=0.10,
        step_fraction=0.10,
        embargo_bars=5,
        min_validation_trades=5,
        min_test_trades=5,
        model_epochs=30,
    )
    first_fold = original["folds"][0]
    changed = [
        {**row, "features": dict(row["features"])}
        for row in records
    ]
    for row in changed:
        if first_fold["test_start_time"] <= row["time"] <= first_fold["test_end_time"]:
            row["forward_return"] = -float(row["forward_return"])
    altered = evaluate_predictive_walk_forward(
        changed,
        spread_bps_round_trip=0,
        commission_bps_round_trip=0,
        slippage_bps_per_side=0,
        initial_train_fraction=0.40,
        validation_fraction=0.10,
        test_fraction=0.10,
        step_fraction=0.10,
        embargo_bars=5,
        min_validation_trades=5,
        min_test_trades=5,
        model_epochs=30,
    )
    assert altered["folds"][0]["selected_confidence_threshold"] == (
        first_fold["selected_confidence_threshold"]
    )
    assert altered["folds"][0]["validation_selected_net_mean_return"] == (
        first_fold["validation_selected_net_mean_return"]
    )


def test_predictive_walk_forward_rejects_label_leakage_and_overlapping_test_steps():
    records = make_model_records(1000)
    with pytest.raises(ValueError, match="training labels overlap validation"):
        evaluate_predictive_walk_forward(
            records,
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
            embargo_bars=1,
            min_validation_trades=5,
            min_test_trades=5,
        )
    with pytest.raises(ValueError, match="step_fraction must be at least test_fraction"):
        evaluate_predictive_walk_forward(
            records,
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
            step_fraction=0.05,
            test_fraction=0.10,
            embargo_bars=5,
        )


def test_predictive_walk_forward_rejects_insufficient_history_and_bad_costs():
    with pytest.raises(ValueError, match="at least 50 predictive records"):
        evaluate_predictive_walk_forward(
            make_model_records(40),
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )
    with pytest.raises(ValueError, match="finite and non-negative"):
        evaluate_predictive_walk_forward(
            make_model_records(1000),
            spread_bps_round_trip=-1,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )



def test_entry_engine_backtest_reports_actual_engine_and_explicit_costs():
    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 100.0,
        "high": 100.1,
        "low": 99.9,
        "close": 100.0,
    } for index in range(120)]
    report = run_entry_engine_backtest(
        "EURUSD",
        bars,
        engine="A",
        spread_bps_round_trip=1.0,
        commission_bps_round_trip=0.2,
        slippage_bps_per_side=0.1,
    )
    assert report["method"] == "ACTUAL_ENTRY_ENGINE_NEXT_BAR_OPEN_OHLC_STOP_TARGET"
    assert report["symbol"] == "EURUSD"
    assert report["engine"] == "A"
    assert report["trade_count"] == 0
    assert report["net_metrics"] is None
    assert report["cost_assumptions_bps"]["spread_bps_round_trip"] == 1.0


def test_entry_engine_backtest_rejects_unimplemented_engine_b():
    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 100.0,
        "high": 100.1,
        "low": 99.9,
        "close": 100.0,
    } for index in range(120)]
    with pytest.raises(ValueError, match="only implemented research engines A and C"):
        run_entry_engine_backtest(
            "GBPUSD",
            bars,
            engine="B",
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )


def test_entry_engine_backtest_rejects_symbols_outside_approved_universe():
    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 100.0,
        "high": 100.1,
        "low": 99.9,
        "close": 100.0,
    } for index in range(120)]
    with pytest.raises(ValueError, match="restricted to XAUUSD, EURUSD, and GBPUSD"):
        run_entry_engine_backtest(
            "BTCUSD",
            bars,
            engine="A",
            spread_bps_round_trip=0,
            commission_bps_round_trip=0,
            slippage_bps_per_side=0,
        )


def test_entry_engine_backtest_gap_through_stop_uses_worse_next_open(monkeypatch):
    from kvr_rapid_fire import entry_engines

    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 100.0,
        "high": 100.2,
        "low": 99.8,
        "close": 100.0,
    } for index in range(120)]
    # Test window begins at index 84; next-bar entry gaps below the BUY stop.
    bars[85].update({"open": 98.0, "high": 98.5, "low": 97.5, "close": 98.0})

    def signal_once(symbol, history):
        if len(history) == 85:
            return entry_engines.EntrySignal(
                "A", symbol, "READY", "BUY", "test", history[-1]["time"],
                100.0, 99.0, 102.0, 99.0, "TEST",
            )
        return entry_engines.EntrySignal(
            "A", symbol, "WAIT", "NEUTRAL", "no signal", history[-1]["time"]
        )

    monkeypatch.setattr(entry_engines, "evaluate_ema_touch_reject", signal_once)
    report = run_entry_engine_backtest(
        "EURUSD", bars, engine="A", spread_bps_round_trip=0,
        commission_bps_round_trip=0, slippage_bps_per_side=0,
    )
    assert report["trade_count"] == 1
    trade = report["trades"][0]
    assert trade["exit_reason"] == "STOP_GAP_AT_ENTRY"
    assert trade["exit_price"] == 98.0
    assert trade["gross_forward_return"] == pytest.approx(-0.02)


def test_entry_engine_backtest_resolves_same_bar_stop_target_against_strategy(monkeypatch):
    from kvr_rapid_fire import entry_engines

    bars = [{
        "time": 1_700_000_000 + index * 60,
        "open": 100.0,
        "high": 100.2,
        "low": 99.8,
        "close": 100.0,
    } for index in range(120)]
    # The signal candle is index 84; next bar touches both stop and target.
    bars[85].update({"open": 100.0, "high": 103.0, "low": 98.0, "close": 101.0})

    def signal_once(symbol, history):
        if len(history) == 85:
            return entry_engines.EntrySignal(
                "A", symbol, "READY", "BUY", "test", history[-1]["time"],
                100.0, 99.0, 102.0, 99.0, "TEST",
            )
        return entry_engines.EntrySignal(
            "A", symbol, "WAIT", "NEUTRAL", "no signal", history[-1]["time"]
        )

    monkeypatch.setattr(entry_engines, "evaluate_ema_touch_reject", signal_once)
    report = run_entry_engine_backtest(
        "EURUSD", bars, engine="A", spread_bps_round_trip=0,
        commission_bps_round_trip=0, slippage_bps_per_side=0,
    )
    assert report["trade_count"] == 1
    trade = report["trades"][0]
    assert trade["exit_reason"] == "STOP_LOSS"
    assert trade["exit_price"] == 99.0
