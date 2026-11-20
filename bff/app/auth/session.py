"""Sessions administrateur : jetons opaques, rotation atomique, révocation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.auth.tokens import new_token, sha256_hex
from app.config import Settings


@dataclass(frozen=True)
class SessionRecord:
    id: uuid.UUID
    admin_user_id: uuid.UUID
    token_hash: str
    previous_token_hash: str | None
    previous_valid_until: datetime | None
    rotated_at: datetime
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    ip: str | None = None
    user_agent: str | None = None
    oidc_sid: str | None = None
    id_token_enc: bytes | None = None


@dataclass(frozen=True)
class SessionContext:
    session: SessionRecord
    new_token: str | None = None


class SessionStore(Protocol):
    async def create(self, record: SessionRecord) -> None: ...

    async def find_by_token_hash(self, token_hash: str) -> SessionRecord | None: ...

    async def find_by_previous_hash(self, token_hash: str) -> SessionRecord | None: ...

    async def rotate(
        self,
        session_id: uuid.UUID,
        old_hash: str,
        new_hash: str,
        now: datetime,
        previous_valid_until: datetime,
    ) -> bool: ...

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None: ...

    async def revoke(self, session_id: uuid.UUID, now: datetime) -> None: ...


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SessionService:
    """Règles de session indépendantes du stockage (testables)."""

    def __init__(self, store: SessionStore, settings: Settings, *, clock=_utcnow) -> None:
        self._store = store
        self._settings = settings
        self._clock = clock

    @property
    def ttl(self) -> timedelta:
        return timedelta(hours=self._settings.session_ttl_hours)

    @property
    def idle(self) -> timedelta:
        return timedelta(minutes=self._settings.session_idle_minutes)

    @property
    def rotation(self) -> timedelta:
        return timedelta(minutes=self._settings.session_rotation_minutes)

    @property
    def grace(self) -> timedelta:
        return timedelta(seconds=self._settings.session_grace_seconds)

    async def create(
        self,
        admin_user_id: uuid.UUID,
        *,
        ip: str | None = None,
        user_agent: str | None = None,
        oidc_sid: str | None = None,
        id_token_enc: bytes | None = None,
    ) -> tuple[str, SessionRecord]:
        now = self._clock()
        raw = new_token()
        record = SessionRecord(
            id=uuid.uuid4(),
            admin_user_id=admin_user_id,
            token_hash=sha256_hex(raw),
            previous_token_hash=None,
            previous_valid_until=None,
            rotated_at=now,
            created_at=now,
            last_seen_at=now,
            expires_at=now + self.ttl,
            revoked_at=None,
            ip=ip,
            user_agent=user_agent,
            oidc_sid=oidc_sid,
            id_token_enc=id_token_enc,
        )
        await self._store.create(record)
        return raw, record

    async def resolve(self, raw_token: str) -> SessionContext | None:
        now = self._clock()
        token_hash = sha256_hex(raw_token)

        record = await self._store.find_by_token_hash(token_hash)
        from_previous = False
        if record is None:
            record = await self._store.find_by_previous_hash(token_hash)
            from_previous = True
            if (
                record is None
                or record.previous_valid_until is None
                or now >= record.previous_valid_until
            ):
                return None

        if record.revoked_at is not None:
            return None
        if now >= record.expires_at:
            await self._store.revoke(record.id, now)
            return None
        if now - record.last_seen_at > self.idle:
            await self._store.revoke(record.id, now)
            return None

        if from_previous:
            await self._store.touch(record.id, now)
            return SessionContext(session=record)

        new_raw: str | None = None
        if now - record.rotated_at >= self.rotation:
            candidate = new_token()
            rotated = await self._store.rotate(
                record.id,
                token_hash,
                sha256_hex(candidate),
                now,
                now + self.grace,
            )
            if rotated:
                new_raw = candidate
                record = replace(
                    record,
                    token_hash=sha256_hex(candidate),
                    previous_token_hash=token_hash,
                    previous_valid_until=now + self.grace,
                    rotated_at=now,
                    last_seen_at=now,
                )
            else:
                # Rotation concurrente : l'ancien jeton reste accepté pendant la grâce.
                concurrent = await self._store.find_by_previous_hash(token_hash)
                if (
                    concurrent is None
                    or concurrent.previous_valid_until is None
                    or now >= concurrent.previous_valid_until
                ):
                    return None
                record = concurrent

        await self._store.touch(record.id, now)
        return SessionContext(session=record, new_token=new_raw)

    async def revoke(self, session_id: uuid.UUID) -> None:
        await self._store.revoke(session_id, self._clock())
