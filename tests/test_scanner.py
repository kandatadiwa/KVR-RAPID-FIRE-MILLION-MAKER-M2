from datetime import UTC, datetime

import pytest

from kvr_rapid_fire.scanner import MarketScanner


def make_bars(count=100):
    rows = []
    price = 100.0
    for index in range(count):
        previous = price
        price += 0.08
        rows.append({
            "time": 1_700_000_000 + index * 60,
            "open": previous,
            "high": price + 0.04,
            "low": previous - 0.04,
            "close": price,
        })
    return rows


class FakeAdapter:
    def __init__(self, mode="DEMO", bars=None):
        self.mode = mode
        self.bars = bars if bars is not None else make_bars()
        self.rate_requests = []
        self.tick_snapshot = {
            "bid": 108.0, "ask": 108.01,
            "time_msc": int(datetime.now(UTC).timestamp() * 1000),
            "last": 108.0, "volume": 0.0,
        }
        self.tick_rows = []
        self.tick_history_requests = []

    def account_snapshot(self):
        return {"trade_mode": self.mode}

    def market_watch_symbols(self):
        return ["TEST"]

    def symbol_info(self, symbol):
        return {
            "trade_mode": "FULL",
            "tick_size": 0.01,
            "tick_value": 1.0,
            "volume_min": 0.01,
            "volume_step": 0.01,
        }

    def tick(self, symbol):
        return dict(self.tick_snapshot)

    def ticks_from(self, symbol, since_time_msc, count=5000):
        self.tick_history_requests.append((symbol, since_time_msc, count))
        return list(self.tick_rows)

    def m1_rates(self, symbol, count):
        return self.bars

    def rates(self, symbol, timeframe, count):
        self.rate_requests.append((symbol, timeframe, count))
        return make_bars(count)


def test_scanner_includes_per_symbol_history_quality():
    report = MarketScanner(FakeAdapter()).scan()
    assert report["history_quality"]["TEST"]["bar_count"] == 100
    assert report["history_quality"]["TEST"]["gap_count"] == 0
    assert report["ranked"][0]["symbol"] == "TEST"
    interactions = report["ranked"][0]["ema_interactions"]
    assert [item["ema"] for item in interactions] == ["EMA9", "EMA21", "EMA50"]
    assert all(item["event"] in {"TOUCH", "APPROACH", "CLEAR", "CROSS_UP", "CROSS_DOWN"}
               for item in interactions)


def test_scanner_reports_history_gaps_without_aborting_scan():
    bars = make_bars()
    bars[-1] = {**bars[-1], "time": bars[-2]["time"] + 600}
    report = MarketScanner(FakeAdapter(bars=bars)).scan()
    assert report["history_quality"]["TEST"]["gap_count"] == 1


def test_scanner_refuses_non_demo_account():
    with pytest.raises(RuntimeError, match="not DEMO"):
        MarketScanner(FakeAdapter(mode="REAL")).scan()


@pytest.mark.parametrize("missing", ["info", "tick"])
def test_scanner_keeps_symbol_assessment_when_ema_quote_inputs_are_unavailable(missing):
    adapter = FakeAdapter()
    if missing == "info":
        adapter.symbol_info = lambda symbol: None
    else:
        adapter.tick = lambda symbol: None

    report = MarketScanner(adapter).scan()

    assert report["assessed_count"] == 1
    assert report["ranked"][0]["eligible"] is False
    assert report["ranked"][0]["ema_interactions"] is None
    assert report["ema_journal_errors"] == []


def test_scanner_exposes_m15_m5_m1_context_without_changing_entry_setup():
    adapter = FakeAdapter()
    report = MarketScanner(adapter).scan()
    row = report["ranked"][0]
    context = row["multi_timeframe_context"]
    assert context["status"] == "READY"
    assert context["m15_ema_bias"] == "BULLISH"
    assert context["m1_entry_direction"] == row["direction"]
    assert context["m1_ema_bias"] == {"BUY": "BULLISH", "SELL": "BEARISH"}.get(
        row["direction"], "NEUTRAL",
    )
    assert context["alignment"] in {
        "FULLY_ALIGNED", "LOWER_TIMEFRAME_ALIGNED", "MIXED", "CONFLICTING"
    }
    assert adapter.rate_requests == [("TEST", "M5", 200), ("TEST", "M15", 200)]


