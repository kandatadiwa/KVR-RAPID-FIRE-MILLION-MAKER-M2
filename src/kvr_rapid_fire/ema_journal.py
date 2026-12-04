from __future__ import annotations

import json
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
from threading import Lock
from typing import Any


class EMAInteractionJournal:
    """Append-only local journal of meaningful EMA interaction observations."""

    def __init__(self, path: str | Path = "data/ema_interactions.jsonl") -> None:
        self.path = Path(path)
        self._lock = Lock()
        self._last_by_symbol_ema: dict[tuple[str, str], tuple[int, set[str]]] = {}
        self._restore_error: str | None = None
        try:
            self._restore_last_tick_index()
        except OSError as exc:
            self._restore_error = f"{type(exc).__name__}: {exc}"

    @staticmethod
    def _dedupe_identity(
        record: dict[str, Any],
    ) -> tuple[tuple[str, str], int, str] | None:
        symbol = str(record.get("symbol") or "")
        ema = str(record.get("ema") or "")
        try:
            tick_time_msc = int(record.get("tick_time_msc") or 0)
            canonical = json.dumps(
                {
                    "tick_time_msc": tick_time_msc,
                    "m1_bar_time": int(record.get("m1_bar_time") or 0),
                    "price_mid": record.get("price_mid"),
                    "ema_level": record.get("ema_level"),
                    "atr": record.get("atr"),
                },
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError, OverflowError):
            return None
        if not symbol or not ema or tick_time_msc <= 0:
            return None
        return (symbol, ema), tick_time_msc, canonical

    def _restore_last_tick_index(self) -> None:
        """Restore each symbol/EMA's latest tick signatures with bounded memory."""
        if not self.path.exists():
            return
        restored: dict[tuple[str, str], tuple[int, set[str]]] = {}
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(record, dict):
                    continue
                identity = self._dedupe_identity(record)
                if identity is None:
                    continue
                key, tick_time_msc, signature = identity
                previous = restored.get(key)
                if previous is None or tick_time_msc > previous[0]:
                    restored[key] = (tick_time_msc, {signature})
                elif tick_time_msc == previous[0]:
                    previous[1].add(signature)
        self._last_by_symbol_ema = restored

    def append(
        self, *, symbol: str, observed_at: str, tick_time_msc: int,
        atr_value: float, interactions: list[dict[str, Any]],
        source: str = "MT5_ONE_SECOND_QUOTE_SAMPLE", m1_bar_time: int = 0,
    ) -> int:
        return self.append_many(
            symbol=symbol,
            atr_value=atr_value,
            observations=[{
                "observed_at": observed_at,
                "tick_time_msc": tick_time_msc,
                "m1_bar_time": m1_bar_time,
                "interactions": interactions,
                "source": source,
            }],
        )

    def append_many(
        self, *, symbol: str, atr_value: float,
        observations: list[dict[str, Any]],
    ) -> int:
        """Append meaningful reactions from an ordered batch in one file write."""
        records: list[dict[str, Any]] = []
        for observation in observations:
            observed_at = str(observation.get("observed_at") or "")
            tick_time_msc = int(observation.get("tick_time_msc") or 0)
            source = str(observation.get("source") or "MT5_TICK_HISTORY")
            interactions = observation.get("interactions") or []
            try:
                observation_atr = float(observation.get("atr", atr_value))
            except (TypeError, ValueError, OverflowError):
                observation_atr = atr_value
            if not isfinite(observation_atr) or observation_atr <= 0:
                continue
            for item in interactions:
                event = str(item.get("event") or "CLEAR")
                phase = str(item.get("reaction_phase") or "IDLE")
                state = str(item.get("reaction_state") or "NONE")
                is_confirmed = state.endswith("_CONFIRMED")
                if (
                    event == "CLEAR"
                    and phase not in {"WATCHING", "PENETRATED"}
                    and not is_confirmed
                ):
                    continue
                records.append({
                    "observed_at": observed_at,
                    "tick_time_msc": tick_time_msc,
                    "m1_bar_time": int(observation.get("m1_bar_time") or 0),
                    "symbol": symbol,
                    "ema": item.get("ema"),
                    "event": event,
                    "reaction_state": state,
                    "reaction_phase": phase,
                    "reaction_direction": item.get("reaction_direction"),
                    "origin_side": item.get("origin_side"),
                    "touch_count": item.get("touch_count"),
                    "confirmation_count": item.get("confirmation_count"),
                    "price_mid": item.get("price_mid"),
                    "ema_level": item.get("level"),
                    "distance": item.get("distance"),
                    "distance_atr": item.get("distance_atr"),
                    "atr": observation_atr,
                    "absorption_assessment": item.get("absorption_assessment"),
                    "source": source,
                })
        if not records:
            return 0
        if self._restore_error is not None:
            raise OSError(f"EMA_JOURNAL_RESTORE_FAILED: {self._restore_error}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            working = {
                key: (tick_time_msc, set(signatures))
                for key, (tick_time_msc, signatures) in self._last_by_symbol_ema.items()
            }
            new_records: list[dict[str, Any]] = []
            for record in records:
                identity = self._dedupe_identity(record)
                if identity is None:
                    continue
                key, tick_time_msc, signature = identity
                previous = working.get(key)
                if previous is not None:
                    if tick_time_msc < previous[0]:
                        continue
                    if tick_time_msc == previous[0] and signature in previous[1]:
                        continue
                    if tick_time_msc == previous[0]:
                        previous[1].add(signature)
                    else:
                        working[key] = (tick_time_msc, {signature})
                else:
                    working[key] = (tick_time_msc, {signature})
                new_records.append(record)
            if not new_records:
                return 0
            try:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.writelines(
                        json.dumps(record, ensure_ascii=True, allow_nan=False) + "\n"
                        for record in new_records
                    )
            except OSError:
                try:
                    self._restore_last_tick_index()
                except OSError as restore_exc:
                    self._restore_error = (
                        f"{type(restore_exc).__name__}: {restore_exc}"
                    )
                raise
            self._last_by_symbol_ema = working
        return len(new_records)

    def read_records(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        with self._lock, self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    records.append(value)
        return records

    @property
    def last_modified(self) -> str | None:
        if not self.path.exists():
            return None
        return datetime.fromtimestamp(self.path.stat().st_mtime, tz=UTC).isoformat()
