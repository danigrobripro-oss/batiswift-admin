"""Tests /api/me, CSRF et refus des accès non authentifiés."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.auth.session import SessionContext, SessionRecord
from app.auth.tokens import issue_csrf, issue_reauth_token, verify_csrf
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


class FakePasskeys:
    async def list_by_user_id(self, user_id: uuid.UUID) -> list[object]:
        return []

    async def rename(
        self, passkey_id: uuid.UUID, user_id: uuid.UUID, new_label: str
    ) -> bool:
        return True

    async def count_active(self, user_id: uuid.UUID) -> int:
        return 2

    async def revoke(
        self, passkey_id: uuid.UUID, user_id: uuid.UUID, now: datetime
    ) -> bool:
        return True


class FakeRecoveryCodes:
    async def count_active(self, user_id: uuid.UUID) -> int:
        return 1

    async def generate_codes(
        self, user_id: uuid.UUID, code_hashes: list[str], now: datetime
    ) -> None:
        return None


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
        passkeys=FakePasskeys(),
        recovery_codes=FakeRecoveryCodes(),
    )
    settings = Settings(
        app_env="test", csrf_key="c" * 40, session_secret="s" * 40
    )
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


def test_read_role_can_access_real_catalog_prefixes() -> None:
    client, _ = _app(("admin_read",))
    client.cookies.set("bsadmin_session", "good-token")

    for path in (
        "/api/catalog/providers",
        "/api/catalog/providers/stripe",
        "/api/catalog/active",
        "/api/catalog/switching-guide/render_bff/clever_cloud",
        "/api/catalog/categories",
    ):
        assert client.get(path).status_code == 200, path


def test_self_service_security_reads_are_available_to_all_roles() -> None:
    for role in ("admin_read", "admin_finance", "admin_pii"):
        client, _ = _app((role,))
        client.cookies.set("bsadmin_session", "good-token")

        assert client.get("/auth/webauthn/devices").status_code == 200, role
        assert client.get("/auth/recovery/status").status_code == 200, role


def test_self_service_device_mutations_keep_csrf_and_reauth() -> None:
    client, sessions = _app(("admin_finance",))
    client.cookies.set("bsadmin_session", "good-token")
    device_id = uuid.uuid4()
    path = f"/auth/webauthn/devices/{device_id}"
    payload = {"device_label": "Nouveau nom"}

    assert client.patch(path, json=payload).status_code == 403
    csrf = issue_csrf("c" * 40, str(sessions.context.session.id))
    assert client.patch(
        path, json=payload, headers={"X-CSRF-Token": csrf}
    ).status_code == 200

    assert client.delete(path, headers={"X-CSRF-Token": csrf}).status_code == 403
    reauth = issue_reauth_token("c" * 40, str(USER_ID))
    assert client.delete(
        path,
        headers={"X-CSRF-Token": csrf, "X-Reauth-Token": reauth},
    ).status_code == 200


def test_self_service_recovery_generation_keeps_reauth() -> None:
    client, sessions = _app(("admin_read",))
    client.cookies.set("bsadmin_session", "good-token")
    csrf = issue_csrf("c" * 40, str(sessions.context.session.id))

    assert client.post(
        "/auth/recovery/generate", headers={"X-CSRF-Token": csrf}
    ).status_code == 403
    reauth = issue_reauth_token("c" * 40, str(USER_ID))
    response = client.post(
        "/auth/recovery/generate",
        headers={"X-CSRF-Token": csrf, "X-Reauth-Token": reauth},
    )
    assert response.status_code == 200


def test_webauthn_registration_with_session_requires_csrf() -> None:
    client, _ = _app(("admin_read",))
    client.cookies.set("bsadmin_session", "good-token")

    assert client.post("/auth/webauthn/register-options", json={}).status_code == 403


def test_agent_analyze_requires_csrf_for_admin() -> None:
    client, sessions = _app()
    client.cookies.set("bsadmin_session", "good-token")

    assert client.post("/api/agent/analyze").status_code == 403
    csrf = issue_csrf("c" * 40, str(sessions.context.session.id))
    with patch("app.agent.get_provider", return_value=None):
        response = client.post(
            "/api/agent/analyze", headers={"X-CSRF-Token": csrf}
        )
    assert response.status_code == 200


def test_finance_sync_requires_csrf_for_admin() -> None:
    client, sessions = _app()
    client.cookies.set("bsadmin_session", "good-token")
    csrf = issue_csrf("c" * 40, str(sessions.context.session.id))

    for path in (
        "/api/finance/sync/stripe",
        "/api/finance/sync/clevercloud",
        "/api/finance/sync/mistral",
    ):
        assert client.post(path).status_code == 403, path
        response = client.post(path, headers={"X-CSRF-Token": csrf})
        assert response.status_code == 200, path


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
