"""Tests de bout en bout des routes OIDC avec un faux fournisseur contrôlé."""

from __future__ import annotations

import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.auth.oidc import OidcClient, OidcError
from app.auth.session import SessionRecord, SessionService
from app.auth.state import AttemptRecord, LoginAttemptService
from app.auth.tokens import sha256_hex, verify_csrf
from app.config import Settings
from app.main import create_app

ISSUER = "https://idp.test/realms/admin"
CLIENT_ID = "bff"
KID = "kid-1"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_JWK = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
PUBLIC_JWK.update({"kid": KID, "use": "sig", "alg": "RS256"})

NOW = datetime.now(UTC)


class MemorySessionStore:
    def __init__(self) -> None:
        self.rows: dict[str, SessionRecord] = {}

    async def create(self, record: SessionRecord) -> None:
        self.rows[record.token_hash] = record

    async def find_by_token_hash(self, token_hash: str) -> SessionRecord | None:
        return self.rows.get(token_hash)

    async def find_by_previous_hash(self, token_hash: str) -> SessionRecord | None:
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
        if row is None or row.id != session_id or row.revoked_at is not None:
            return False
        rotated = replace(
            row,
            token_hash=new_hash,
            previous_token_hash=old_hash,
            previous_valid_until=previous_valid_until,
            rotated_at=now,
            last_seen_at=now,
        )
        del self.rows[old_hash]
        self.rows[new_hash] = rotated
        return True

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None:
        return None

    async def revoke(self, session_id: uuid.UUID, now: datetime) -> None:
        for key, row in list(self.rows.items()):
            if row.id == session_id:
                self.rows[key] = replace(row, revoked_at=now)


class MemoryAttemptStore:
    def __init__(self) -> None:
        self.rows: dict[str, AttemptRecord] = {}

    async def create(self, record: AttemptRecord) -> None:
        self.rows[record.attempt_hash] = record

    async def consume(
        self, attempt_hash: str, state_hash: str, now: datetime
    ) -> AttemptRecord | None:
        row = self.rows.get(attempt_hash)
        if row is None or row.state_hash != state_hash or row.consumed_at is not None:
            return None
        if row.expires_at <= now:
            return None
        row = replace(row, consumed_at=now)
        self.rows[attempt_hash] = row
        return row


class FakeAdmins:
    def __init__(self, allowed: bool = True, roles: list[str] | None = None) -> None:
        self.allowed = allowed
        self.roles = roles or ["admin"]
        self.logins: list[uuid.UUID] = []
        self.user_id = uuid.uuid4()

    async def get_by_sub(self, sub: str) -> dict | None:
        if not self.allowed:
            return None
        return {
            "id": self.user_id,
            "email": "admin@example.test",
            "display_name": "Admin",
            "status": "active",
            "roles": self.roles,
        }

    async def get_by_id(self, user_id: uuid.UUID) -> dict | None:
        if not self.allowed or user_id != self.user_id:
            return None
        return {
            "id": self.user_id,
            "email": "admin@example.test",
            "display_name": "Admin",
            "status": "active",
            "roles": self.roles,
        }

    async def mark_login(self, user_id: uuid.UUID, when: datetime) -> None:
        self.logins.append(user_id)


class FakeAudit:
    def __init__(self) -> None:
        self.entries: list[object] = []

    async def record(self, entry: object) -> str:
        self.entries.append(entry)
        return "hmac"


def _handler(state: dict) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": state.get("metadata_issuer", ISSUER),
                    "authorization_endpoint": state.get(
                        "authorization_endpoint", f"{ISSUER}/protocol/openid-connect/auth"
                    ),
                    "token_endpoint": state.get(
                        "token_endpoint", f"{ISSUER}/protocol/openid-connect/token"
                    ),
                    "jwks_uri": state.get(
                        "jwks_uri", f"{ISSUER}/protocol/openid-connect/certs"
                    ),
                },
            )
        if request.url.path.endswith("/protocol/openid-connect/certs"):
            return httpx.Response(200, json={"keys": [PUBLIC_JWK]})
        if request.url.path.endswith("/protocol/openid-connect/token"):
            if state["token_status"] != 200:
                return httpx.Response(state["token_status"], json={"error": "server_error"})
            claims = {
                "iss": state["issuer"],
                "aud": state["audience"],
                "sub": state["sub"],
                "iat": int(time.time()),
                "exp": int(time.time()) + state["exp_offset"],
                "nonce": state["nonce"],
                "sid": "sid-1",
            }
            if "azp" in state:
                claims["azp"] = state["azp"]
            if state["acr"] is not None:
                claims["acr"] = state["acr"]
            token = jwt.encode(
                claims,
                state["signing_key"],
                algorithm="RS256",
                headers={"kid": KID},
            )
            return httpx.Response(200, json={"id_token": token, "token_type": "Bearer"})
        return httpx.Response(404)

    return httpx.MockTransport(handle)


