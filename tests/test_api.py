import math

from fastapi.testclient import TestClient

import kvr_rapid_fire.api as api
from kvr_rapid_fire.api import app


def test_health_contract() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {
            "ok": True,
            "service": "KVR RAPID FIRE M2",
            "execution_mode": "READ_ONLY",
            "trading_enabled": False,
        }


def test_safety_contract_has_no_execution() -> None:
    with TestClient(app) as client:
        response = client.get("/api/safety")
        assert response.status_code == 200
        body = response.json()
        assert body["account_mode_required"] == "DEMO"
        assert body["entry_timeframe"] == "M1"
        assert body["trading_enabled"] is False
        assert body["order_submission_available"] is False
        assert body["order_modification_available"] is False
        assert body["position_closing_available"] is False


def test_scan_is_blocked_without_demo_connection(monkeypatch) -> None:
    def fail_connection(self) -> None:
        raise RuntimeError("Simulated MT5 connection failure.")

    monkeypatch.setattr(
        "kvr_rapid_fire.api.MT5Adapter.connect",
        fail_connection,
    )

    with TestClient(app) as client:
        response = client.post("/api/scan")
        assert response.status_code == 503



class FakeResearchAdapter:
    def __init__(self, trade_mode="DEMO"):
        self.trade_mode = trade_mode
        self.bars = []
        for index in range(300):
            close = 100 + 0.025 * index + 1.8 * math.sin(index / 7)
            open_price = close - 0.15 * math.cos(index / 4)
            self.bars.append({
                "time": (index + 1) * 60,
                "open": open_price,
                "high": max(open_price, close) + 0.25,
                "low": min(open_price, close) - 0.25,
                "close": close,
            })

    def account_snapshot(self):
        return {"trade_mode": self.trade_mode}

    def market_watch_symbols(self):
        return ["XAUUSD", "EURUSD"]

    def m1_rates(self, symbol, count=300):
        return self.bars[-count:]

    def shutdown(self):
        pass


def test_research_backtest_endpoint_returns_read_only_demo_report(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/backtest/XAUUSD",
            params={
                "spread_bps_round_trip": 2,
                "commission_bps_round_trip": 1,
                "slippage_bps_per_side": 0.5,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["symbol"] == "XAUUSD"
        assert body["account_mode"] == "DEMO"
        assert body["execution_mode"] == "READ_ONLY"
        assert body["method"] == (
            "NEXT_BAR_OPEN_FIXED_HORIZON_NON_OVERLAPPING_EMA_BACKTEST"
        )
        assert body["cost_assumptions_bps"]["spread_bps_round_trip"] == 2


def test_research_backtest_endpoint_rejects_non_demo_and_unknown_symbols(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        params = {
            "spread_bps_round_trip": 1,
            "commission_bps_round_trip": 0,
            "slippage_bps_per_side": 0,
        }
        blocked = client.post("/api/research/backtest/XAUUSD", params=params)
        assert blocked.status_code == 403

        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        unknown = client.post("/api/research/backtest/UNKNOWN", params=params)
        assert unknown.status_code == 404
