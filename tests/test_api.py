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
        assert body["independent_symbol_basket_harvesting"] is False
        assert body["basket_target_usd"] == 2.0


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



def test_execution_journal_endpoints_return_summary_and_csv():
    with TestClient(app) as client:
        summary = client.get("/api/journal/summary")
        exported = client.get("/api/journal/export")
    assert summary.status_code == 200
    assert summary.json()["completion_target"] == 500
    assert exported.status_code == 200
    assert "text/csv" in exported.headers["content-type"]



def test_lsrc_endpoint_returns_read_only_demo_m1_report(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    fake = FakeResearchAdapter()
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", fake)
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/lsrc/XAUUSD",
            params={
                "bars_count": 300,
                "holding_bars": 5,
                "spread_bps_round_trip": 2,
                "commission_bps_round_trip": 0.5,
                "slippage_bps_per_side": 1,
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD"
    assert body["timeframe"] == "M1"
    assert body["account_mode"] == "DEMO"
    assert body["execution_mode"] == "READ_ONLY_RESEARCH"
    assert body["method"] == "LSRC_NEXT_BAR_OPEN_STRUCTURAL_STOP_FIXED_HORIZON"
    assert body["bars_count"] == 300
    assert body["cost_assumptions_bps"]["status"] == "ESTIMATED_NOT_BROKER_OBSERVED"
    assert set(body["groups"]) == {
        "C1_SIMPLE_RECLAIM:BUY", "C1_SIMPLE_RECLAIM:SELL",
        "C2_RECLAIM_MICRO_BREAK:BUY", "C2_RECLAIM_MICRO_BREAK:SELL",
    }


def test_lsrc_endpoint_rejects_real_accounts_and_unknown_symbols(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    params = {
        "spread_bps_round_trip": 2,
        "commission_bps_round_trip": 0,
        "slippage_bps_per_side": 1,
    }
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter("REAL"))
        api.update_state(connection="CONNECTED")
        blocked = client.post("/api/research/lsrc/XAUUSD", params=params)
        assert blocked.status_code == 403

        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        unknown = client.post("/api/research/lsrc/UNKNOWN", params=params)
        assert unknown.status_code == 404


def test_lsrc_endpoint_rejects_invalid_cost_assumptions(monkeypatch):
    monkeypatch.setattr("kvr_rapid_fire.api.MT5Adapter.connect", lambda self: None)
    with TestClient(app) as client:
        monkeypatch.setattr(api, "adapter", FakeResearchAdapter())
        api.update_state(connection="CONNECTED")
        response = client.post(
            "/api/research/lsrc/XAUUSD",
            params={
                "spread_bps_round_trip": -1,
                "commission_bps_round_trip": 0,
                "slippage_bps_per_side": 1,
            },
        )
    assert response.status_code == 422