@pytest.mark.parametrize(
    ("metadata_change", "value"),
    [
        ("metadata_issuer", "https://attacker.test/issuer"),
        ("authorization_endpoint", "http://attacker.test/authorize"),
        ("token_endpoint", "http://attacker.test/token"),
        ("jwks_uri", "http://attacker.test/keys"),
    ],
)
async def test_oidc_discovery_rejects_mismatched_issuer_or_insecure_endpoints(
    metadata_change: str, value: str
) -> None:
    settings = _production_settings()
    http = httpx.AsyncClient(transport=_handler({metadata_change: value}))
    try:
        client = OidcClient(settings, http=http)
        with pytest.raises(OidcError):
            await client.metadata()
    finally:
        await http.aclose()


async def test_oidc_discovery_allows_http_loopback_only_in_development() -> None:
    issuer = "http://localhost:9000/realms/admin"
    settings = _settings().model_copy(update={"oidc_issuer": issuer})
    state = {
        "metadata_issuer": issuer,
        "authorization_endpoint": f"{issuer}/auth",
        "token_endpoint": f"{issuer}/token",
        "jwks_uri": f"{issuer}/certs",
    }
    http = httpx.AsyncClient(transport=_handler(state))
    try:
        client = OidcClient(settings, http=http)
        metadata = await client.metadata()
        assert metadata["issuer"] == issuer
    finally:
        await http.aclose()


def _settings(
    *,
    frontend_url: str | None = None,
    session_rotation_minutes: int = 30,
    cookie_secure: bool = False,
) -> Settings:
    return Settings(
        app_env="test",
        session_secret="s" * 40,
        csrf_key="c" * 40,
        token_enc_key="t" * 40,
        oidc_issuer=ISSUER,
        oidc_client_id=CLIENT_ID,
        oidc_client_secret="client-secret",
        oidc_redirect_uri="https://admin.test/auth/callback",
        oidc_expected_acr="2",
        frontend_url=frontend_url,
        session_rotation_minutes=session_rotation_minutes,
        cookie_secure=cookie_secure,
    )


def _production_settings(*, session_rotation_minutes: int = 30) -> Settings:
    return Settings(
        app_env="production",
        session_secret="s" * 40,
        csrf_key="c" * 40,
        token_enc_key="t" * 40,
        audit_hmac_key="a" * 40,
        database_url="postgresql://user:pass@localhost:5432/admin",
        oidc_issuer=ISSUER,
        oidc_client_id=CLIENT_ID,
        oidc_client_secret="client-secret",
        oidc_redirect_uri="https://admin.test/auth/callback",
        oidc_expected_acr="2",
        frontend_url="https://frontend.test",
        bff_url="https://admin.test",
        cookie_secure=True,
        allowed_hosts="admin.test,testserver",
        allowed_origins="https://frontend.test",
        webauthn_rp_id="frontend.test",
        webauthn_origin="https://frontend.test",
        session_rotation_minutes=session_rotation_minutes,
    )


def _app(
    *,
    allowed: bool = True,
    services_enabled: bool = True,
    roles: list[str] | None = None,
    session_rotation_minutes: int = 30,
    settings_override: Settings | None = None,
) -> tuple[TestClient, dict, MemorySessionStore, MemoryAttemptStore, FakeAudit]:
    state = {
        "nonce": None,
        "acr": "2",
        "issuer": ISSUER,
        "audience": CLIENT_ID,
        "sub": "sub-1",
        "exp_offset": 300,
        "signing_key": KEY,
        "token_status": 200,
    }
    settings = settings_override or _settings(
        session_rotation_minutes=session_rotation_minutes
    )
    client_options = {"base_url": "https://testserver"} if settings.cookie_secure else {}
    if not services_enabled:
        return (
            TestClient(create_app(settings), **client_options),
            state,
            MemorySessionStore(),
            MemoryAttemptStore(),
            FakeAudit(),
        )

    sessions = MemorySessionStore()
    attempts = MemoryAttemptStore()
    audit = FakeAudit()
    services = SimpleNamespace(
        sessions=SessionService(sessions, settings),
        attempts=LoginAttemptService(attempts, settings),
        admins=FakeAdmins(allowed, roles),
        audit=audit,
        oidc=OidcClient(settings, http=httpx.AsyncClient(transport=_handler(state))),
        engine=None,
    )
    return (
        TestClient(create_app(settings, services=services), **client_options),
        state,
        sessions,
        attempts,
        audit,
    )


