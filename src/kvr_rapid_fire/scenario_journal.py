from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any


class ScenarioHypothesisJournal:
    """Append-only, deduplicated snapshots of scenario evidence and source bars."""

    def __init__(self, path: str | Path = "data/scenario_hypotheses.jsonl") -> None:
        self.path = Path(path)
        self._lock = Lock()
        self._last_signature: dict[str, str] = {}
        self._restore_error: str | None = None
        try:
            self._restore_signatures()
        except OSError as exc:
            self._restore_error = f"{type(exc).__name__}: {exc}"

    def _restore_signatures(self) -> None:
        if not self.path.exists():
            return
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict):
                        symbol = record.get("symbol")
                        signature = record.get("signature")
                        if isinstance(symbol, str) and isinstance(signature, str):
                            self._last_signature[symbol] = signature
        except OSError:
            # A read failure is surfaced on the next append attempt, not treated
            # as proof that the journal is empty or safe to overwrite.
            raise

    def append_snapshot(
        self,
        *,
        symbol: str,
        observed_at: str,
        m1_bar_time: int,
        m5_bar_time: int,
        m15_bar_time: int,
        m1_close: float,
        quote_mid: float | None = None,
        multi_timeframe_context: dict[str, Any],
        scenario_analysis: dict[str, Any],
        ema_interactions: list[dict[str, Any]] | None = None,
    ) -> bool:
        if self._restore_error is not None:
            raise OSError(f"SCENARIO_JOURNAL_RESTORE_FAILED: {self._restore_error}")
        if not symbol or min(m1_bar_time, m5_bar_time, m15_bar_time) <= 0:
            return False
        identity = {
            "m1_bar_time": m1_bar_time,
            "m5_bar_time": m5_bar_time,
            "m15_bar_time": m15_bar_time,
            "multi_timeframe_context": multi_timeframe_context,
            "favored_scenario": scenario_analysis.get("favored_scenario"),
            "scenarios": [
                {
                    "scenario": item.get("scenario"),
                    "status": item.get("status"),
                    "support_points": item.get("support_points"),
                    "opposition_points": item.get("opposition_points"),
                    "net_evidence_points": item.get("net_evidence_points"),
                }
                for item in scenario_analysis.get("scenarios", [])
            ],
            "ema_reactions": [
                {
                    "ema": item.get("ema"),
                    "event": item.get("event"),
                    "reaction_state": item.get("reaction_state"),
                    "reaction_direction": item.get("reaction_direction"),
                    "touch_count": item.get("touch_count"),
                }
                for item in (ema_interactions or [])
            ],
        }
        canonical = json.dumps(
            identity, sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        signature = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self._lock:
            if self._last_signature.get(symbol) == signature:
                return False
            record = {
                "observed_at": observed_at or datetime.now(UTC).isoformat(),
                "symbol": symbol,
                "m1_bar_time": m1_bar_time,
                "m5_bar_time": m5_bar_time,
                "m15_bar_time": m15_bar_time,
                "m1_close": m1_close,
                "quote_mid": quote_mid,
                "multi_timeframe_context": multi_timeframe_context,
                "scenario_analysis": scenario_analysis,
                "ema_interactions": ema_interactions or [],
                "signature": signature,
                "source": "CLOSED_M1_M5_M15_BARS_AND_QUOTE_SAMPLED_EMA_REACTIONS",
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(
                    record, ensure_ascii=True, allow_nan=False, default=str,
                ) + "\n")
            self._last_signature[symbol] = signature
        return True

    def read_records(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        with self._lock, self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(record, dict):
                    records.append(record)
        return records

    @property
    def last_modified(self) -> str | None:
        if not self.path.exists():
            return None
        return datetime.fromtimestamp(
            self.path.stat().st_mtime, tz=UTC,
        ).isoformat()