def test_scanner_caches_context_timeframes_but_refreshes_m1_scan():
    adapter = FakeAdapter()
    scanner = MarketScanner(adapter)
    scanner.scan()
    first_context_requests = list(adapter.rate_requests)
    scanner.scan()
    assert adapter.rate_requests == first_context_requests


def test_scanner_attaches_observation_only_scenario_analysis_without_changing_setup():
    report = MarketScanner(FakeAdapter()).scan()
    row = report["ranked"][0]
    scenario = row["scenario_analysis"]

    assert scenario["status"] == "OBSERVATION_ONLY"
    assert scenario["calibration_status"] == "NOT_CALIBRATED"
    assert scenario["ranking_method"] == "UNWEIGHTED_EVIDENCE_POINTS_NOT_PROBABILITY"
    assert len(scenario["scenarios"]) == 5
    assert row["setup"] is False


def test_scanner_persists_scenario_snapshots_only_when_context_is_ready(tmp_path):
    scanner = MarketScanner(FakeAdapter())
    from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal

    scanner.scenario_journal = ScenarioHypothesisJournal(
        tmp_path / "scenario_hypotheses.jsonl"
    )
    report = scanner.scan()

    assert report["scenario_journal_errors"] == []
    records = scanner.scenario_journal.read_records()
    assert len(records) == 1
    assert records[0]["scenario_analysis"]["status"] == "OBSERVATION_ONLY"
    assert records[0]["m1_bar_time"] > 0
    assert records[0]["observed_at"] == datetime.fromtimestamp(
        scanner.adapter.tick_snapshot["time_msc"] / 1000.0, tz=UTC,
    ).isoformat()
    assert records[0]["quote_mid"] == pytest.approx(108.005)


def test_scanner_does_not_journal_scenario_without_a_valid_broker_quote(tmp_path):
    adapter = FakeAdapter()
    adapter.tick = lambda symbol: None
    scanner = MarketScanner(adapter)
    from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal

    scanner.scenario_journal = ScenarioHypothesisJournal(
        tmp_path / "scenario_hypotheses.jsonl"
    )
    report = scanner.scan()

    assert report["scenario_journal_errors"] == []
    assert scanner.scenario_journal.read_records() == []


@pytest.mark.parametrize(
    "invalid_tick",
    [
        {"time_msc": 0, "bid": 108.0, "ask": 108.01},
        {"time_msc": 1_700_000_000_000, "bid": 0.0, "ask": 108.01},
        {"time_msc": 1_700_000_000_000, "bid": 108.0, "ask": 108.0},
        {"time_msc": 1_700_000_000_000, "bid": float("nan"), "ask": 108.01},
    ],
)
def test_scanner_skips_scenario_journal_for_invalid_broker_quote(tmp_path, invalid_tick):
    adapter = FakeAdapter()
    adapter.tick = lambda symbol: invalid_tick
    scanner = MarketScanner(adapter)
    from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal

    scanner.scenario_journal = ScenarioHypothesisJournal(
        tmp_path / "scenario_hypotheses.jsonl"
    )
    report = scanner.scan()

    assert report["scenario_journal_errors"] == []
    assert scanner.scenario_journal.read_records() == []


def _tick_row(time_msc, bid, ask):
    return {
        "symbol": "TEST",
        "time": time_msc // 1000,
        "time_msc": time_msc,
        "bid": bid,
        "ask": ask,
        "last": (bid + ask) / 2,
        "volume": 0.0,
        "volume_real": 0.0,
        "flags": 0,
    }