def _start_login(client: TestClient, state: dict) -> tuple[str, dict]:
    response = client.get("/auth/login", follow_redirects=False)
    assert response.status_code == 302
    query = parse_qs(urlparse(response.headers["location"]).query)
    state["nonce"] = query["nonce"][0]
    return query["state"][0], query


def _callback(client: TestClient, state_value: str) -> httpx.Response:
    return client.get(f"/auth/callback?state={state_value}&code=code-1", follow_redirects=False)


def test_login_redirects_with_pkce_state_and_acr() -> None:
    client, state, _, attempts, _ = _app()
    state_value, query = _start_login(client, state)

    assert query["code_challenge_method"] == ["S256"]
    assert query["acr_values"] == ["2"]
    assert query["code_challenge"][0]
    assert client.cookies.get("bsadmin_oidc")
    record = next(iter(attempts.rows.values()))
    assert record.state_hash == sha256_hex(state_value)
    assert record.nonce_hash == sha256_hex(state["nonce"])
    assert record.code_verifier_enc.startswith(b"v1")


def test_login_without_configuration_returns_503() -> None:
    client, _, _, _, _ = _app(services_enabled=False)

    assert client.get("/auth/login", follow_redirects=False).status_code == 503


def test_callback_valid_creates_session() -> None:
    client, state, sessions, _, audit = _app()
    state_value, _ = _start_login(client, state)

    response = _callback(client, state_value)

    assert response.status_code == 302
    assert response.headers["location"] == "/"
    assert client.cookies.get("bsadmin_session")
    assert client.cookies.get("bsadmin_csrf")
    assert len(sessions.rows) == 1
    assert any(getattr(entry, "action", "") == "auth.login" for entry in audit.entries)


def test_csrf_endpoint_returns_session_bound_token() -> None:
    client, state, sessions, _, _ = _app()
    state_value, _ = _start_login(client, state)
    assert _callback(client, state_value).status_code == 302
    record = next(iter(sessions.rows.values()))

    response = client.get("/auth/csrf")

    assert response.status_code == 200
    token = response.json()["token"]
    assert verify_csrf("c" * 40, str(record.id), token)
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("role", ["admin_finance", "admin_read", "admin_pii"])
def test_non_admin_roles_can_fetch_csrf_and_logout_without_cookie_reissue(role: str) -> None:
    client, state, sessions, _, audit = _app(roles=[role], session_rotation_minutes=0)
    state_value, _ = _start_login(client, state)
    assert _callback(client, state_value).status_code == 302

    csrf = client.get("/auth/csrf")
    assert csrf.status_code == 200
    token = csrf.json()["token"]
    assert token

    response = client.post("/auth/logout", headers={"X-CSRF-Token": token})

    assert response.status_code == 204
    stored = next(iter(sessions.rows.values()))
    assert stored.revoked_at is not None
    cookie_headers = response.headers.get_list("set-cookie")
    assert len(cookie_headers) == 2
    assert any(
        'bsadmin_session=""' in value and "max-age=0" in value.lower()
        for value in cookie_headers
    )
    assert any(
        'bsadmin_csrf=""' in value and "max-age=0" in value.lower()
        for value in cookie_headers
    )
    assert all("max-age=0" in value.lower() for value in cookie_headers)
    assert client.cookies.get("bsadmin_session") is None
    assert client.cookies.get("bsadmin_csrf") is None
    assert any(getattr(entry, "action", "") == "auth.logout" for entry in audit.entries)


@pytest.mark.parametrize("role", ["admin_finance", "admin_read", "admin_pii"])
def test_production_host_cookies_are_expired_with_secure_attributes(role: str) -> None:
    client, state, sessions, _, _ = _app(
        roles=[role],
        settings_override=_production_settings(session_rotation_minutes=0),
    )
    state_value, _ = _start_login(client, state)

    callback = _callback(client, state_value)
    assert callback.status_code == 302
    oidc_cookie = next(
        value
        for value in callback.headers.get_list("set-cookie")
        if value.startswith("__Host-bsadmin_oidc=")
    )
    assert '__Host-bsadmin_oidc=""' in oidc_cookie
    assert "max-age=0" in oidc_cookie.lower()
    assert "path=/" in oidc_cookie.lower()
    assert "secure" in oidc_cookie.lower()

    csrf = client.get("/auth/csrf")
    assert csrf.status_code == 200
    response = client.post("/auth/logout", headers={"X-CSRF-Token": csrf.json()["token"]})

    assert response.status_code == 204
    assert next(iter(sessions.rows.values())).revoked_at is not None
    expired = response.headers.get_list("set-cookie")
    assert len(expired) == 2
    for name in ("__Host-bsadmin_session", "__Host-bsadmin_csrf"):
        cookie = next(value for value in expired if value.startswith(f'{name}=""'))
        assert "max-age=0" in cookie.lower()
        assert "path=/" in cookie.lower()
        assert "secure" in cookie.lower()


