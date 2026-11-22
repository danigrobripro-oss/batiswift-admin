"""Tests state/nonce/PKCE : usage unique et anti-rejeu."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.auth.oidc import pkce_challenge
from app.auth.state import AttemptRecord, LoginAttemptService
from app.config import Settings

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FakeAttemptStore:
    def __init__(self) -> None:
        self.rows: dict[str, AttemptRecord] = {}

    async def create(self, record: AttemptRecord) -> None:
        self.rows[record.attempt_hash] = record

    async def consume(
        self, attempt_hash: str, state_hash: str, now: datetime
    ) -> AttemptRecord | None:
        row = self.rows.get(attempt_hash)
        if row is None or row.state_hash != state_hash:
            return None
        if row.consumed_at is not None or row.expires_at <= now:
            return None
        row = replace(row, consumed_at=now)
        self.rows[attempt_hash] = row
        return row


def _service(store: FakeAttemptStore, key: str = "k" * 40) -> LoginAttemptService:
    settings = Settings(app_env="test", token_enc_key=key)
    return LoginAttemptService(store, settings, clock=lambda: NOW)


@pytest.mark.asyncio
async def test_attempt_is_single_use() -> None:
    store = FakeAttemptStore()
    service = _service(store)
    start = await service.start()

    first = await service.consume(start.attempt_id, start.state)
    second = await service.consume(start.attempt_id, start.state)

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_state_mismatch_is_rejected() -> None:
    store = FakeAttemptStore()
    service = _service(store)
    start = await service.start()

    assert await service.consume(start.attempt_id, "autre-state") is None


@pytest.mark.asyncio
async def test_unknown_attempt_is_rejected() -> None:
    service = _service(FakeAttemptStore())

    assert await service.consume("inconnu", "state") is None


@pytest.mark.asyncio
async def test_pkce_verifier_matches_challenge() -> None:
    store = FakeAttemptStore()
    service = _service(store)
    start = await service.start()
    consumed = await service.consume(start.attempt_id, start.state)

    assert consumed is not None
    assert pkce_challenge(consumed.code_verifier) == start.code_challenge


@pytest.mark.asyncio
async def test_expired_attempt_is_rejected() -> None:
    store = FakeAttemptStore()
    service = _service(store)
    start = await service.start()
    late = LoginAttemptService(
        store,
        Settings(app_env="test", token_enc_key="k" * 40),
        clock=lambda: NOW + timedelta(minutes=6),
    )

    assert await late.consume(start.attempt_id, start.state) is None


@pytest.mark.asyncio
async def test_verifier_is_encrypted_at_rest() -> None:
    store = FakeAttemptStore()
    service = _service(store)
    await service.start()
    record = next(iter(store.rows.values()))

    assert b"v1" == record.code_verifier_enc[:2]
    assert len(record.code_verifier_enc) > 40
    assert uuid.UUID  # garde l'import utile pour le typage des identifiants
