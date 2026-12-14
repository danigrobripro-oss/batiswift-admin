"""Tests de non-divulgation des erreurs de connexion par code de secours."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

USER_ID = uuid.uuid4()


class RecoveryAdmins:
    def __init__(self, mode: str) -> None:
        self.mode = mode

    async def get_by_email(self, email: str) -> dict | None:
        if self.mode == "unknown":
            return None
        return {"id": USER_ID, "email": email, "status": "active"}


class RecoveryAttempts:
    def __init__(self, mode: str) -> None:
        self.mode = mode

    async def is_locked(self, user_id: uuid.UUID) -> bool:
        return self.mode == "locked"

    async def record(self, user_id: uuid.UUID, ip: str | None, *, success: bool) -> None:
        return None


class RecoveryCodes:
    async def consume_code(self, user_id: uuid.UUID, code_hash: str, now: object) -> bool:
        return False


class Audit:
    async def record(self, entry: object) -> str:
        return "test-hmac"


@pytest.mark.parametrize("mode", ["unknown", "locked", "invalid"])
def test_recovery_login_does_not_disclose_account_or_lock_state(mode: str) -> None:
    services = SimpleNamespace(
        admins=RecoveryAdmins(mode),
        recovery_attempts=RecoveryAttempts(mode),
        recovery_codes=RecoveryCodes(),
        audit=Audit(),
        sessions=None,
    )
    client = TestClient(
        create_app(Settings(app_env="test", session_secret="s" * 40), services=services)
    )

    response = client.post(
        "/auth/webauthn/login-recovery",
        json={"email": "admin@example.test", "code": "not-a-real-code"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Identifiants ou code de secours invalides."
