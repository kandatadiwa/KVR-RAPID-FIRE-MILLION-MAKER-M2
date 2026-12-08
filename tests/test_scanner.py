import math
from datetime import UTC, datetime

import pytest

from kvr_rapid_fire.ema_journal import EMAInteractionJournal
from kvr_rapid_fire.intelligence import atr, ema
from kvr_rapid_fire.scanner import MarketScanner


def make_bars(count=100, *, step_seconds=60, last_time=None, trend=0.08):
    rows = []
    price = 100.0
    if last_time is None:
        last_time = 1_700_000_000 + (count - 1) * step_seconds
    first_time = last_time - (count - 1) * step_seconds
    for index in range(count):
        previous = price
        price += trend
        rows.append({
            "time": first_time + index * step_seconds,
            "open": previous,
            "high": max(previous, price) + 0.04,
            "low": min(previous, price) - 0.04,
            "close": price,
        })
    return rows


def make_wavy_bars(count=160, *, last_time=None, trend=0.04):
    if last_time is None:
        last_time = (int(datetime.now(UTC).timestamp()) // 60) * 60 - 60
    first_time = last_time - (count - 1) * 60
    rows = []
    for index in range(count):
        center = 100.0 + index * trend + math.sin(index * math.pi / 5.0) * 0.5
        open_price = center - 0.03
        close = center + 0.03
        rows.append({
            "time": first_time + index * 60,
            "open": open_price,
            "high": center + 0.08,
            "low": center - 0.08,
            "close": close,
            "tick_volume": 100,
            "spread": 1,
            "real_volume": 0,
        })
    return rows


class FakeAdapter:
    def __init__(self, mode="DEMO", bars=None):
        self.mode = mode
        now = datetime.now(UTC)
        now_seconds = int(now.timestamp())
        self.bars = bars if bars is not None else make_bars(
            last_time=(now_seconds // 60) * 60 - 60,
        )
        self.rate_requests = []
        ema9_value = ema(
            [float(item["close"]) for item in self.bars], 9,
        )
        self.tick_snapshot = {
            "bid": ema9_value - 0.005, "ask": ema9_value + 0.005,
            "time_msc": (int(self.bars[-1]["time"]) + 61) * 1000,
            "last": ema9_value, "volume": 0.0,
        }
        self.tick_rows = []
        self.tick_history_requests = []

    def account_snapshot(self):
        return {"trade_mode": self.mode}

    def market_watch_symbols(self):
        return ["EURUSD"]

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
        step = {"M5": 300, "M15": 900}[timeframe]
        now_seconds = self.tick_snapshot["time_msc"] // 1000
        last_open = (now_seconds // step) * step - step
        return make_bars(count, step_seconds=step, last_time=last_open)


def test_scanner_accepts_version_scoped_research_journal_paths(tmp_path):
    adapter = FakeAdapter()
    version_dir = tmp_path / "M5M15_V1"
    scanner = MarketScanner(
        adapter,
        ema_journal_path=str(version_dir / "ema_interactions.jsonl"),
        scenario_journal_path=str(version_dir / "scenario_hypotheses.jsonl"),
    )

    assert scanner.ema_journal.path == version_dir / "ema_interactions.jsonl"
    assert scanner.scenario_journal.path == version_dir / "scenario_hypotheses.jsonl"
    assert not (tmp_path / "ema_interactions.jsonl").exists()


def test_scanner_includes_per_symbol_history_quality():
    report = MarketScanner(FakeAdapter()).scan()
    assert report["history_quality"]["EURUSD"]["bar_count"] == 100
    assert report["history_quality"]["EURUSD"]["gap_count"] == 0
    assert report["ranked"][0]["symbol"] == "EURUSD"
    interactions = report["ranked"][0]["ema_interactions"]
    assert [item["ema"] for item in interactions] == ["EMA9", "EMA21", "EMA50"]
    assert all(item["event"] in {
        "TOUCH", "APPROACH", "CLEAR", "CROSS_UP", "CROSS_DOWN", "EMA_LEVEL_UPDATE",
    } for item in interactions)


def test_scanner_prioritizes_forex_then_boom_crash_and_enforces_directions():
    adapter = FakeAdapter()
    symbols = [
        "Crash 500 Index", "XAUUSD", "Boom 500 Index", "EURUSD",
        "EURGBP", "Volatility 75 Index",
    ]
    metadata = {
        "Crash 500 Index": {
            "name": "Crash 500 Index",
            "path": f"Crash Boom Indices{chr(92)}Crash 500 Index",
        },
        "Boom 500 Index": {
            "name": "Boom 500 Index",
            "path": f"Crash Boom Indices{chr(92)}Boom 500 Index",
        },
        "EURUSD": {"name": "EURUSD"},
        "XAUUSD": {"name": "XAUUSD"},
        "EURGBP": {"name": "EURGBP"},
        "Volatility 75 Index": {
            "name": "Volatility 75 Index",
            "path": f"Volatility Indices{chr(92)}Volatility 75 Index",
        },
    }
    adapter.market_watch_symbols = lambda: symbols
    adapter.symbol_info = lambda symbol: {
        **metadata[symbol],
        "trade_mode": "FULL",
        "tick_size": 0.01,
        "tick_value": 1.0,
        "volume_min": 0.01,
        "volume_step": 0.01,
    }

    report = MarketScanner(adapter).scan()

    assert report["ranked"]
    assert report["asset_classes"] == {
        "XAUUSD": "GOLD",
        "EURUSD": "FOREX_MAJOR",
        "Boom 500 Index": "BOOM_INDEX",
        "Crash 500 Index": "CRASH_INDEX",
        "Volatility 75 Index": "DERIV_SYNTHETIC",
    }
    assert report["rejected_symbols"] == ["EURGBP"]
    assert [row["symbol"] for row in report["ranked"]] == [
        "XAUUSD", "EURUSD", "Boom 500 Index", "Crash 500 Index",
        "Volatility 75 Index",
    ]
    by_symbol = {row["symbol"]: row for row in report["ranked"]}
    assert by_symbol["Boom 500 Index"]["direction"] == "BUY"
    assert by_symbol["Boom 500 Index"]["reason"] != "DIRECTION_NOT_PERMITTED_FOR_ASSET"
    assert by_symbol["Crash 500 Index"]["direction"] == "BUY"
    assert by_symbol["Crash 500 Index"]["eligible"] is False
    assert by_symbol["Crash 500 Index"]["reason"] == "DIRECTION_NOT_PERMITTED_FOR_ASSET"


def test_scanner_reports_history_gaps_without_aborting_scan():
    bars = make_bars()
    bars[-1] = {**bars[-1], "time": bars[-2]["time"] + 600}
    report = MarketScanner(FakeAdapter(bars=bars)).scan()
    assert report["history_quality"]["EURUSD"]["gap_count"] == 1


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

    if missing == "info":
        # Without metadata, the strict asset whitelist must fail closed.
        assert report["assessed_count"] == 0
        assert report["rejected_symbols"] == ["EURUSD"]
        assert report["ranked"] == []
    else:
        assert report["assessed_count"] == 1
        assert report["ranked"][0]["eligible"] is False
        assert report["ranked"][0]["ema_interactions"] is None
    assert report["ema_journal_errors"] == []


def test_scanner_exposes_m15_m5_m1_context_without_changing_entry_setup():
    adapter = FakeAdapter()
    report = MarketScanner(adapter).scan()
    row = report["ranked"][0]
    assert report["entry_timeframe"] == "M1"
    assert report["higher_timeframe"] == "M5"
    context = row["multi_timeframe_context"]
    assert context["status"] == "READY"
    assert context["m15_ema_bias"] == "BULLISH"
    assert context["m1_entry_direction"] == row["direction"]
    assert context["m1_ema_bias"] == {"BUY": "BULLISH", "SELL": "BEARISH"}.get(
        row["direction"], "NEUTRAL",
    )
    assert context["m5_ema_bias"] == "BULLISH"
    assert context["alignment"] in {
        "FULLY_ALIGNED", "LOWER_TIMEFRAME_ALIGNED", "MIXED", "CONFLICTING"
    }
    assert adapter.rate_requests == [("EURUSD", "M5", 200), ("EURUSD", "M15", 200)]


def test_m15_conflict_is_observational_and_does_not_block_m1_m5_entry():
    adapter = FakeAdapter(bars=make_wavy_bars())
    def rates(symbol, timeframe, count):
        step = {"M5": 300, "M15": 900}[timeframe]
        now_seconds = adapter.tick_snapshot["time_msc"] // 1000
        last_open = (now_seconds // step) * step - step
        trend = -0.08 if timeframe == "M15" else 0.08
        return make_bars(count, step_seconds=step, last_time=last_open, trend=trend)

    adapter.rates = rates
    report = MarketScanner(adapter).scan()
    assert report["ranked"], report["errors"]
    row = report["ranked"][0]

    assert row["eligible"] is True
    assert row["setup"] is True
    assert row["reason"] == "M1_EMA_ENTRY_M5_BIAS_ALIGNED"
    assert row["stop_loss"] > 0
    assert row["take_profit"] > row["entry_price"]
    assert row["multi_timeframe_context"]["m15_ema_bias"] == "BEARISH"
    assert row["multi_timeframe_context"]["alignment"] == "CONFLICTING"
    assert report["eligible_count"] == 1
    assert report["market_structure_errors"] == []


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
    # Monotonic synthetic M1 history has no confirmed protective swing. Keep
    # scenario analysis available, but never expose an unprotected entry setup.
    assert row["setup"] is False
    assert row["reason"] == "CONFIRMED_PROTECTIVE_SWING_UNAVAILABLE"
    assert report["market_structure_errors"] == [{
        "symbol": "EURUSD", "error": "CONFIRMED_PROTECTIVE_SWING_UNAVAILABLE",
    }]


def test_scanner_persists_scenario_snapshots_only_when_context_is_ready(tmp_path):
    scanner = MarketScanner(FakeAdapter())
    from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal

    scanner.scenario_journal = ScenarioHypothesisJournal(
        tmp_path / "scenario_hypotheses.jsonl"
    )
    report = scanner.scan()

    assert report["scenario_journal_errors"] == []
    assert report["market_structure_errors"] == [{
        "symbol": "EURUSD", "error": "CONFIRMED_PROTECTIVE_SWING_UNAVAILABLE",
    }]
    records = scanner.scenario_journal.read_records()
    assert len(records) == 1
    assert records[0]["scenario_analysis"]["status"] == "OBSERVATION_ONLY"
    assert records[0]["m1_bar_time"] > 0
    assert records[0]["observed_at"] == datetime.fromtimestamp(
        scanner.adapter.tick_snapshot["time_msc"] / 1000.0, tz=UTC,
    ).isoformat()
    assert records[0]["quote_mid"] == pytest.approx(
        ema([float(item["close"]) for item in scanner.adapter.bars], 9),
    )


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
        "symbol": "EURUSD",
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
    assert adapter.tick_history_requests[-1] == ("EURUSD", base_time, 5000)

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
    assert report["ema_tick_history_errors"][0]["symbol"] == "EURUSD"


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
    # Tick dynamics remain telemetry only. The monotonic M1 fixture has no
    # confirmed protective swing, so the scanner must keep entries blocked.
    assert report["ranked"][0]["setup"] is False
    assert report["ranked"][0]["reason"] == "CONFIRMED_PROTECTIVE_SWING_UNAVAILABLE"


def test_m1_indicator_contexts_use_only_closed_candles_at_tick_time():
    history = make_bars(
        count=100,
        last_time=1_800_000_000,
    )
    close_times, contexts = MarketScanner._build_m1_indicator_contexts(history)

    before_latest_close = MarketScanner._m1_context_for_tick(
        {"time_msc": (history[-1]["time"] + 59) * 1000 + 999},
        close_times,
        contexts,
    )
    at_latest_close = MarketScanner._m1_context_for_tick(
        {"time_msc": (history[-1]["time"] + 60) * 1000},
        close_times,
        contexts,
    )

    assert before_latest_close is not None
    assert before_latest_close["m1_bar_time"] == history[-2]["time"]
    assert at_latest_close is not None
    assert at_latest_close["m1_bar_time"] == history[-1]["time"]
    assert at_latest_close["ema_values"]["ema9"] == pytest.approx(
        ema([float(row["close"]) for row in history], 9)
    )
    assert at_latest_close["ema_values"]["ema21"] == pytest.approx(
        ema([float(row["close"]) for row in history], 21)
    )
    assert at_latest_close["ema_values"]["ema50"] == pytest.approx(
        ema([float(row["close"]) for row in history], 50)
    )
    assert at_latest_close["atr"] == pytest.approx(atr(history))


def test_m1_indicator_context_rejects_ticks_before_history_or_after_a_gap():
    history = make_bars(count=100, last_time=1_800_000_000)
    close_times, contexts = MarketScanner._build_m1_indicator_contexts(history)

    before_history = MarketScanner._m1_context_for_tick(
        {"time_msc": (history[0]["time"] + 30) * 1000},
        close_times,
        contexts,
    )
    after_gap = MarketScanner._m1_context_for_tick(
        {"time_msc": (history[-1]["time"] + 120) * 1000},
        close_times,
        contexts,
    )

    assert before_history is None
    assert after_gap is None


def test_scanner_tick_history_uses_m1_context_closed_at_each_tick_time(tmp_path):
    adapter = FakeAdapter()
    last_open = adapter.bars[-1]["time"]
    tick_before_close = (last_open + 59) * 1000 + 900
    tick_after_close = (last_open + 60) * 1000 + 100
    before_close_ema9 = ema(
        [float(item["close"]) for item in adapter.bars[:-1]], 9,
    )
    adapter.tick_snapshot = _tick_row(
        tick_before_close, before_close_ema9 - 0.005, before_close_ema9 + 0.005,
    )
    scanner = MarketScanner(adapter)
    scanner.ema_journal = EMAInteractionJournal(
        tmp_path / "tick-boundary-ema.jsonl"
    )

    baseline = scanner.scan()
    baseline_context = MarketScanner._m1_context_for_tick(
        adapter.tick_snapshot,
        *MarketScanner._build_m1_indicator_contexts(adapter.bars),
    )
    assert baseline_context is not None
    assert baseline_context["m1_bar_time"] == adapter.bars[-2]["time"]
    assert baseline["ranked"][0]["ema_tick_feed"]["ticks_skipped_no_m1_context"] == 0

    # The second batch crosses the M1 close boundary. The first tick uses the
    # preceding closed bar; the second uses the newly completed final bar.
    after_close_ema9 = ema(
        [float(item["close"]) for item in adapter.bars], 9,
    )
    adapter.tick_rows = [
        dict(adapter.tick_snapshot),
        _tick_row(
            tick_after_close, after_close_ema9 - 0.005, after_close_ema9 + 0.005,
        ),
    ]
    adapter.tick_snapshot = _tick_row(
        tick_after_close, after_close_ema9 - 0.005, after_close_ema9 + 0.005,
    )

    report = scanner.scan()
    records = scanner.ema_journal.read_records()
    assert report["ranked"][0]["ema_tick_feed"]["ticks_skipped_no_m1_context"] == 0
    before_record = next(
        record for record in records
        if record["tick_time_msc"] == tick_before_close
    )
    after_record = next(
        record for record in records
        if record["tick_time_msc"] == tick_after_close
    )
    assert before_record["m1_bar_time"] == adapter.bars[-2]["time"]
    assert after_record["m1_bar_time"] == adapter.bars[-1]["time"]
    assert before_record["atr"] == pytest.approx(atr(adapter.bars[:-1]))
    assert after_record["atr"] == pytest.approx(atr(adapter.bars))


def test_scenario_snapshot_requires_m1_m5_and_m15_sources_closed_at_quote():
    quote_time = "2026-12-04T12:15:01+00:00"
    quote = (quote_time, 100.0)
    m1 = [{"time": int(datetime.fromisoformat(quote_time).timestamp()) - 61}]
    m5 = [{"time": int(datetime.fromisoformat(quote_time).timestamp()) - 301}]
    m15 = [{"time": int(datetime.fromisoformat(quote_time).timestamp()) - 901}]

    assert MarketScanner._scenario_context_closed_at_quote(quote, m1, m5, m15)
    assert not MarketScanner._scenario_context_closed_at_quote(
        quote, [{**m1[0], "time": m1[0]["time"] + 31}], m5, m15,
    )
    assert not MarketScanner._scenario_context_closed_at_quote(
        quote, m1, [{**m5[0], "time": m5[0]["time"] + 2}], m15,
    )
    assert not MarketScanner._scenario_context_closed_at_quote(
        quote, m1, m5, [{**m15[0], "time": m15[0]["time"] + 2}],
    )


def test_scanner_skips_scenario_journal_when_source_m1_bar_has_not_closed(tmp_path):
    adapter = FakeAdapter()
    adapter.tick_snapshot["time_msc"] = (
        int(adapter.bars[-1]["time"]) + 30
    ) * 1000
    scanner = MarketScanner(adapter)
    from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal

    scanner.scenario_journal = ScenarioHypothesisJournal(
        tmp_path / "scenario_hypotheses.jsonl"
    )
    report = scanner.scan()

    assert report["scenario_journal_errors"] == []
    assert scanner.scenario_journal.read_records() == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda bars: bars[-1].update({"high": bars[-1]["low"] - 1.0}),
        lambda bars: bars.__setitem__(-1, {**bars[-1], "time": bars[-2]["time"]}),
        lambda bars: bars[-1].pop("close"),
    ],
)
def test_m1_indicator_context_rejects_invalid_ohlc_history(mutate):
    history = make_bars(count=100, last_time=1_800_000_000)
    mutate(history)
    close_times, contexts = MarketScanner._build_m1_indicator_contexts(history)
    assert close_times == []
    assert contexts == []
