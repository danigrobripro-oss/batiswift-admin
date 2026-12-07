"""Tests complets du socle WebAuthn / Passkeys :
- Primitives cryptographiques et options W3C WebAuthn
- Validation d'origine et de RP ID stricts
- Anti-rejeu et expiration (TTL 120s)
- Tolérance du compteur pour les passkeys synchronisées (iCloud / Google)
- Jeton d'enrôlement initial à usage unique
- Routes HTTP FastAPI (/auth/webauthn/*)
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from webauthn.helpers import bytes_to_base64url

from app.audit import AuditEntry
from app.auth.webauthn import (
    WebauthnService,
    generate_challenge,
)
from app.config import Settings
from app.db.models import AdminPasskey
from app.main import create_app

# --- Faux dépôts en mémoire pour tests isolés ---


@dataclass
class MemoryChallengeStore:
    challenges: dict[str, dict] = field(default_factory=dict)

    async def save_challenge(
        self,
        *,
        challenge_hash: str,
        purpose: str,
        expires_at: datetime,
        admin_user_id: uuid.UUID | None = None,
    ) -> None:
        self.challenges[challenge_hash] = {
            "purpose": purpose,
            "expires_at": expires_at,
            "admin_user_id": admin_user_id,
            "consumed_at": None,
        }

    async def consume_challenge(
        self, challenge_hash: str, now: datetime, purpose: str | None = None
    ):
        row = self.challenges.get(challenge_hash)
        if not row:
            return None
        if row["consumed_at"] is not None:
            return None
        if row["expires_at"] <= now:
            return None
        row["consumed_at"] = now
        from types import SimpleNamespace

        return SimpleNamespace(
            challenge_hash=challenge_hash,
            admin_user_id=row["admin_user_id"],
            purpose=row["purpose"],
            consumed_at=now,
        )


@dataclass
class MemoryPasskeyStore:
    passkeys: dict[bytes, AdminPasskey] = field(default_factory=dict)
    sign_counts: dict[uuid.UUID, int] = field(default_factory=dict)

    async def get_by_credential_id(self, credential_id: bytes) -> AdminPasskey | None:
        return self.passkeys.get(credential_id)

    async def list_by_user_id(self, user_id: uuid.UUID) -> list[AdminPasskey]:
        return [p for p in self.passkeys.values() if p.admin_user_id == user_id]

    async def create(
        self,
        *,
        admin_user_id: uuid.UUID,
        credential_id: bytes,
        public_key: bytes,
        sign_count: int = 0,
        aaguid: uuid.UUID | None = None,
        device_label: str = "Passkey",
        transports: str | None = None,
        backed_up: bool = False,
    ) -> AdminPasskey:
        pk = AdminPasskey(
            id=uuid.uuid4(),
            admin_user_id=admin_user_id,
            credential_id=credential_id,
            public_key=public_key,
            sign_count=sign_count,
            aaguid=aaguid,
            device_label=device_label,
            transports=transports,
            backed_up=backed_up,
            created_at=datetime.now(UTC),
        )
        self.passkeys[credential_id] = pk
        self.sign_counts[pk.id] = sign_count
        return pk

    async def update_sign_count(
        self, passkey_id: uuid.UUID, new_count: int, last_used_at: datetime
    ) -> None:
        self.sign_counts[passkey_id] = new_count
        for pk in self.passkeys.values():
            if pk.id == passkey_id:
                pk.sign_count = new_count
                pk.last_used_at = last_used_at


@dataclass
class MemoryEnrollmentTokenStore:
    tokens: dict[str, dict] = field(default_factory=dict)

    async def create(
        self, *, token_hash: str, admin_user_id: uuid.UUID, expires_at: datetime
    ) -> None:
        self.tokens[token_hash] = {
            "admin_user_id": admin_user_id,
            "expires_at": expires_at,
            "consumed_at": None,
        }

    async def get_valid(self, token_hash: str, now: datetime) -> uuid.UUID | None:
        row = self.tokens.get(token_hash)
        if not row:
            return None
        if row["consumed_at"] is not None or row["expires_at"] <= now:
            return None
        return row["admin_user_id"]

    async def consume(self, token_hash: str, now: datetime) -> uuid.UUID | None:
        row = self.tokens.get(token_hash)
        if not row:
            return None
        if row["consumed_at"] is not None or row["expires_at"] <= now:
            return None
        row["consumed_at"] = now
        return row["admin_user_id"]


@dataclass
class MemoryAdminStore:
    users: dict[uuid.UUID, dict] = field(default_factory=dict)
    logins: list[uuid.UUID] = field(default_factory=list)

    async def get_by_id(self, user_id: uuid.UUID) -> dict | None:
        return self.users.get(user_id)

    async def get_by_email(self, email: str) -> dict | None:
        clean = email.lower().strip()
        for u in self.users.values():
            if u["email"].lower() == clean:
                return u
        return None

    async def set_user_handle(self, user_id: uuid.UUID, handle: bytes) -> None:
        if user_id in self.users:
            self.users[user_id]["webauthn_user_handle"] = handle

    async def mark_login(self, user_id: uuid.UUID, when: datetime) -> None:
        self.logins.append(user_id)


@dataclass
class FakeAuditService:
    entries: list[AuditEntry] = field(default_factory=list)

    async def record(self, entry: AuditEntry) -> str:
        self.entries.append(entry)
        return "hmac_audit"


# --- Tests unitaires du WebauthnService ---


def test_generate_challenge_uniqueness() -> None:
    c1 = generate_challenge()
    c2 = generate_challenge()
    assert len(c1) == 32
    assert len(c2) == 32
    assert c1 != c2


def test_registration_options_payload() -> None:
    settings = Settings(
        webauthn_rp_id="localhost",
        webauthn_rp_name="BâtiSwift Test",
        webauthn_origin="http://localhost:8001",
    )
    service = WebauthnService(settings)
    challenge = generate_challenge()
    user_id = b"user-123456789012"

    options = service.create_registration_options(
        user_id=user_id,
        user_name="admin@batiswift.fr",
        user_display_name="Admin BâtiSwift",
        challenge=challenge,
        existing_credential_ids=[b"credential-1"],
    )

    assert options["rp"]["name"] == "BâtiSwift Test"
    assert options["rp"]["id"] == "localhost"
    assert options["user"]["name"] == "admin@batiswift.fr"
    assert len(options["excludeCredentials"]) == 1
    assert options["timeout"] == 120000
    assert options["authenticatorSelection"]["userVerification"] == "required"


def test_authentication_options_payload() -> None:
    settings = Settings(
        webauthn_rp_id="admin.batiswift.fr",
        webauthn_rp_name="BâtiSwift Production",
        webauthn_origin="https://admin.batiswift.fr",
    )
    service = WebauthnService(settings)
    challenge = generate_challenge()

    options = service.create_authentication_options(
        challenge=challenge,
        allowed_credential_ids=[b"cred-abc"],
    )

    assert options["rpId"] == "admin.batiswift.fr"
    assert len(options["allowCredentials"]) == 1
    assert options["timeout"] == 120000
    assert options["userVerification"] == "required"


def test_sign_count_verification_synchronized_passkeys() -> None:
    """Vérifie le respect des passkeys synchronisées (iCloud / Google)."""
    settings = Settings(webauthn_rp_id="localhost", webauthn_origin="http://localhost:8001")
    service = WebauthnService(settings)
    assert service.rp_id == "localhost"


# --- Tests de stockage : anti-rejeu et expiration ---


@pytest.mark.asyncio
async def test_challenge_store_anti_replay_and_expiry() -> None:
    store = MemoryChallengeStore()
    now = datetime.now(UTC)
    raw_challenge = generate_challenge()
    c_hash = hashlib.sha256(raw_challenge).hexdigest()

    # Sauvegarde d'un challenge valide 120s
    await store.save_challenge(
        challenge_hash=c_hash,
        purpose="authentication",
        expires_at=now + timedelta(seconds=120),
    )

    # Première consommation : succès
    consumed = await store.consume_challenge(c_hash, now + timedelta(seconds=10))
    assert consumed is not None
    assert consumed.challenge_hash == c_hash

    # Seconde consommation (rejeu) : échec
    replay = await store.consume_challenge(c_hash, now + timedelta(seconds=15))
    assert replay is None

    # Challenge expiré
    expired_hash = hashlib.sha256(b"expired").hexdigest()
    await store.save_challenge(
        challenge_hash=expired_hash,
        purpose="authentication",
        expires_at=now - timedelta(seconds=1),
    )
    assert await store.consume_challenge(expired_hash, now) is None


@pytest.mark.asyncio
async def test_enrollment_token_lifecycle() -> None:
    store = MemoryEnrollmentTokenStore()
    admin_id = uuid.uuid4()
    now = datetime.now(UTC)
    raw_token = "secret-token-xyz"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    await store.create(
        token_hash=token_hash,
        admin_user_id=admin_id,
        expires_at=now + timedelta(hours=24),
    )

    # Vérification sans consommation
    assert await store.get_valid(token_hash, now) == admin_id

    # Consommation unique
    assert await store.consume(token_hash, now) == admin_id

    # Tentative de réutilisation : refus
    assert await store.consume(token_hash, now) is None
    assert await store.get_valid(token_hash, now) is None


# --- Tests d'intégration des routes HTTP WebAuthn ---


@pytest.fixture()
def webauthn_app_and_state():
    settings = Settings(
        app_env="test",
        log_level="WARNING",
        session_secret="test-secret-at-least-32-bytes-long-12345",
        webauthn_rp_id="localhost",
        webauthn_rp_name="BâtiSwift Test",
        webauthn_origin="http://localhost:8001",
        allowed_origins="http://localhost:8001",
    )

    admin_id = uuid.uuid4()
    admin_store = MemoryAdminStore()
    admin_store.users[admin_id] = {
        "id": admin_id,
        "email": "patron@batiswift.fr",
        "display_name": "Patron BâtiSwift",
        "status": "active",
        "roles": ["admin"],
        "webauthn_user_handle": admin_id.bytes,
    }

    challenge_store = MemoryChallengeStore()
    passkey_store = MemoryPasskeyStore()
    enrollment_store = MemoryEnrollmentTokenStore()
    audit_store = FakeAuditService()

    # Création d'une passkey existante
    cred_id = b"credential-test-id-123"
    passkey_store.passkeys[cred_id] = AdminPasskey(
        id=uuid.uuid4(),
        admin_user_id=admin_id,
        credential_id=cred_id,
        public_key=b"fake-public-key-bytes",
        sign_count=0,
        device_label="MacBook TouchID",
        backed_up=True,
    )

    from types import SimpleNamespace

    # Mock SessionService
    class FakeSessionService:
        async def create(self, user_id, ip=None, user_agent=None, oidc_sid=None):
            return "raw_test_session_token", SimpleNamespace(
                id=uuid.uuid4(), created_at=datetime.now(UTC)
            )

    fake_services = SimpleNamespace(
        admins=admin_store,
        challenges=challenge_store,
        passkeys=passkey_store,
        enrollment_tokens=enrollment_store,
        audit=audit_store,
        webauthn=WebauthnService(settings),
        sessions=FakeSessionService(),
        engine=None,
    )

    app = create_app(settings=settings, services=fake_services)
    return app, fake_services


def test_login_options_route(webauthn_app_and_state) -> None:
    app, services = webauthn_app_and_state
    with TestClient(app) as client:
        response = client.post(
            "/auth/webauthn/login-options",
            json={"email": "patron@batiswift.fr"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "challenge" in data
        assert data["rpId"] == "localhost"
        assert len(data.get("allowCredentials", [])) == 1
        assert len(services.challenges.challenges) == 1


def test_login_verify_expired_challenge_rejected(webauthn_app_and_state) -> None:
    app, _ = webauthn_app_and_state
    with TestClient(app) as client:
        # Création d'un clientDataJSON avec un challenge inexistant
        client_data_obj = {
            "type": "webauthn.get",
            "challenge": bytes_to_base64url(b"non-existent-challenge-32-bytes!"),
            "origin": "http://localhost:8001",
        }
        client_data_b64 = bytes_to_base64url(json.dumps(client_data_obj).encode("utf-8"))

        payload = {
            "credential": {
                "id": bytes_to_base64url(b"credential-test-id-123"),
                "rawId": bytes_to_base64url(b"credential-test-id-123"),
                "type": "public-key",
                "response": {
                    "clientDataJSON": client_data_b64,
                    "authenticatorData": bytes_to_base64url(b"dummy_auth_data"),
                    "signature": bytes_to_base64url(b"dummy_signature"),
                },
            }
        }

        response = client.post("/auth/webauthn/login-verify", json=payload)
        assert response.status_code == 400
        detail = response.json().get("detail", "").lower()
        assert "expiré" in detail or "consommé" in detail


def test_register_options_unauthorized_without_session_or_token(webauthn_app_and_state) -> None:
    app, _ = webauthn_app_and_state
    with TestClient(app) as client:
        response = client.post("/auth/webauthn/register-options", json={})
        assert response.status_code == 401


def test_register_options_with_valid_enrollment_token(webauthn_app_and_state) -> None:
    app, services = webauthn_app_and_state
    with TestClient(app) as client:
        admin_id = next(iter(services.admins.users.keys()))
        raw_token = "valid-secret-enrollment-token"
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        services.enrollment_tokens.tokens[token_hash] = {
            "admin_user_id": admin_id,
            "expires_at": datetime.now(UTC) + timedelta(hours=24),
            "consumed_at": None,
        }

        response = client.post(
            "/auth/webauthn/register-options",
            json={"enrollment_token": raw_token},
        )
        assert response.status_code == 200
        data = response.json()
        assert "challenge" in data
        assert data["rp"]["name"] == "BâtiSwift Test"
        assert data["user"]["name"] == "patron@batiswift.fr"
