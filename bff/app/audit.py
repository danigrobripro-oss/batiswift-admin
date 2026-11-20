"""Journal d'audit append-only avec chaîne HMAC."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AuditEntry:
    admin_user_id: uuid.UUID | None
    action: str
    result: str
    target_type: str | None = None
    target_id: str | None = None
    request_id: str | None = None
    ip: str | None = None


class AuditStore(Protocol):
    async def append(self, entry: AuditEntry, key: str) -> str: ...


def compute_hmac(key: str, prev_hmac: str | None, entry: AuditEntry) -> str:
    payload = json.dumps(
        {
            "admin_user_id": str(entry.admin_user_id) if entry.admin_user_id else None,
            "action": entry.action,
            "result": entry.result,
            "target_type": entry.target_type,
            "target_id": entry.target_id,
            "request_id": entry.request_id,
            "ip": entry.ip,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    message = (prev_hmac or "").encode("utf-8") + b"\n" + payload
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


class AuditService:
    def __init__(self, store: AuditStore, key: str) -> None:
        self._store = store
        self._key = key

    async def record(self, entry: AuditEntry) -> str:
        return await self._store.append(entry, self._key)


__all__ = ["AuditEntry", "AuditService", "AuditStore", "compute_hmac"]
