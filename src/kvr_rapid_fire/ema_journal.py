from __future__ import annotations

import json
from math import isfinite
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any


class EMAInteractionJournal:
    """Append-only local journal of meaningful EMA interaction observations."""

    def __init__(self, path: str | Path = "data/ema_interactions.jsonl") -> None:
        self.path = Path(path)
        self._lock = Lock()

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
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(
                    json.dumps(record, ensure_ascii=True, allow_nan=False) + "\n"
                )
        return len(records)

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
