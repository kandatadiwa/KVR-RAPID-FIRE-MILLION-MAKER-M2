from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import kvr_rapid_fire.api as api


def test_start_requires_explicit_demo_execution_arming(monkeypatch):
    monkeypatch.setattr(api, "execution_engine", object())
    fake_adapter = SimpleNamespace(
        account_snapshot=lambda: {"trade_mode": "DEMO"}
    )
    monkeypatch.setattr(api, "adapter", fake_adapter)
    monkeypatch.setattr(api.settings, "trading_enabled", False)
    monkeypatch.setattr(api.settings, "execution_armed", False)
    api.update_state(connection="CONNECTED", execution_active=False)

    with pytest.raises(HTTPException) as error:
        api.start_execution({"lot_size": 0.01})

    assert error.value.status_code == 409
    assert api.snapshot()["execution_active"] is False


def test_start_applies_selected_lot_size_to_demo_engine(monkeypatch):
    journal = []
    fake_engine = SimpleNamespace(_journal=lambda event, **fields: journal.append((event, fields)))
    fake_adapter = SimpleNamespace(account_snapshot=lambda: {"trade_mode": "DEMO"})
    monkeypatch.setattr(api, "execution_engine", fake_engine)
    monkeypatch.setattr(api, "adapter", fake_adapter)
    monkeypatch.setattr(api.settings, "trading_enabled", True)
    monkeypatch.setattr(api.settings, "execution_armed", True)
    api.update_state(connection="CONNECTED", execution_active=False)

    response = api.start_execution({"lot_size": 0.03})

    assert response["execution_active"] is True
    assert response["selected_lot_size"] == 0.03
    assert fake_engine.selected_lot_size == 0.03
    assert api.snapshot()["selected_lot_size"] == 0.03
    assert journal == [("CONTROL_START", {"mode": "DEMO", "selected_lot_size": 0.03})]
    api.update_state(execution_active=False, selected_lot_size=None)

def test_stop_pauses_entries_without_disabling_position_manager():
    api.update_state(execution_active=True)
    response = api.stop_execution()

    assert response["execution_active"] is False
    assert api.snapshot()["execution_active"] is False
    assert "protective management remain active" in response["message"]


def test_close_endpoint_is_demo_only_and_pauses_entries(monkeypatch):
    calls = []
    fake_adapter = SimpleNamespace(account_snapshot=lambda: {"trade_mode": "DEMO"})
    fake_engine = SimpleNamespace(close_all_owned=lambda candidates: calls.append(candidates) or {
        "complete": True, "remaining_tickets": []
    })
    monkeypatch.setattr(api, "adapter", fake_adapter)
    monkeypatch.setattr(api, "execution_engine", fake_engine)
    api.update_state(connection="CONNECTED", execution_active=True, ranked=[])

    result = asyncio.run(api.close_kvr_positions())

    assert result["close"]["complete"] is True
    assert api.snapshot()["execution_active"] is False
    assert calls == [[]]


def test_journal_download_returns_csv_from_persistent_jsonl(monkeypatch, tmp_path: Path):
    journal = tmp_path / "execution_journal.jsonl"
    journal.write_text(json.dumps({
        "timestamp": "2026-12-03T10:00:00+00:00",
        "event": "ORDER_SUBMITTED", "symbol": "XAUUSD", "ticket": 123
    }) + "\n", encoding="utf-8")
    fake_engine = SimpleNamespace(journal_path=journal, magic=26112901)
    monkeypatch.setattr(api, "execution_engine", fake_engine)
    monkeypatch.setattr(api, "adapter", None)
    api.update_state(connection="ERROR")

    response = asyncio.run(api.download_execution_journal())
    async def collect():
        chunks = [
            chunk.encode("utf-8") if isinstance(chunk, str) else chunk
            async for chunk in response.body_iterator
        ]
        return b"".join(chunks).decode("utf-8")
    payload = asyncio.run(collect())

    assert response.media_type == "text/csv"
    assert "ORDER_SUBMITTED" in payload
    assert "XAUUSD" in payload
    assert "123" in payload
