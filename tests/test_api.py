from fastapi.testclient import TestClient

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
