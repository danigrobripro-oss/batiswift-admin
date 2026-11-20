"""Tests /api/me, CSRF et refus des accès non authentifiés."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.auth.session import SessionContext, SessionRecord
from app.auth.tokens import issue_csrf, verify_csrf
from app.config import Settings
from app.main import create_app

NOW = datetime.now(UTC)
USER_ID = uuid.uuid4()


def _context() -> SessionContext:
    record = SessionRecord(
        id=uuid.uuid4(),
        admin_user_id=USER_ID,
        token_hash="hash",
        previous_token_hash=None,
        previous_valid_until=None,
        rotated_at=NOW,
        created_at=NOW,
        last_seen_at=NOW,
        expires_at=NOW + timedelta(hours=12),
        revoked_at=None,
    )
    return SessionContext(session=record)


class FakeSessions:
    def __init__(self) -> None:
        self.context = _context()
        self.revoked = False

    async def resolve(self, raw: str) -> SessionContext | None:
        return self.context if raw == "good-token" else None

    async def revoke(self, session_id: uuid.UUID) -> None:
        self.revoked = True


class FakeAdmins:
    async def get_by_id(self, user_id: uuid.UUID) -> dict:
        return {
            "id": user_id,
            "email": "admin@example.test",
            "display_name": "Admin",
            "status": "active",
            "roles": ["admin"],
        }


class FakeAudit:
    async def record(self, entry: object) -> str:
        return "hmac"


def _app() -> tuple[TestClient, FakeSessions]:
    sessions = FakeSessions()
    services = SimpleNamespace(
        sessions=sessions,
        admins=FakeAdmins(),
        audit=FakeAudit(),
        attempts=None,
        oidc=None,
    )
    settings = Settings(app_env="test", csrf_key="c" * 40)
    return TestClient(create_app(settings, services=services)), sessions


def test_me_requires_session() -> None:
    client, _ = _app()
    response = client.get("/api/me")

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


def test_me_returns_identity_with_session() -> None:
    client, _ = _app()
    client.cookies.set("bsadmin_session", "good-token")
    response = client.get("/api/me")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(USER_ID),
        "email": "admin@example.test",
        "display_name": "Admin",
        "roles": ["admin"],
    }


def test_me_rejects_unknown_cookie() -> None:
    client, _ = _app()
    client.cookies.set("bsadmin_session", "mauvais")

    assert client.get("/api/me").status_code == 401


def test_logout_requires_csrf() -> None:
    client, sessions = _app()
    client.cookies.set("bsadmin_session", "good-token")

    response = client.post("/auth/logout")

    assert response.status_code == 403
    assert sessions.revoked is False


def test_csrf_token_is_bound_to_session() -> None:
    key = "k" * 40
    token = issue_csrf(key, "session-1")

    assert verify_csrf(key, "session-1", token) is True
    assert verify_csrf(key, "session-2", token) is False
    assert verify_csrf(key, "session-1", token + "x") is False


def test_csrf_rejects_empty() -> None:
    assert verify_csrf("k" * 40, "s", "") is False
