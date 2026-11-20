"""Tests des sessions : création, rotation concurrente, grâce, révocation."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.auth.session import SessionRecord, SessionService
from app.config import Settings

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FakeSessionStore:
    def __init__(self) -> None:
        self.rows: dict[str, SessionRecord] = {}

    async def create(self, record: SessionRecord) -> None:
        self.rows[record.token_hash] = record

    async def find_by_token_hash(self, token_hash: str) -> SessionRecord | None:
        return self.rows.get(token_hash)

    async def find_by_previous_hash(self, token_hash: str) -> SessionRecord | None:
        for row in self.rows.values():
            if row.previous_token_hash == token_hash:
                return row
        return None

    async def rotate(
        self,
        session_id: uuid.UUID,
        old_hash: str,
        new_hash: str,
        now: datetime,
        previous_valid_until: datetime,
    ) -> bool:
        row = self.rows.get(old_hash)
        if row is None or row.id != session_id:
            return False
        if row.revoked_at is not None or row.expires_at <= now:
            return False
        updated = replace(
            row,
            token_hash=new_hash,
            previous_token_hash=old_hash,
            previous_valid_until=previous_valid_until,
            rotated_at=now,
            last_seen_at=now,
        )
        self.rows.pop(old_hash)
        self.rows[new_hash] = updated
        return True

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None:
        for key, row in list(self.rows.items()):
            if row.id == session_id:
                self.rows[key] = replace(row, last_seen_at=now)

    async def revoke(self, session_id: uuid.UUID, now: datetime) -> None:
        for key, row in list(self.rows.items()):
            if row.id == session_id:
                self.rows[key] = replace(row, revoked_at=now)


def _service(
    store: FakeSessionStore, *, now: datetime = NOW, **overrides: object
) -> SessionService:
    values: dict[str, object] = {"app_env": "test", "session_rotation_minutes": 1}
    values.update(overrides)
    settings = Settings(**values)
    return SessionService(store, settings, clock=lambda: now)


@pytest.mark.asyncio
async def test_create_stores_only_hash() -> None:
    store = FakeSessionStore()
    service = _service(store)
    raw, record = await service.create(uuid.uuid4())

    assert raw not in store.rows
    assert record.token_hash in store.rows


@pytest.mark.asyncio
async def test_resolve_valid_session() -> None:
    store = FakeSessionStore()
    service = _service(store)
    raw, _ = await service.create(uuid.uuid4())

    context = await service.resolve(raw)

    assert context is not None
    assert context.new_token is None


@pytest.mark.asyncio
async def test_rotation_after_thirty_minutes() -> None:
    store = FakeSessionStore()
    service = _service(store)
    raw, record = await service.create(uuid.uuid4())

    later = NOW + timedelta(minutes=1, seconds=1)
    service = _service(store, now=later)
    context = await service.resolve(raw)

    assert context is not None
    assert context.new_token is not None
    assert context.session.token_hash != record.token_hash


@pytest.mark.asyncio
async def test_previous_token_accepted_during_grace() -> None:
    store = FakeSessionStore()
    service = _service(store)
    raw, _ = await service.create(uuid.uuid4())

    await _service(store, now=NOW + timedelta(minutes=1, seconds=1)).resolve(raw)
    context = await _service(
        store, now=NOW + timedelta(minutes=1, seconds=10)
    ).resolve(raw)

    assert context is not None
    assert context.new_token is None


@pytest.mark.asyncio
async def test_previous_token_rejected_after_grace() -> None:
    store = FakeSessionStore()
    service = _service(store)
    raw, _ = await service.create(uuid.uuid4())

    await _service(store, now=NOW + timedelta(minutes=1, seconds=1)).resolve(raw)
    context = await _service(
        store, now=NOW + timedelta(minutes=1, seconds=62)
    ).resolve(raw)

    assert context is None


@pytest.mark.asyncio
async def test_concurrent_rotation_has_single_winner() -> None:
    store = FakeSessionStore()
    raw, _ = await service_create(store)
    late = _service(store, now=NOW + timedelta(minutes=1, seconds=1))

    first, second = await asyncio.gather(late.resolve(raw), late.resolve(raw))

    assert first is not None and second is not None
    winners = [context.new_token for context in (first, second) if context.new_token]
    assert len(winners) == 1


async def service_create(store: FakeSessionStore) -> tuple[str, SessionRecord]:
    service = _service(store)
    return await service.create(uuid.uuid4())


@pytest.mark.asyncio
async def test_revoked_session_is_rejected() -> None:
    store = FakeSessionStore()
    service = _service(store)
    raw, record = await service.create(uuid.uuid4())
    await service.revoke(record.id)

    assert await service.resolve(raw) is None


@pytest.mark.asyncio
async def test_idle_timeout_revokes_session() -> None:
    store = FakeSessionStore()
    raw, _ = await _service(store).create(uuid.uuid4())
    context = await _service(store, now=NOW + timedelta(minutes=31)).resolve(raw)

    assert context is None


@pytest.mark.asyncio
async def test_absolute_expiration() -> None:
    store = FakeSessionStore()
    raw, _ = await _service(store).create(uuid.uuid4())
    context = await _service(store, now=NOW + timedelta(hours=13)).resolve(raw)

    assert context is None
