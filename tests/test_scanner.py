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
        return {
            "bid": 108.0,
            "ask": 108.01,
            "time_msc": int(datetime.now(UTC).timestamp() * 1000),
        }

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
