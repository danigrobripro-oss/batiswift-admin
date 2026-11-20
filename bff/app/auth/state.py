"""État OIDC : state, nonce et code_verifier à usage unique (anti-rejeu)."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.auth.tokens import TokenCipher, new_token, sha256_hex
from app.config import Settings

ATTEMPT_TTL = timedelta(minutes=5)


@dataclass(frozen=True)
class AttemptRecord:
    id: uuid.UUID
    attempt_hash: str
    state_hash: str
    nonce_hash: str
    code_verifier_enc: bytes
    return_to: str
    ip: str | None
    created_at: datetime
    expires_at: datetime
    consumed_at: datetime | None


@dataclass(frozen=True)
class AttemptStart:
    attempt_id: str
    state: str
    nonce: str
    code_challenge: str


@dataclass(frozen=True)
class ConsumedAttempt:
    code_verifier: str
    nonce_hash: str
    return_to: str


class AttemptStore(Protocol):
    async def create(self, record: AttemptRecord) -> None: ...

    async def consume(
        self, attempt_hash: str, state_hash: str, now: datetime
    ) -> AttemptRecord | None: ...


def _utcnow() -> datetime:
    return datetime.now(UTC)


def make_pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode("ascii")
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


class LoginAttemptService:
    """Crée et consomme atomiquement une tentative de connexion."""

    def __init__(
        self, store: AttemptStore, settings: Settings, *, clock=_utcnow
    ) -> None:
        self._store = store
        self._settings = settings
        self._clock = clock
        self._cipher = TokenCipher(settings.token_enc_key.get_secret_value())  # type: ignore[union-attr]

    async def start(self, *, return_to: str = "/", ip: str | None = None) -> AttemptStart:
        now = self._clock()
        attempt_id = new_token()
        state = new_token()
        nonce = new_token()
        verifier, challenge = make_pkce_pair()

        record = AttemptRecord(
            id=uuid.uuid4(),
            attempt_hash=sha256_hex(attempt_id),
            state_hash=sha256_hex(state),
            nonce_hash=sha256_hex(nonce),
            code_verifier_enc=self._cipher.encrypt(
                verifier.encode("ascii"), aad=state.encode("ascii")
            ),
            return_to=return_to,
            ip=ip,
            created_at=now,
            expires_at=now + ATTEMPT_TTL,
            consumed_at=None,
        )
        await self._store.create(record)
        return AttemptStart(
            attempt_id=attempt_id, state=state, nonce=nonce, code_challenge=challenge
        )

    async def consume(self, attempt_id: str, state: str) -> ConsumedAttempt | None:
        record = await self._store.consume(
            sha256_hex(attempt_id), sha256_hex(state), self._clock()
        )
        if record is None:
            return None
        verifier = self._cipher.decrypt(
            record.code_verifier_enc, aad=state.encode("ascii")
        ).decode("ascii")
        return ConsumedAttempt(
            code_verifier=verifier, nonce_hash=record.nonce_hash, return_to=record.return_to
        )
