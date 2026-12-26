"""SQL session repository tests in a per-test PostgreSQL schema."""

from __future__ import annotations

import asyncio
import os
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from _postgres_isolation import (
    TemporarySchema,
    assert_schema,
    create_schema_engine,
    create_temporary_schema,
    drop_temporary_schema,
)
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.auth.session import SessionRecord, SessionService
from app.auth.tokens import sha256_hex
from app.config import Settings
from app.db.base import Base
from app.db.models import AdminUser
from app.repositories import SqlSessionStore

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL absent : test PostgreSQL ignoré"
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
async def isolated_schema() -> TemporarySchema:
    schema = await create_temporary_schema(TEST_DATABASE_URL)
    try:
        yield schema
    finally:
        await drop_temporary_schema(TEST_DATABASE_URL, schema)


@pytest.fixture()
async def engine(isolated_schema: TemporarySchema):
    engine = create_schema_engine(TEST_DATABASE_URL, isolated_schema)
    try:
        async with engine.begin() as connection:
            await assert_schema(connection, isolated_schema)
            await connection.run_sync(Base.metadata.create_all)
        yield engine
    finally:
        try:
            async with engine.begin() as connection:
                await assert_schema(connection, isolated_schema)
                await connection.run_sync(Base.metadata.drop_all)
        finally:
            await engine.dispose()


@pytest.fixture()
async def context(engine, isolated_schema: TemporarySchema):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        actual_schema = (await session.execute(text("SELECT current_schema()"))).scalar_one()
        assert actual_schema == isolated_schema.name
        user = AdminUser(
            id=uuid.uuid4(),
            keycloak_sub=f"sub-{uuid.uuid4()}",
            email=f"admin-{uuid.uuid4()}@example.test",
        )
        session.add(user)
        await session.commit()
        user_id = user.id
    clock = Clock()
    store = SqlSessionStore(factory)
    settings = Settings(app_env="test", session_rotation_minutes=1)
    service = SessionService(store, settings, clock=clock)
    return factory, store, service, clock, user_id


async def test_create_and_find_by_hash(context) -> None:
    _, store, service, _, user_id = context
    raw, record = await service.create(user_id)

    found = await store.find_by_token_hash(sha256_hex(raw))

    assert found is not None
    assert found.id == record.id
    assert found.token_hash != raw
    assert await store.find_by_token_hash(raw) is None


async def test_unknown_token_returns_none(context) -> None:
    _, store, _, _, _ = context

    assert await store.find_by_token_hash("inexistant") is None
    assert await store.find_by_previous_hash("inexistant") is None


async def test_rotation_updates_hashes_atomically(context) -> None:
    _, store, service, clock, user_id = context
    raw, record = await service.create(user_id)

    clock.now = NOW + timedelta(minutes=1, seconds=1)
    rotated = await service.resolve(raw)

    assert rotated is not None
    assert rotated.new_token is not None
    assert await store.find_by_token_hash(sha256_hex(raw)) is None
    old = await store.find_by_previous_hash(sha256_hex(raw))
    assert old is not None
    assert old.id == record.id


async def test_concurrent_rotation_has_single_winner(context) -> None:
    _, _, service, clock, user_id = context
    raw, _ = await service.create(user_id)
    clock.now = NOW + timedelta(minutes=1, seconds=1)

    first, second = await asyncio.gather(service.resolve(raw), service.resolve(raw))

    assert first is not None and second is not None
    assert len([ctx.new_token for ctx in (first, second) if ctx.new_token]) == 1


async def test_revocation(context) -> None:
    _, store, service, _, user_id = context
    raw, record = await service.create(user_id)

    await service.revoke(record.id)

    assert await service.resolve(raw) is None
    stored = await store.find_by_token_hash(sha256_hex(raw))
    assert stored is not None and stored.revoked_at is not None


async def test_absolute_expiration(context) -> None:
    _, store, service, clock, user_id = context
    raw, record = await service.create(user_id)

    clock.now = NOW + timedelta(hours=13)
    assert await service.resolve(raw) is None
    stored = await store.find_by_token_hash(sha256_hex(raw))
    assert stored is not None and stored.revoked_at is not None


async def test_idle_expiration(context) -> None:
    _, _, service, clock, user_id = context
    raw, _ = await service.create(user_id)

    clock.now = NOW + timedelta(minutes=31)
    assert await service.resolve(raw) is None


async def test_duplicate_token_hash_is_rejected_then_recovers(context) -> None:
    _, store, _, _, user_id = context
    raw = "jeton-fixe"
    record = SessionRecord(
        id=uuid.uuid4(),
        admin_user_id=user_id,
        token_hash=sha256_hex(raw),
        previous_token_hash=None,
        previous_valid_until=None,
        rotated_at=NOW,
        created_at=NOW,
        last_seen_at=NOW,
        expires_at=NOW + timedelta(hours=12),
        revoked_at=None,
    )
    await store.create(record)

    with pytest.raises(IntegrityError):
        await store.create(replace(record, id=uuid.uuid4()))

    other = await store.create(replace(record, id=uuid.uuid4(), token_hash=sha256_hex("autre")))
    assert other is None


async def test_rotate_on_revoked_session_returns_false(context) -> None:
    _, store, service, _, user_id = context
    raw, record = await service.create(user_id)
    await store.revoke(record.id, NOW)

    rotated = await store.rotate(
        record.id,
        sha256_hex(raw),
        sha256_hex("nouveau"),
        NOW + timedelta(minutes=31),
        NOW + timedelta(minutes=32),
    )

    assert rotated is False
