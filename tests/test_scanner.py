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

    def account_snapshot(self):
        return {"trade_mode": self.mode}

    def market_watch_symbols(self):
        return [
            "XAUUSD", "EURUSD", "GBPUSD", "USDJPY",
            "AAPL.OQ", "Germany 40", "Boom 1000 Index",
        ]

    def symbol_info(self, symbol):
        return {
            "name": symbol,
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


def test_scanner_includes_only_the_three_approved_assets():
    report = MarketScanner(FakeAdapter()).scan()
    assert set(report["approved_symbols"]) == {"XAUUSD", "EURUSD", "GBPUSD"}
    assert report["history_quality"]["EURUSD"]["bar_count"] == 100
    assert report["history_quality"]["EURUSD"]["gap_count"] == 0\n    row = next(item for item in report["ranked"] if item["symbol"] == "EURUSD")\n    assert [item["engine"] for item in row["entry_engines"]] == ["A", "B", "C"]\n    assert row["setup"] is False
    assert report["universe_count"] == 3
    assert report["market_watch_count"] == 7
    assert {
        row["symbol"] for row in report["excluded_symbols"]
    } == {"USDJPY", "AAPL.OQ", "Germany 40", "Boom 1000 Index"}


def test_scanner_reports_history_gaps_without_aborting_scan():
    bars = make_bars()
    bars[-1] = {**bars[-1], "time": bars[-2]["time"] + 600}
    report = MarketScanner(FakeAdapter(bars=bars)).scan()
    assert report["history_quality"]["EURUSD"]["gap_count"] == 1


def test_scanner_refuses_non_demo_account():
    with pytest.raises(RuntimeError, match="not DEMO"):
        MarketScanner(FakeAdapter(mode="REAL")).scan()
