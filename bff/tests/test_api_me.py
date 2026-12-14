"""Tests /api/me, CSRF et refus des accès non authentifiés."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from types import SimpleNamespace

import pytest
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
        self.rotate = False

    async def resolve(self, raw: str) -> SessionContext | None:
        if raw != "good-token":
            return None
        if self.rotate:
            return SessionContext(session=self.context.session, new_token="rotated-token")
        return self.context

    async def revoke(self, session_id: uuid.UUID) -> None:
        self.revoked = True


class FakeAdmins:
    def __init__(self, roles: tuple[str, ...] = ("admin",)) -> None:
        self.roles = list(roles)
        self.active = True

    async def get_by_id(self, user_id: uuid.UUID) -> dict:
        return {
            "id": user_id,
            "email": "admin@example.test",
            "display_name": "Admin",
            "status": "active" if self.active else "disabled",
            "roles": self.roles,
        }


class FakeAudit:
    async def record(self, entry: object) -> str:
        return "hmac"


def _app(roles: tuple[str, ...] = ("admin",)) -> tuple[TestClient, FakeSessions]:
    sessions = FakeSessions()
    admins = FakeAdmins(roles)
    sessions.admins = admins
    services = SimpleNamespace(
        sessions=sessions,
        admins=admins,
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


def test_me_renews_rotated_session_cookie() -> None:
    client, sessions = _app()
    sessions.rotate = True
    client.cookies.set("bsadmin_session", "good-token")

    response = client.get("/api/me")

    assert response.status_code == 200
    assert response.cookies["bsadmin_session"] == "rotated-token"
    assert response.cookies.get("bsadmin_csrf")


def test_read_role_cannot_modify_or_view_finance() -> None:
    client, _ = _app(("admin_read",))
    client.cookies.set("bsadmin_session", "good-token")

    assert client.get("/api/me").status_code == 200
    assert client.get("/api/finance/entries").status_code == 403
    assert client.post("/api/agent/analyze").status_code == 403


def test_finance_role_is_limited_to_finance_reads() -> None:
    client, _ = _app(("admin_finance",))
    client.cookies.set("bsadmin_session", "good-token")

    assert client.get("/api/finance/entries").status_code == 200
    assert client.get("/api/agent/status").status_code == 403
    assert client.post("/api/finance/sync/stripe").status_code == 403


def test_pii_role_has_only_identity_and_security_reads() -> None:
    client, sessions = _app(("admin_pii",))
    client.cookies.set("bsadmin_session", "good-token")

    assert client.get("/api/me").status_code == 200
    assert client.get("/api/agent/status").status_code == 403
    csrf = issue_csrf("c" * 40, str(sessions.context.session.id))
    response = client.post("/auth/logout", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 204
    assert sessions.revoked is True


def test_me_rejects_unknown_cookie() -> None:
    client, _ = _app()
    client.cookies.set("bsadmin_session", "mauvais")

    assert client.get("/api/me").status_code == 401


def test_disabled_admin_session_is_revoked_before_access() -> None:
    client, sessions = _app()
    sessions.admins.active = False
    client.cookies.set("bsadmin_session", "good-token")

    assert client.get("/api/me").status_code == 401
    assert sessions.revoked is True


def test_logout_requires_csrf() -> None:
    client, sessions = _app()
    client.cookies.set("bsadmin_session", "good-token")

    response = client.post("/auth/logout")

    assert response.status_code == 403
    assert sessions.revoked is False


@pytest.mark.parametrize(
    "path",
    [
        "/api/agent/analyze",
        "/api/finance/sync/stripe",
        "/api/finance/sync/clevercloud",
        "/api/finance/sync/mistral",
    ],
)
def test_authenticated_mutating_routes_require_csrf(path: str) -> None:
    client, sessions = _app()
    client.cookies.set("bsadmin_session", "good-token")

    assert client.post(path).status_code == 403

    token = issue_csrf("c" * 40, str(sessions.context.session.id))
    assert client.post(path, headers={"X-CSRF-Token": token}).status_code == 200


def test_logout_does_not_reissue_rotated_session_cookie() -> None:
    client, sessions = _app()
    sessions.rotate = True
    client.cookies.set("bsadmin_session", "good-token")
    csrf = issue_csrf("c" * 40, str(sessions.context.session.id))

    response = client.post("/auth/logout", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 204
    assert sessions.revoked is True
    cookies = response.headers.get_list("set-cookie")
    assert not any("rotated-token" in cookie for cookie in cookies)
    parsed = SimpleCookie()
    for cookie in cookies:
        parsed.load(cookie)
    assert parsed["bsadmin_session"].value == ""
    assert parsed["bsadmin_session"]["max-age"] == "0"
    assert parsed["bsadmin_csrf"].value == ""
    assert parsed["bsadmin_csrf"]["max-age"] == "0"


def test_csrf_token_is_bound_to_session() -> None:
    key = "k" * 40
    token = issue_csrf(key, "session-1")

    assert verify_csrf(key, "session-1", token) is True
    assert verify_csrf(key, "session-2", token) is False
    assert verify_csrf(key, "session-1", token + "x") is False


def test_csrf_rejects_empty() -> None:
    assert verify_csrf("k" * 40, "s", "") is False