@pytest.mark.parametrize(
    ("role", "path"),
    [
        ("admin_finance", "/api/agent/status"),
        ("admin_read", "/api/finance/entries"),
        ("admin_pii", "/api/agent/status"),
    ],
)
def test_non_admin_role_restrictions_remain_enforced(role: str, path: str) -> None:
    client, state, _, _, _ = _app(roles=[role])
    state_value, _ = _start_login(client, state)
    assert _callback(client, state_value).status_code == 302

    assert client.get(path).status_code == 403


def test_callback_redirects_to_configured_frontend_origin() -> None:
    settings = _settings(frontend_url="https://frontend.test")
    sessions = MemorySessionStore()
    attempts = MemoryAttemptStore()
    state = {
        "nonce": None,
        "acr": "2",
        "issuer": ISSUER,
        "audience": CLIENT_ID,
        "sub": "sub-1",
        "exp_offset": 300,
        "signing_key": KEY,
        "token_status": 200,
    }
    services = SimpleNamespace(
        sessions=SessionService(sessions, settings),
        attempts=LoginAttemptService(attempts, settings),
        admins=FakeAdmins(),
        audit=FakeAudit(),
        oidc=OidcClient(settings, http=httpx.AsyncClient(transport=_handler(state))),
        engine=None,
    )
    client = TestClient(create_app(settings, services=services))
    state_value, _ = _start_login(client, state)

    response = _callback(client, state_value)

    assert response.headers["location"] == "https://frontend.test/"


def test_callback_replay_is_rejected() -> None:
    client, state, sessions, _, _ = _app()
    state_value, _ = _start_login(client, state)
    assert _callback(client, state_value).status_code == 302

    replay = _callback(client, state_value)

    assert replay.status_code == 401
    assert len(sessions.rows) == 1


def test_callback_invalid_state_is_rejected() -> None:
    client, state, sessions, _, _ = _app()
    _start_login(client, state)

    response = _callback(client, "state-invalide")

    assert response.status_code == 401
    assert sessions.rows == {}


def test_callback_without_cookie_is_rejected() -> None:
    client, _, sessions, _, _ = _app()

    response = client.get("/auth/callback?state=x&code=y", follow_redirects=False)

    assert response.status_code == 401
    assert sessions.rows == {}


@pytest.mark.parametrize(
    "mutation",
    [
        {"nonce": "mauvais-nonce"},
        {"signing_key": OTHER_KEY},
        {"issuer": "https://autre-idp.test"},
        {"audience": "autre-client"},
        {"audience": [CLIENT_ID, "autre-client"], "azp": "autre-client"},
        {"sub": 12345},
        {"exp_offset": -10},
        {"token_status": 500},
    ],
)
def test_callback_token_failures_are_rejected(mutation: dict) -> None:
    client, state, sessions, _, _ = _app()
    state_value, _ = _start_login(client, state)
    state.update(mutation)

    response = _callback(client, state_value)

    assert response.status_code == 401
    assert sessions.rows == {}


@pytest.mark.parametrize("acr", ["1", None])
def test_callback_without_required_mfa_is_forbidden(acr: str | None) -> None:
    client, state, sessions, _, audit = _app()
    state_value, _ = _start_login(client, state)
    state["acr"] = acr

    response = _callback(client, state_value)

    assert response.status_code == 403
    assert sessions.rows == {}
    assert any(getattr(entry, "result", "") == "denied_mfa" for entry in audit.entries)


def test_callback_unknown_admin_is_forbidden() -> None:
    client, state, sessions, _, _ = _app(allowed=False)
    state_value, _ = _start_login(client, state)

    response = _callback(client, state_value)

    assert response.status_code == 403
    assert sessions.rows == {}


def test_open_redirect_is_sanitized() -> None:
    client, state, _, _, _ = _app()
    response = client.get("/auth/login?next=//evil.test", follow_redirects=False)
    query = parse_qs(urlparse(response.headers["location"]).query)
    state["nonce"] = query["nonce"][0]

    callback = _callback(client, query["state"][0])

    assert callback.status_code == 302
    assert callback.headers["location"] == "/"