def test_scanner_processes_ordered_tick_history_and_deduplicates_overlap():
    adapter = FakeAdapter()
    scanner = MarketScanner(adapter)

    baseline = scanner.scan()
    base_time = adapter.tick_snapshot["time_msc"]
    assert baseline["ranked"][0]["ema_tick_feed"]["status"] == "BASELINED_LATEST_QUOTE"
    assert baseline["ranked"][0]["ema_tick_feed"]["ticks_processed"] == 1

    adapter.tick_rows = [
        {**adapter.tick_snapshot, "volume_real": 0.0, "flags": 0},  # repeated baseline boundary
        _tick_row(base_time + 50, 107.98, 107.99),
        _tick_row(base_time + 100, 108.02, 108.03),
    ]
    second = scanner.scan()
    feed = second["ranked"][0]["ema_tick_feed"]
    assert feed["status"] == "MT5_TICK_HISTORY"
    assert feed["ticks_received"] == 3
    assert feed["ticks_processed"] == 2
    assert feed["last_tick_time_msc"] == base_time + 100
    assert adapter.tick_history_requests[-1] == ("TEST", base_time, 5000)

    third = scanner.scan()
    repeated = third["ranked"][0]["ema_tick_feed"]
    assert repeated["ticks_received"] == 3
    assert repeated["ticks_processed"] == 0
    assert repeated["last_tick_time_msc"] == base_time + 100


def test_scanner_reports_truncated_tick_history_batch():
    adapter = FakeAdapter()
    scanner = MarketScanner(adapter)
    scanner.ema_tick_batch_size = 2
    scanner.scan()
    base_time = adapter.tick_snapshot["time_msc"]
    adapter.tick_rows = [
        _tick_row(base_time + 10, 108.0, 108.01),
        _tick_row(base_time + 20, 108.01, 108.02),
    ]

    report = scanner.scan()
    feed = report["ranked"][0]["ema_tick_feed"]
    assert feed["status"] == "MT5_TICK_HISTORY_BATCH_LIMIT_REACHED"
    assert feed["batch_limit_reached"] is True
    assert feed["ticks_processed"] == 2


def test_scanner_falls_back_to_latest_quote_and_reports_tick_history_error():
    adapter = FakeAdapter()
    scanner = MarketScanner(adapter)
    scanner.scan()

    def fail_history(symbol, since_time_msc, count=5000):
        raise RuntimeError("tick history offline")

    adapter.ticks_from = fail_history
    base_time = adapter.tick_snapshot["time_msc"]
    adapter.tick_snapshot = _tick_row(base_time + 100, 108.02, 108.03)

    report = scanner.scan()
    feed = report["ranked"][0]["ema_tick_feed"]
    assert feed["status"] == "LATEST_QUOTE_FALLBACK"
    assert "tick history offline" in feed["error"]
    assert feed["ticks_processed"] == 1
    assert report["ema_tick_history_errors"][0]["symbol"] == "TEST"


def test_scanner_attaches_quote_dynamics_from_broker_tick_sequence():
    adapter = FakeAdapter()
    scanner = MarketScanner(adapter)

    baseline = scanner.scan()
    first_dynamics = baseline["ranked"][0]["tick_dynamics"]
    assert first_dynamics["status"] == "WARMING_UP"
    assert first_dynamics["sample_count"] == 1

    base_time = adapter.tick_snapshot["time_msc"]
    adapter.tick_rows = [
        _tick_row(base_time + 500, 108.01, 108.02),
        _tick_row(base_time + 1000, 108.03, 108.04),
    ]
    adapter.tick_snapshot = _tick_row(base_time + 1000, 108.03, 108.04)

    report = scanner.scan()
    dynamics = report["ranked"][0]["tick_dynamics"]

    assert dynamics["status"] == "READY"
    assert dynamics["sample_count"] == 3
    assert dynamics["quote_direction"] == "UP"
    assert dynamics["tick_rate_per_second"] == pytest.approx(2.0)
    assert dynamics["mid_velocity_bps_per_second"] > 0
    assert dynamics["measurement"] == (
        "QUOTE_MIDPOINT_DYNAMICS_NOT_AGGRESSOR_SIDE_ORDER_FLOW"
    )
    # Tick dynamics remain telemetry only: the existing entry setup is unchanged.
    assert report["ranked"][0]["setup"] is False
