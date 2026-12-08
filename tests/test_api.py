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
                "tick_volume": index + 1,
                "spread": 12,
                "real_volume": 0,
            })

    def account_snapshot(self):
        return {
            "trade_mode": self.trade_mode,
            "server": "Deriv-Demo",
            "company": "Deriv.com Limited",
            "currency": "USD",
        }

    def symbol_info(self, symbol):
        return {
            "digits": 2, "point": 0.01, "tick_size": 0.01, "tick_value": 1.0,
            "volume_min": 0.01, "volume_step": 0.01, "contract_size": 100.0,
            "currency_base": "XAU", "currency_profit": "USD", "currency_margin": "USD",
        }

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



def test_multi_asset_backtest_uses_symbol_specific_costs_and_isolates_failures(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()

    def rates(symbol, count=300):
        if symbol == "EURUSD":
            raise RuntimeError("History unavailable for EURUSD")
        return fake.bars[-count:]

    fake.m1_rates = rates
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/backtest-all",
            json={
                "XAUUSD": {
                    "spread_bps_round_trip": 2,
                    "commission_bps_round_trip": 0.5,
                    "slippage_bps_per_side": 1,
                },
                "EURUSD": {
                    "spread_bps_round_trip": 0.8,
                    "commission_bps_round_trip": 0,
                    "slippage_bps_per_side": 0.4,
                },
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["execution_mode"] == "READ_ONLY"
    assert body["universe_count"] == 2
    assert body["completed_count"] == 1
    assert body["failed_count"] == 1
    by_symbol = {item["symbol"]: item for item in body["results"]}
    assert by_symbol["XAUUSD"]["status"] == "COMPLETED"
    assert by_symbol["XAUUSD"]["cost_assumptions_bps"]["spread_bps_round_trip"] == 2
    assert by_symbol["XAUUSD"]["cost_assumptions_bps"]["commission_bps_round_trip"] == 0.5
    assert by_symbol["EURUSD"]["status"] == "FAILED"
    assert "History unavailable" in by_symbol["EURUSD"]["error"]


def test_multi_asset_backtest_skips_symbols_without_cost_assumptions(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/backtest-all",
            json={
                "XAUUSD": {
                    "spread_bps_round_trip": 2,
                    "commission_bps_round_trip": 0,
                    "slippage_bps_per_side": 1,
                }
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["completed_count"] == 1
    assert body["skipped_count"] == 1
    by_symbol = {item["symbol"]: item for item in body["results"]}
    assert by_symbol["EURUSD"]["status"] == "SKIPPED"
    assert "instrument-specific" in by_symbol["EURUSD"]["error"]


def test_multi_asset_backtest_rejects_real_account(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/backtest-all",
            json={},
        )
    assert response.status_code == 403



def test_empirical_validation_suite_reports_audit_direction_and_stability(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/validate-all",
            params={"bars_count": 500, "holding_bars": 5},
            json={
                "XAUUSD": {
                    "spread_bps_round_trip": 2,
                    "commission_bps_round_trip": 0.5,
                    "slippage_bps_per_side": 1,
                }
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["execution_mode"] == "READ_ONLY"
    assert body["universe_count"] == 2
    assert body["completed_count"] == 1
    assert body["skipped_count"] == 1
    by_symbol = {item["symbol"]: item for item in body["results"]}
    result = by_symbol["XAUUSD"]
    assert result["status"] == "COMPLETED"
    assert result["history_quality"]["bar_count"] == 300
    assert result["history_window"]["requested_bars"] == 500
    assert result["history_window"]["received_bars"] == 300
    assert result["history_window"]["request_fulfilled"] is False
    assert any("fewer M1 bars" in warning for warning in result["validation"]["warnings"])
    assert set(result["baseline"]["directional_metrics"]) == {"BUY", "SELL"}
    assert result["validation"]["parameter_stability"]["configuration_count"] == 5
    assert by_symbol["EURUSD"]["status"] == "SKIPPED"


def test_empirical_validation_suite_rejects_real_account(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        response = client.post("/api/research/validate-all", json={})
    assert response.status_code == 403


def test_empirical_validation_suite_isolates_symbol_history_failure(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()

    def rates(symbol, count=300):
        if symbol == "EURUSD":
            raise RuntimeError("History unavailable for EURUSD")
        return fake.bars[-count:]

    fake.m1_rates = rates
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/validate-all",
            params={"bars_count": 500, "holding_bars": 5},
            json={
                "XAUUSD": {
                    "spread_bps_round_trip": 2,
                    "commission_bps_round_trip": 0,
                    "slippage_bps_per_side": 1,
                },
                "EURUSD": {
                    "spread_bps_round_trip": 1,
                    "commission_bps_round_trip": 0,
                    "slippage_bps_per_side": 1,
                },
            },
        )
    assert response.status_code == 200
    body = response.json()
    by_symbol = {item["symbol"]: item for item in body["results"]}
    assert by_symbol["XAUUSD"]["status"] == "COMPLETED"
    assert by_symbol["EURUSD"]["status"] == "FAILED"
    assert "History unavailable" in by_symbol["EURUSD"]["error"]



def test_feature_dataset_endpoint_returns_causal_read_only_demo_rows(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/features/XAUUSD",
            params={"bars_count": 300, "horizon_bars": 5, "min_history_bars": 50},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD"
    assert body["account_mode"] == "DEMO"
    assert body["execution_mode"] == "READ_ONLY"
    assert body["received_bars"] == 300
    assert body["dataset_count"] == len(body["rows"]) == 246
    first = body["rows"][0]
    assert first["time"] == fake.bars[49]["time"]
    assert first["label_end_time"] == fake.bars[54]["time"]
    assert first["horizon_bars"] == 5
    assert "ema9_21_spread" in first["features"]
    assert "forward_return" not in first["features"]
    assert "future close" in body["interpretation"]


def test_market_data_export_endpoint_returns_closed_demo_bars_and_audit(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/market-data/XAUUSD",
            params={"bars_count": 250},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD"
    assert body["timeframe"] == "M1"
    assert body["account_mode"] == "DEMO"
    assert body["execution_mode"] == "READ_ONLY"
    assert body["server"] == "Deriv-Demo"
    assert body["currency"] == "USD"
    assert body["requested_bars"] == 250
    assert body["received_bars"] == len(body["bars"]) == 250
    assert body["history_quality"]["bar_count"] == 250
    assert body["history_quality"]["invalid_ohlc_count"] == 0
    assert body["symbol_contract"]["volume_min"] == 0.01
    assert body["cost_capture"]["commission_bps_round_trip"] is None
    assert body["cost_capture"]["slippage_bps_per_side"] is None
    assert body["bars"][0]["spread"] == 12


def test_market_data_export_endpoint_rejects_real_accounts_and_unknown_symbols(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        blocked = client.post("/api/research/market-data/XAUUSD")
        assert blocked.status_code == 403

        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        unknown = client.post("/api/research/market-data/UNKNOWN")
        assert unknown.status_code == 404


def test_feature_dataset_endpoint_rejects_real_accounts_and_unknown_symbols(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        blocked = client.post("/api/research/features/XAUUSD")
        assert blocked.status_code == 403

        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        unknown = client.post("/api/research/features/UNKNOWN")
        assert unknown.status_code == 404


def test_feature_dataset_endpoint_reports_insufficient_history(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    fake.bars = fake.bars[:52]
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/features/XAUUSD",
            params={"horizon_bars": 5, "min_history_bars": 50},
        )
    assert response.status_code == 422
    assert "not enough bars" in response.json()["detail"]



def test_predictive_model_endpoint_returns_demo_read_only_report(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/model/XAUUSD",
            params={
                "bars_count": 500,
                "horizon_bars": 5,
                "embargo_bars": 5,
                "min_validation_trades": 1,
                "min_test_trades": 1,
            },
            json={
                "spread_bps_round_trip": 2,
                "commission_bps_round_trip": 0.5,
                "slippage_bps_per_side": 1,
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD"
    assert body["account_mode"] == "DEMO"
    assert body["execution_mode"] == "READ_ONLY"
    assert body["report"]["model"] == "STANDARDIZED_LOGISTIC_REGRESSION"
    assert body["report"]["promotion_gate"]["execution_authorized"] is False
    assert body["history"]["feature_rows"] > 0


def test_predictive_model_endpoint_rejects_real_accounts_unknown_symbols_and_bad_embargo(
    monkeypatch,
):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    costs = {
        "spread_bps_round_trip": 2,
        "commission_bps_round_trip": 0,
        "slippage_bps_per_side": 1,
    }
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        blocked = client.post("/api/research/model/XAUUSD", json=costs)
        assert blocked.status_code == 403

        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        unknown = client.post("/api/research/model/UNKNOWN", json=costs)
        assert unknown.status_code == 404

        overlap = client.post(
            "/api/research/model/XAUUSD",
            params={"horizon_bars": 10, "embargo_bars": 5},
            json=costs,
        )
        assert overlap.status_code == 422


def test_predictive_model_all_runs_each_configured_symbol_and_skips_missing_costs(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/model-all",
            params={
                "bars_count": 500,
                "horizon_bars": 5,
                "embargo_bars": 5,
                "min_validation_trades": 1,
                "min_test_trades": 1,
            },
            json={
                "XAUUSD": {
                    "spread_bps_round_trip": 2,
                    "commission_bps_round_trip": 0.5,
                    "slippage_bps_per_side": 1,
                }
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["account_mode"] == "DEMO"
    assert body["execution_mode"] == "READ_ONLY"
    assert body["universe_count"] == 2
    assert body["completed_count"] == 1
    assert body["skipped_count"] == 1
    portfolio = body["cross_asset_intelligence"]["portfolio_test"]
    assert portfolio["universe_count"] == 2
    assert portfolio["status"] in {"COMPLETED", "NO_TEST_TRADES"}
    assert portfolio["initial_virtual_capital"] == 100.0
    assert body["cross_asset_intelligence"]["portfolio_status"] == (
        "RESEARCH_ONLY_NOT_EXECUTION_AUTHORIZED"
    )
    by_symbol = {item["symbol"]: item for item in body["results"]}
    assert by_symbol["XAUUSD"]["status"] == "COMPLETED"
    assert by_symbol["XAUUSD"]["report"]["model"] == "STANDARDIZED_LOGISTIC_REGRESSION"
    assert by_symbol["EURUSD"]["status"] == "SKIPPED"
    assert "instrument-specific" in by_symbol["EURUSD"]["error"]
    assert all(
        item.get("report", {}).get("promotion_gate", {}).get("execution_authorized") is False
        for item in body["results"]
        if item["status"] == "COMPLETED"
    )


def test_predictive_model_all_isolates_symbol_history_failures(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    original_rates = fake.m1_rates

    def rates(symbol, count=300):
        if symbol == "EURUSD":
            raise RuntimeError("EURUSD history unavailable")
        return original_rates(symbol, count)

    fake.m1_rates = rates
    costs = {
        symbol: {
            "spread_bps_round_trip": 2,
            "commission_bps_round_trip": 0,
            "slippage_bps_per_side": 1,
        }
        for symbol in ("XAUUSD", "EURUSD")
    }
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/model-all",
            params={
                "bars_count": 500,
                "horizon_bars": 5,
                "embargo_bars": 5,
                "min_validation_trades": 1,
                "min_test_trades": 1,
            },
            json=costs,
        )
    assert response.status_code == 200
    by_symbol = {item["symbol"]: item for item in response.json()["results"]}
    assert by_symbol["XAUUSD"]["status"] == "COMPLETED"
    assert by_symbol["EURUSD"]["status"] == "FAILED"
    assert "history unavailable" in by_symbol["EURUSD"]["error"]


def test_predictive_model_all_rejects_real_accounts_and_short_embargo(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        blocked = client.post("/api/research/model-all", json={})
        assert blocked.status_code == 403

        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        overlap = client.post(
            "/api/research/model-all",
            params={"horizon_bars": 10, "embargo_bars": 5},
            json={},
        )
        assert overlap.status_code == 422


def test_predictive_walk_forward_all_runs_visible_demo_universe(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/model-walk-forward-all",
            params={
                "bars_count": 500,
                "horizon_bars": 5,
                "embargo_bars": 5,
                "min_validation_trades": 1,
                "min_test_trades": 1,
                "model_epochs": 10,
            },
            json={
                "XAUUSD": {
                    "spread_bps_round_trip": 2,
                    "commission_bps_round_trip": 0.5,
                    "slippage_bps_per_side": 1,
                }
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["account_mode"] == "DEMO"
    assert body["execution_mode"] == "READ_ONLY"
    assert body["universe_count"] == 2
    assert body["completed_count"] == 1
    assert body["skipped_count"] == 1
    robustness = body["cross_asset_robustness"]
    assert robustness["method"] == "CROSS_ASSET_WALK_FORWARD_CONSISTENCY_AND_COST_RESILIENCE"
    assert robustness["instrument_count"] == 1
    assert robustness["skipped_count"] == 1
    assert robustness["ranking"][0]["symbol"] == "XAUUSD"
    portfolio = body["walk_forward_portfolio"]
    assert portfolio["universe_count"] == 2
    assert portfolio["completed_symbol_count"] == 1
    assert portfolio["cash_reserved_for_excluded_symbols"] == 50.0
    assert portfolio["status"] in {"COMPLETED", "NO_TEST_TRADES"}
    by_symbol = {item["symbol"]: item for item in body["results"]}
    assert by_symbol["XAUUSD"]["status"] == "COMPLETED"
    walk_forward = by_symbol["XAUUSD"]["report"]
    assert walk_forward["method"] == (
        "EXPANDING_TRAIN_VALIDATION_TEST_PREDICTIVE_WALK_FORWARD"
    )
    assert walk_forward["fold_count"] >= 1
    assert walk_forward["test_folds_non_overlapping"] is True
    assert by_symbol["EURUSD"]["status"] == "SKIPPED"


def test_predictive_walk_forward_all_rejects_real_accounts_and_short_embargo(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        blocked = client.post("/api/research/model-walk-forward-all", json={})
        assert blocked.status_code == 403

        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        overlap = client.post(
            "/api/research/model-walk-forward-all",
            params={"horizon_bars": 10, "embargo_bars": 5},
            json={},
        )
        assert overlap.status_code == 422



def test_reconciled_journal_endpoint_exports_kvr_positions_only(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    fake.deal_history = lambda days: [
        {
            "ticket": 1, "position_id": 7001, "entry_name": "IN",
            "type_name": "BUY", "magic": 26112901, "symbol": "XAUUSD",
            "volume": 0.1, "price": 2000.0, "time": 100, "time_msc": 100000,
            "profit": 0.0, "commission": -0.2, "swap": 0.0, "fee": 0.0,
        },
        {
            "ticket": 2, "position_id": 7001, "entry_name": "OUT",
            "type_name": "SELL", "magic": 26112901, "symbol": "XAUUSD",
            "volume": 0.1, "price": 2001.0, "time": 110, "time_msc": 110000,
            "profit": 10.0, "commission": -0.2, "swap": 0.0, "fee": 0.0,
        },
        {
            "ticket": 3, "position_id": 8001, "entry_name": "IN",
            "type_name": "BUY", "magic": 999, "symbol": "XAUUSD",
            "volume": 0.1, "price": 2000.0, "time": 100, "time_msc": 100000,
            "profit": 0.0, "commission": 0.0, "swap": 0.0, "fee": 0.0,
        },
    ]
    engine = type("FakeEngine", (), {"magic": 26112901})()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "execution_engine", engine)
        api.update_state(connection="CONNECTED")
        response = client.get("/api/journal/reconciled.csv", params={"days": 30})

    assert response.status_code == 200
    assert "position_id,symbol,direction,status" in response.text
    assert "7001,XAUUSD,BUY,CLOSED" in response.text
    assert "8001" not in response.text
    assert "9.6" in response.text


def test_reconciled_journal_endpoint_rejects_non_demo_account(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter("REAL")
    engine = type("FakeEngine", (), {"magic": 26112901})()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "execution_engine", engine)
        api.update_state(connection="CONNECTED")
        response = client.get("/api/journal/reconciled.csv")

    assert response.status_code == 403


def test_execution_journal_csv_exports_campaign_and_signal_fields(monkeypatch, tmp_path):
    import json

    journal = tmp_path / "execution_journal.jsonl"
    event = {
        "timestamp": "2026-12-04T10:00:00+00:00",
        "event": "ORDER_SUBMITTED",
        "symbol": "XAUUSD",
        "direction": "BUY",
        "volume": 0.01,
        "ticket": 1234,
        "campaign_id": "KVR-XAUUSD-BUY-1796378400",
        "signal_bar_time": 1796378400,
        "requested_volume": 0.01,
        "signal_reference_price": 2650.0,
        "fill_price": 2650.2,
        "signal_stop_loss": 2648.0,
        "signal_take_profit": 2654.2,
    }
    journal.write_text(json.dumps(event) + "\n", encoding="utf-8")
    engine = type("FakeEngine", (), {"magic": 26112901, "journal_path": journal})()

    with TestClient(app) as client:
        monkeypatch.setattr(api, "execution_engine", engine)
        monkeypatch.setattr(api, "adapter", None)
        response = client.get("/api/journal.csv")

    assert response.status_code == 200
    assert "campaign_id" in response.text
    assert "signal_bar_time" in response.text
    assert "signal_reference_price" in response.text
    assert "KVR-XAUUSD-BUY-1796378400" in response.text
    assert "2650.2" in response.text



def test_execution_journal_csv_keeps_broker_deal_columns_aligned(monkeypatch, tmp_path):
    import csv
    import io

    class FakeDealAdapter(FakeResearchAdapter):
        def deal_history(self, days):
            return [{
                "ticket": 501,
                "position_id": 7001,
                "time": 1796378400,
                "magic": 26112901,
                "symbol": "XAUUSD",
                "volume": 0.01,
                "type": 0,
                "entry": 0,
                "profit": 0.0,
                "commission": -0.1,
                "swap": 0.0,
                "fee": 0.0,
            }]

    journal = tmp_path / "empty_execution_journal.jsonl"
    engine = type("FakeEngine", (), {"magic": 26112901, "journal_path": journal})()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "execution_engine", engine)
        monkeypatch.setattr(api, "adapter", FakeDealAdapter())
        api.update_state(connection="CONNECTED")
        response = client.get("/api/journal.csv")

    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert len(rows) == 1
    assert rows[0]["deal_type"] == "0"
    assert rows[0]["deal_entry"] == "0"
    assert rows[0]["profit"] == "0.0"
    assert rows[0]["commission"] == "-0.1"
    assert rows[0]["position_id"] == "7001"



def test_broker_journal_progress_counts_only_broker_confirmed_closed_positions(
    tmp_path, monkeypatch
):
    from kvr_rapid_fire.broker_archive import BrokerDealArchive

    archive = BrokerDealArchive(tmp_path / "broker_deals.jsonl", magic=26112901)
    archive.append([
        {
            "ticket": 1, "order": 101, "position_id": 7001, "time": 100,
            "time_msc": 100000, "type_name": "BUY", "entry_name": "IN",
            "magic": 26112901, "symbol": "XAUUSD", "volume": 0.1,
            "price": 2000.0, "profit": 0.0, "commission": -0.1,
            "swap": 0.0, "fee": 0.0,
        },
        {
            "ticket": 2, "order": 102, "position_id": 7001, "time": 110,
            "time_msc": 110000, "type_name": "SELL", "entry_name": "OUT",
            "magic": 26112901, "symbol": "XAUUSD", "volume": 0.1,
            "price": 2001.0, "profit": 10.0, "commission": -0.1,
            "swap": 0.0, "fee": 0.0,
        },
        {
            "ticket": 3, "order": 103, "position_id": 7002, "time": 120,
            "time_msc": 120000, "type_name": "BUY", "entry_name": "IN",
            "magic": 26112901, "symbol": "XAUUSD", "volume": 0.1,
            "price": 2002.0, "profit": 0.0, "commission": -0.1,
            "swap": 0.0, "fee": 0.0,
        },
    ])
    import json
    from types import SimpleNamespace

    execution_journal = tmp_path / "execution_journal.jsonl"
    execution_journal.write_text(
        "\n".join([
            json.dumps({
                "event": "ORDER_SUBMITTED", "ticket": 101,
                "campaign_id": "KVR-XAUUSD-BUY-100", "signal_bar_time": 100,
                "requested_volume": 0.1, "signal_reference_price": 2000.0,
                "signal_stop_loss": 1990.0, "signal_take_profit": 2020.0,
                "signal_trigger_price": 2001.0, "signal_atr": 5.0,
                "signal_score": 0.8, "signal_regime": "TREND",
                "signal_spread": 0.2, "signal_spread_atr_fraction": 0.04,
            }),
            json.dumps({
                "event": "ORDER_SUBMITTED", "ticket": 102,
                "campaign_id": "KVR-XAUUSD-BUY-100", "signal_bar_time": 100,
                "requested_volume": 0.1, "signal_reference_price": 2000.0,
                "signal_stop_loss": 1990.0, "signal_take_profit": 2020.0,
                "signal_trigger_price": 2001.0, "signal_atr": 5.0,
                "signal_score": 0.8, "signal_regime": "TREND",
                "signal_spread": 0.2, "signal_spread_atr_fraction": 0.04,
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(api, "broker_archive", archive)
    monkeypatch.setattr(
        api, "execution_engine", SimpleNamespace(journal_path=execution_journal)
    )

    report = api.broker_journal_progress()

    assert report["source"] == "DURABLE_MT5_BROKER_DEAL_ARCHIVE"
    assert report["archived_deal_count"] == 3
    assert report["position_count"] == 2
    assert report["completed_position_count"] == 1
    assert report["remaining_to_target"] == 499
    assert report["open_position_count"] == 1
    assert report["campaign_linked_position_count"] == 1
    assert report["completed_campaign_linked_count"] == 1
    assert report["signal_context_complete_count"] == 1
    assert report["realized_net_pnl"] == 9.8
    assert report["realized_verified_net_pnl"] == 9.8
    assert report["realized_closed_net_pnl"] == 9.8
    # Includes the booked entry commission on the still-open second position.
    assert report["realized_total_net_pnl"] == 9.7
    assert report["descriptive_performance"]["position_count"] == 1
    assert report["descriptive_performance"]["win_rate"] == 1.0
    assert report["descriptive_performance"]["average_net_pnl"] == 9.8
    assert report["descriptive_performance"]["by_signal_regime"][0]["key"] == "TREND"

    import asyncio

    async def collect(response):
        chunks = [
            chunk.encode("utf-8") if isinstance(chunk, str) else chunk
            async for chunk in response.body_iterator
        ]
        return b"".join(chunks).decode("utf-8")

    raw_csv = asyncio.run(collect(api.download_archived_broker_journal()))
    campaign_csv = asyncio.run(collect(api.download_campaign_reconciliation()))
    assert "position_id" in raw_csv
    assert "campaign_link_status" in campaign_csv
    assert "signal_context_status" in campaign_csv
    assert "signal_reference_price" in campaign_csv
    assert "KVR-XAUUSD-BUY-100" in campaign_csv
    assert "2000.0" in campaign_csv


def test_account_identity_mismatch_latches_execution_and_management_off(monkeypatch):
    updates = {}
    monkeypatch.setattr(api, "update_state", lambda **values: updates.update(values))

    api._latch_account_identity_mismatch(
        RuntimeError("MT5 DEMO account identity changed after startup")
    )

    assert updates["connection"] == "ERROR"
    assert updates["execution_active"] is False
    assert updates["execution_mode"] == "READ_ONLY"
    assert updates["basket_management"] is None
    assert "account identity changed" in updates["last_error"]
    assert "account identity changed" in updates["basket_monitor_error"]
    assert "account identity changed" in updates["broker_archive_last_error"]


def test_unrelated_errors_do_not_latch_account_identity_state(monkeypatch):
    updates = {}
    monkeypatch.setattr(api, "update_state", lambda **values: updates.update(values))

    api._latch_account_identity_mismatch(RuntimeError("temporary tick timeout"))

    assert updates == {}


def _scenario_test_journal(tmp_path):
    from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal

    journal = ScenarioHypothesisJournal(tmp_path / "scenario_hypotheses.jsonl")
    from datetime import UTC, datetime

    observed_at = "2026-12-04T12:00:30+00:00"
    observed_epoch = int(datetime.fromisoformat(observed_at).astimezone(UTC).timestamp())
    journal.append_snapshot(
        symbol="XAUUSD",
        observed_at=observed_at,
        m1_bar_time=observed_epoch - 60,
        m5_bar_time=observed_epoch - 300,
        m15_bar_time=observed_epoch - 900,
        m1_close=100.0,
        quote_mid=100.0,
        multi_timeframe_context={
            "status": "READY", "alignment": "FULLY_ALIGNED",
            "directional_bias": "BULLISH", "m15_ema_bias": "BULLISH",
            "m5_structure_bias": "BULLISH", "m1_ema_bias": "BULLISH",
            "m5_structure_event": "BOS_BULLISH", "m5_liquidity_sweep": "NONE",
        },
        scenario_analysis={
            "status": "OBSERVATION_ONLY",
            "favored_scenario": "BULLISH_CONTINUATION",
            "scenarios": [{
                "scenario": "BULLISH_CONTINUATION",
                "direction": "BULLISH", "status": "CANDIDATE",
                "support_points": 8, "opposition_points": 1,
                "net_evidence_points": 7,
            }],
        },
    )
    return journal


def _scenario_test_bars():
    from datetime import UTC, datetime

    start = int(datetime.fromisoformat(
        "2026-12-04T12:00:00+00:00"
    ).astimezone(UTC).timestamp())
    closes = [
        100.0, 100.0, 101.0, 102.0, 103.0, 104.0,
        105.0, 106.0, 107.0, 108.0, 109.0, 110.0,
    ]
    rows = []
    for index, close in enumerate(closes):
        previous = closes[index - 1] if index else close
        rows.append({
            "time": start + index * 60,
            "open": previous,
            "high": max(previous, close) + 0.1,
            "low": min(previous, close) - 0.1,
            "close": close,
        })
    return rows


def test_scenario_outcome_replay_endpoint_is_demo_only_and_uses_future_closed_bars(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    fake.m1_rates = lambda symbol, count=300: _scenario_test_bars()[-count:]
    journal = _scenario_test_journal(tmp_path)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "scanner", SimpleNamespace(scenario_journal=journal))
        response = client.post(
            "/api/research/scenario-outcomes",
            json={"XAUUSD": 10.0},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["account_mode"] == "DEMO"
    assert body["horizons_m1_bars"] == [3, 5, 10]
    assert body["snapshot_selection"] == (
        "LATEST_OBSERVATION_PER_SYMBOL_AND_M1_SOURCE_BAR"
    )
    assert body["diagnostics"]["evaluated_hypothesis_count"] == 3
    assert len(body["metrics"]) == 3
    assert body["metrics"][0]["mean_net_directional_return_bps"] == 190.0
    assert body["metrics"][0]["round_trip_cost_assumption_bps"] == 10.0
    assert len(body["observations"]) == 3
    assert body["diagnostics"]["outcome_observation_row_count"] == 3
    assert body["observations"][0]["outcome_label"] == "POSITIVE_NET_FOLLOW_THROUGH"


def test_scenario_outcome_replay_rejects_real_account(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter("REAL")
    journal = _scenario_test_journal(tmp_path)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "scanner", SimpleNamespace(scenario_journal=journal))
        response = client.post(
            "/api/research/scenario-outcomes",
            json={"XAUUSD": 10.0},
        )
    assert response.status_code == 403


def test_scenario_outcome_replay_requires_explicit_costs(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    fake.m1_rates = lambda symbol, count=300: _scenario_test_bars()[-count:]
    journal = _scenario_test_journal(tmp_path)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "scanner", SimpleNamespace(scenario_journal=journal))
        response = client.post(
            "/api/research/scenario-outcomes",
            json={},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["diagnostics"]["missing_cost_count"] == 1
    assert body["metrics"] == []


def test_ema_reaction_outcome_endpoint_is_demo_only_and_replays_confirmed_events(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal

    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    fake.m1_rates = lambda symbol, count=300: _scenario_test_bars()[-count:]
    journal = ScenarioHypothesisJournal(tmp_path / "ema_reaction_scenarios.jsonl")
    journal.append_snapshot(
        symbol="XAUUSD",
        observed_at="2026-12-04T12:00:30+00:00",
        m1_bar_time=1_796_385_600,
        m5_bar_time=1_796_385_300,
        m15_bar_time=1_796_384_700,
        m1_close=100.0,
        quote_mid=100.0,
        multi_timeframe_context={"status": "READY"},
        scenario_analysis={"status": "OBSERVATION_ONLY", "scenarios": []},
        ema_interactions=[{
            "ema": "EMA9", "event": "TOUCH",
            "reaction_state": "REJECTION_CONFIRMED",
            "reaction_direction": "UP", "origin_side": "BELOW",
            "touch_count": 1, "distance_atr": 0.1,
        }],
    )
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "scanner", SimpleNamespace(scenario_journal=journal))
        response = client.post(
            "/api/research/ema-reaction-outcomes",
            json={"XAUUSD": 10.0},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["account_mode"] == "DEMO"
    assert body["horizons_m1_bars"] == [1, 2, 3, 5]
    assert body["measurement"] == (
        "DIRECTIONAL_FOLLOW_THROUGH_AFTER_CONFIRMED_EMA_REACTION"
    )
    assert body["diagnostics"]["confirmed_reaction_count"] == 1


def test_ema_reaction_outcome_endpoint_rejects_real_account(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter("REAL")
    scanner_stub = SimpleNamespace(
        scenario_journal=SimpleNamespace(read_records=lambda: [])
    )
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "scanner", scanner_stub)
        response = client.post(
            "/api/research/ema-reaction-outcomes",
            json={"XAUUSD": 10.0},
        )
    assert response.status_code == 403


def test_ema_reaction_outcome_endpoint_requires_explicit_costs(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    snapshot = {
        "symbol": "XAUUSD",
        "observed_at": "2026-12-04T12:00:30+00:00",
        "m1_bar_time": 1_700_000_000,
        "quote_mid": 100.0,
        "ema_interactions": [{
            "ema": "EMA21", "event": "CROSS_DOWN",
            "reaction_state": "PENETRATION_CONFIRMED", "reaction_direction": "DOWN",
        }],
    }
    scanner_stub = SimpleNamespace(
        scenario_journal=SimpleNamespace(read_records=lambda: [snapshot])
    )
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "scanner", scanner_stub)
        response = client.post(
            "/api/research/ema-reaction-outcomes",
            json={},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["diagnostics"]["missing_cost_count"] == 1
    assert body["metrics"] == []


def test_ema_reaction_outcome_endpoint_replays_individual_tick_journal_rows(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    fake.m1_rates = lambda symbol, count=300: _scenario_test_bars()[-count:]
    tick_record = {
        "symbol": "XAUUSD",
        "observed_at": "2026-12-04T12:00:30.250+00:00",
        "tick_time_msc": 1_796_385_630_250,
        "m1_bar_time": 1_796_385_600,
        "ema": "EMA21",
        "event": "CLEAR",
        "reaction_state": "REJECTION_CONFIRMED",
        "reaction_phase": "RESOLVED",
        "reaction_direction": "UP",
        "origin_side": "BELOW",
        "touch_count": 2,
        "distance_atr": 0.2,
        "price_mid": 100.0,
    }
    scanner_stub = SimpleNamespace(
        scenario_journal=SimpleNamespace(read_records=lambda: []),
        ema_journal=SimpleNamespace(read_records=lambda: [tick_record]),
    )
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        monkeypatch.setattr(api, "scanner", scanner_stub)
        response = client.post(
            "/api/research/ema-reaction-outcomes",
            json={"XAUUSD": 10.0},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["diagnostics"]["journal_snapshot_count"] == 1
    assert body["diagnostics"]["confirmed_reaction_count"] == 1
    assert body["observations"][0]["ema"] == "EMA21"
    assert body["observations"][0]["quote_midpoint_reference"] == 100.0


def test_broker_universe_diagnostics_reports_real_demo_metadata_and_direction_rules(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    fake.market_watch_symbols = lambda: [
        "EURUSD", "Boom 1000 Index", "Crash 500 Index",
        "Volatility 75 Index", "BTCUSD",
    ]
    metadata = {
        "EURUSD": {
            "name": "EURUSD", "path": "Forex\\Majors", "description": "Euro vs US Dollar",
            "trade_mode": "FULL", "trade_allowed": True, "volume_min": 0.01,
            "volume_max": 100.0, "volume_step": 0.01, "contract_size": 100000,
            "digits": 5, "tick_size": 0.00001, "tick_value": 1.0,
        },
        "Boom 1000 Index": {
            "name": "Boom 1000 Index", "path": "Derived\\Synthetics\\Crash Boom Indices",
            "description": "Boom 1000 Index", "trade_mode": "FULL", "trade_allowed": True,
            "volume_min": 0.2, "volume_max": 100.0, "volume_step": 0.2,
            "contract_size": 1.0, "digits": 2, "tick_size": 0.01, "tick_value": 0.1,
        },
        "Crash 500 Index": {
            "name": "Crash 500 Index", "path": "Derived\\Synthetics\\Crash Boom Indices",
            "description": "Crash 500 Index", "trade_mode": "FULL", "trade_allowed": True,
            "volume_min": 0.2, "volume_max": 100.0, "volume_step": 0.2,
            "contract_size": 1.0, "digits": 2, "tick_size": 0.01, "tick_value": 0.1,
        },
        "Volatility 75 Index": {
            "name": "Volatility 75 Index", "path": "Derived\\Synthetics\\Volatility Indices",
            "description": "Volatility 75 Index", "trade_mode": "FULL", "trade_allowed": True,
            "volume_min": 0.001, "volume_max": 100.0, "volume_step": 0.001,
            "contract_size": 1.0, "digits": 2, "tick_size": 0.01, "tick_value": 0.1,
        },
        "BTCUSD": {
            "name": "BTCUSD", "path": "Crypto\\Bitcoin", "description": "Bitcoin vs US Dollar",
            "trade_mode": "FULL", "trade_allowed": True, "volume_min": 0.01,
            "volume_max": 10.0, "volume_step": 0.01, "contract_size": 1.0,
            "digits": 2, "tick_size": 0.01, "tick_value": 0.1,
        },
    }
    fake.symbol_info = lambda symbol: metadata[symbol]
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.get("/api/universe/diagnostics")

    assert response.status_code == 200
    body = response.json()
    assert body["account_mode"] == "DEMO"
    assert body["execution_mode"] == "READ_ONLY"
    assert body["visible_symbol_count"] == 5
    by_symbol = {item["symbol"]: item for item in body["symbols"]}
    assert by_symbol["EURUSD"]["asset_class"] == "FOREX_MAJOR"
    assert by_symbol["Boom 1000 Index"]["allowed_directions"] == ["BUY"]
    assert by_symbol["Crash 500 Index"]["allowed_directions"] == ["SELL"]
    assert by_symbol["Volatility 75 Index"]["allowed_directions"] == ["BUY", "SELL"]
    assert by_symbol["BTCUSD"]["approved"] is False
    assert body["approved_count"] == 4
    assert body["rejected_count"] == 1


def test_broker_universe_diagnostics_rejects_non_demo_and_disconnected(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        blocked = client.get("/api/universe/diagnostics")
        assert blocked.status_code == 403

        api.update_state(connection="DISCONNECTED")
        unavailable = client.get("/api/universe/diagnostics")
        assert unavailable.status_code == 503
