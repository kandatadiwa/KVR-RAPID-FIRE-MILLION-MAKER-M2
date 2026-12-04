from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any


class BrokerDealArchive:
    """Append-only, ticket-deduplicated archive of broker-confirmed KVR deals."""

    def __init__(self, path: str | Path, *, magic: int) -> None:
        self.path = Path(path)
        self.magic = int(magic)
        self._lock = RLock()
        self._tickets: set[int] = set()
        self._load_ticket_index()

    def _load_ticket_index(self) -> None:
        if not self.path.exists():
            return
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(record, dict):
                        continue
                    deal = record.get("deal", {})
                    if not isinstance(deal, dict):
                        continue
                    ticket = int(deal.get("ticket") or 0)
                    if ticket > 0 and int(deal.get("magic") or 0) == self.magic:
                        self._tickets.add(ticket)
        except OSError:
            # Reads remain available; append will surface filesystem errors.
            return

    def append(self, deals: list[dict[str, Any]]) -> int:
        """Persist only new KVR magic-matched tickets; return the number appended."""
        now = datetime.now(UTC).isoformat()
        appended = 0
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                for deal in deals:
                    ticket = int(deal.get("ticket") or 0)
                    if ticket <= 0 or int(deal.get("magic") or 0) != self.magic:
                        continue
                    if ticket in self._tickets:
                        continue
                    record = {
                        "archived_at": now,
                        "event": "BROKER_DEAL_CAPTURED",
                        "deal": deal,
                    }
                    handle.write(json.dumps(record, default=str) + "\n")
                    self._tickets.add(ticket)
                    appended += 1
                if appended:
                    handle.flush()
                    os.fsync(handle.fileno())
        return appended

    def read_deals(self) -> list[dict[str, Any]]:
        """Read archived deals, ignoring malformed/truncated trailing records."""
        if not self.path.exists():
            return []
        deals: list[dict[str, Any]] = []
        seen_tickets: set[int] = set()
        with self._lock:
            try:
                with self.path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            record = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(record, dict):
                            continue
                        deal = record.get("deal")
                        if not isinstance(deal, dict):
                            continue
                        ticket = int(deal.get("ticket") or 0)
                        if (
                            ticket > 0
                            and ticket not in seen_tickets
                            and int(deal.get("magic") or 0) == self.magic
                        ):
                            deals.append(deal)
                            seen_tickets.add(ticket)
            except OSError:
                return []
        return deals

    @property
    def archived_ticket_count(self) -> int:
        with self._lock:
            return len(self._tickets)


def account_scoped_archive_path(
    execution_journal_path: str | Path,
    account: dict[str, Any],
) -> Path:
    """Build a stable, non-identifying archive filename for one broker account."""
    login = str(account.get("login") or "")
    server = str(account.get("server") or "")
    if not login or not server:
        raise ValueError("Broker login and server are required to scope the deal archive.")
    fingerprint = hashlib.sha256(f"{server}:{login}".encode("utf-8")).hexdigest()[:12]
    journal = Path(execution_journal_path)
    return journal.with_name(f"broker_deals_{fingerprint}.jsonl")
