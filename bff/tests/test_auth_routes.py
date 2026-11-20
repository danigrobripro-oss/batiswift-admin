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

from app.auth.oidc import OidcClient
from app.auth.session import SessionRecord, SessionService
from app.auth.state import AttemptRecord, LoginAttemptService
from app.auth.tokens import sha256_hex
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

    async def rotate(self, *args: object, **kwargs: object) -> bool:
        return False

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
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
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
            "roles": ["admin"],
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
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
                    "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
                    "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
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


def _settings() -> Settings:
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
    )


def _app(
    *, allowed: bool = True, services_enabled: bool = True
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
    settings = _settings()
    if not services_enabled:
        return (
            TestClient(create_app(settings)),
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
        admins=FakeAdmins(allowed),
        audit=audit,
        oidc=OidcClient(settings, http=httpx.AsyncClient(transport=_handler(state))),
        engine=None,
    )
    return TestClient(create_app(settings, services=services)), state, sessions, attempts, audit


def _start_login(client: TestClient, state: dict) -> tuple[str, dict]:
    response = client.get("/auth/login", follow_redirects=False)
    assert response.status_code == 302
    query = parse_qs(urlparse(response.headers["location"]).query)
    state["nonce"] = query["nonce"][0]
    return query["state"][0], query


def _callback(client: TestClient, state_value: str) -> httpx.Response:
    return client.get(
        f"/auth/callback?state={state_value}&code=code-1", follow_redirects=False
    )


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
    assert any(
        getattr(entry, "result", "") == "denied_mfa" for entry in audit.entries
    )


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
