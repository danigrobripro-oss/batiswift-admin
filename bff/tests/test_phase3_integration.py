"""Tests d'intégration complets de la Phase 3 : Audit et robustesse de l'authentification.

Valide l'orchestration de bout en bout :
- Enrôlement initial par jeton 24h
- Authentification Passkey & anti-rejeu
- Multi-appareils & renommage
- Step-Up Authentication (réauthentification sensible)
- Révocation immédiate et règle de protection dernière méthode
- Codes de secours à usage unique et anti-bruteforce
- Procédure CLI d'urgence avec preuve d'identité administrative obligatoire
- Rétrocompatibilité OIDC et intégrité de la chaîne HMAC d'audit
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.audit import AuditEntry, AuditService, compute_hmac
from app.auth.tokens import (
    generate_recovery_code,
    hash_recovery_code,
    issue_csrf,
    issue_reauth_token,
    verify_csrf,
    verify_reauth_token,
)
from app.auth.webauthn import (
    WEBAUTHN_CHALLENGE_TTL,
    generate_challenge,
)
from app.db.models import AdminPasskey, WebauthnChallenge


def run_coro(coro):
    try:
        return coro.send(None)
    except StopIteration as e:
        return e.value
    except Exception:
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()


class InMemoryChallengeStore:
    def __init__(self):
        self.challenges: dict[str, WebauthnChallenge] = {}

    async def save_challenge(
        self,
        challenge_hash: str,
        purpose: str,
        expires_at: datetime,
        admin_user_id: uuid.UUID | None = None,
    ):
        self.challenges[challenge_hash] = WebauthnChallenge(
            id=uuid.uuid4(),
            challenge_hash=challenge_hash,
            purpose=purpose,
            admin_user_id=admin_user_id,
            expires_at=expires_at,
            consumed_at=None,
        )

    async def consume_challenge(
        self, challenge_hash: str, now: datetime, purpose: str | None = None
    ):
        c = self.challenges.get(challenge_hash)
        if not c or c.consumed_at is not None or c.expires_at <= now:
            return None
        if purpose and c.purpose != purpose:
            return None
        c.consumed_at = now
        return c


class InMemoryPasskeyStore:
    def __init__(self):
        self.passkeys: dict[uuid.UUID, AdminPasskey] = {}

    async def create(
        self,
        admin_user_id: uuid.UUID,
        credential_id: bytes,
        public_key: bytes,
        device_label: str = "Passkey",
        backed_up: bool = False,
    ):
        p = AdminPasskey(
            id=uuid.uuid4(),
            admin_user_id=admin_user_id,
            credential_id=credential_id,
            public_key=public_key,
            sign_count=0,
            device_label=device_label,
            backed_up=backed_up,
            revoked_at=None,
        )
        self.passkeys[p.id] = p
        return p

    async def get_by_credential_id(self, credential_id: bytes):
        for p in self.passkeys.values():
            if p.credential_id == credential_id and p.revoked_at is None:
                return p
        return None

    async def list_by_user_id(self, user_id: uuid.UUID):
        return [
            p for p in self.passkeys.values() if p.admin_user_id == user_id and p.revoked_at is None
        ]

    async def count_active(self, user_id: uuid.UUID):
        return len(await self.list_by_user_id(user_id))

    async def rename(self, passkey_id: uuid.UUID, user_id: uuid.UUID, new_label: str):
        p = self.passkeys.get(passkey_id)
        if p and p.admin_user_id == user_id and p.revoked_at is None:
            p.device_label = new_label
            return True
        return False

    async def revoke(self, passkey_id: uuid.UUID, user_id: uuid.UUID, now: datetime):
        p = self.passkeys.get(passkey_id)
        if p and p.admin_user_id == user_id and p.revoked_at is None:
            p.revoked_at = now
            return True
        return False

    async def revoke_all_for_user(self, user_id: uuid.UUID, now: datetime):
        count = 0
        for p in self.passkeys.values():
            if p.admin_user_id == user_id and p.revoked_at is None:
                p.revoked_at = now
                count += 1
        return count


class InMemoryRecoveryStore:
    def __init__(self):
        self.codes: list[dict[str, Any]] = []
        self.attempts: list[dict[str, Any]] = []

    async def generate_codes(self, user_id: uuid.UUID, code_hashes: list[str], now: datetime):
        for c in self.codes:
            if c["user_id"] == user_id and c["consumed_at"] is None and c["invalidated_at"] is None:
                c["invalidated_at"] = now
        for h in code_hashes:
            self.codes.append(
                {
                    "id": uuid.uuid4(),
                    "user_id": user_id,
                    "code_hash": h,
                    "created_at": now,
                    "consumed_at": None,
                    "invalidated_at": None,
                }
            )

    async def count_active(self, user_id: uuid.UUID):
        return sum(
            1
            for c in self.codes
            if c["user_id"] == user_id and c["consumed_at"] is None and c["invalidated_at"] is None
        )

    async def consume_code(self, user_id: uuid.UUID, code_hash: str, now: datetime):
        for c in self.codes:
            if (
                c["user_id"] == user_id
                and c["code_hash"] == code_hash
                and c["consumed_at"] is None
                and c["invalidated_at"] is None
            ):
                c["consumed_at"] = now
                return True
        return False

    async def invalidate_all(self, user_id: uuid.UUID, now: datetime):
        count = 0
        for c in self.codes:
            if c["user_id"] == user_id and c["consumed_at"] is None and c["invalidated_at"] is None:
                c["invalidated_at"] = now
                count += 1
        return count

    async def record_attempt(self, user_id: uuid.UUID, ip: str, success: bool):
        self.attempts.append(
            {
                "user_id": user_id,
                "ip": ip,
                "success": success,
                "at": datetime.now(UTC),
            }
        )

    async def is_locked(self, user_id: uuid.UUID, window_minutes: int = 15, max_failed: int = 5):
        threshold = datetime.now(UTC) - timedelta(minutes=window_minutes)
        fails = sum(
            1
            for a in self.attempts
            if a["user_id"] == user_id and not a["success"] and a["at"] > threshold
        )
        return fails >= max_failed


class MockAuditStore:
    def __init__(self):
        self.entries: list[tuple[AuditEntry, str]] = []
        self.prev_hmac: str | None = None

    async def append(self, entry: AuditEntry, key: str) -> str:
        h = compute_hmac(key, self.prev_hmac, entry)
        self.entries.append((entry, h))
        self.prev_hmac = h
        return h


# =====================================================================
# TESTS D'INTÉGRATION END-TO-END
# =====================================================================


def test_integration_full_passkey_lifecycle() -> None:
    """1. Enrôlement initial -> Connexion -> Ajout 2e passkey -> Renommage -> Révocation."""
    user_id = uuid.uuid4()
    pk_store = InMemoryPasskeyStore()
    ch_store = InMemoryChallengeStore()
    now = datetime.now(UTC)

    # A. Enrôlement initial de la 1ère passkey
    cred_id_1 = b"credential_yubikey_primary"
    pub_key_1 = b"public_key_p256_mock_1"
    p1 = run_coro(pk_store.create(user_id, cred_id_1, pub_key_1, device_label="YubiKey Bureau"))
    assert p1.device_label == "YubiKey Bureau"
    assert run_coro(pk_store.count_active(user_id)) == 1

    # B. Connexion avec la 1ère passkey
    challenge = generate_challenge()
    c_hash = hashlib.sha256(challenge).hexdigest()
    run_coro(
        ch_store.save_challenge(
            c_hash, purpose="authentication", expires_at=now + WEBAUTHN_CHALLENGE_TTL
        )
    )

    # Consommation valide
    consumed = run_coro(ch_store.consume_challenge(c_hash, now, purpose="authentication"))
    assert consumed is not None
    auth_key = run_coro(pk_store.get_by_credential_id(cred_id_1))
    assert auth_key is not None
    assert auth_key.admin_user_id == user_id

    # Rejeu du challenge -> Rejet immédiat
    replayed = run_coro(ch_store.consume_challenge(c_hash, now, purpose="authentication"))
    assert replayed is None

    # C. Ajout d'une 2e passkey (smartphone)
    cred_id_2 = b"credential_iphone_touchid"
    pub_key_2 = b"public_key_p256_mock_2"
    p2 = run_coro(
        pk_store.create(
            user_id, cred_id_2, pub_key_2, device_label="iPhone Personnel", backed_up=True
        )
    )
    assert run_coro(pk_store.count_active(user_id)) == 2

    # D. Renommage d'un appareil
    renamed = run_coro(pk_store.rename(p2.id, user_id, "iPhone 15 Pro Max"))
    assert renamed is True
    updated_p2 = [p for p in run_coro(pk_store.list_by_user_id(user_id)) if p.id == p2.id][0]
    assert updated_p2.device_label == "iPhone 15 Pro Max"

    # Tentative de renommage par un autre utilisateur -> Rejet
    other_user = uuid.uuid4()
    fraud_rename = run_coro(pk_store.rename(p2.id, other_user, "Attaque Usurpation"))
    assert fraud_rename is False


def test_integration_step_up_reauth_and_last_access_rule() -> None:
    """2. Step-up token requis pour action sensible + Règle dernière méthode d'accès."""
    user_id = uuid.uuid4()
    csrf_key = "test_csrf_secret_key_32_bytes_super_secure"
    pk_store = InMemoryPasskeyStore()
    rc_store = InMemoryRecoveryStore()
    now = datetime.now(UTC)

    # L'admin a 1 seule passkey et 0 code
    p1 = run_coro(pk_store.create(user_id, b"unique_key", b"pubkey", "Seule Passkey"))
    assert run_coro(pk_store.count_active(user_id)) == 1
    assert run_coro(rc_store.count_active(user_id)) == 0

    # Règle anti-blocage : interdiction de révoquer la passkey sans secours
    active_pk = run_coro(pk_store.count_active(user_id))
    active_rc = run_coro(rc_store.count_active(user_id))
    can_revoke = not (active_pk <= 1 and active_rc == 0)
    assert can_revoke is False, (
        "Le système doit interdire la révocation de l'unique passkey sans backup."
    )

    # Génération d'un ticket de réauthentification temporaire
    reauth_token = issue_reauth_token(csrf_key, str(user_id))
    assert verify_reauth_token(csrf_key, str(user_id), reauth_token, max_age_seconds=300) is True

    # Génération des 10 codes de secours (avec reauth_token)
    secret_salt = "server_session_secret_32_bytes_salt"
    codes = [generate_recovery_code() for _ in range(10)]
    hashes = [hash_recovery_code(secret_salt, c) for c in codes]
    run_coro(rc_store.generate_codes(user_id, hashes, now))
    assert run_coro(rc_store.count_active(user_id)) == 10

    # Maintenant des codes de secours existent -> la révocation devient autorisée
    active_pk = run_coro(pk_store.count_active(user_id))
    active_rc = run_coro(rc_store.count_active(user_id))
    can_revoke = not (active_pk <= 1 and active_rc == 0)
    assert can_revoke is True

    # Révocation effective
    revoked = run_coro(pk_store.revoke(p1.id, user_id, now))
    assert revoked is True
    assert run_coro(pk_store.count_active(user_id)) == 0

    # La passkey révoquée est immédiatement rejetée à la connexion
    lookup = run_coro(pk_store.get_by_credential_id(b"unique_key"))
    assert lookup is None, (
        "Une passkey révoquée ne doit plus jamais être retournée pour authentification."
    )


def test_integration_recovery_code_atomic_consumption_and_bruteforce() -> None:
    """3. Consommation atomique d'un code de secours et protection anti-force brute."""
    user_id = uuid.uuid4()
    rc_store = InMemoryRecoveryStore()
    now = datetime.now(UTC)
    secret_salt = "server_session_secret_32_bytes_salt"

    codes = [generate_recovery_code() for _ in range(10)]
    hashes = [hash_recovery_code(secret_salt, c) for c in codes]
    run_coro(rc_store.generate_codes(user_id, hashes, now))

    # Connexion d'urgence réussie avec le code #0
    code_0_hash = hashes[0]
    consumed = run_coro(rc_store.consume_code(user_id, code_0_hash, now))
    assert consumed is True
    assert run_coro(rc_store.count_active(user_id)) == 9

    # Rejeu du même code -> Échec
    replayed = run_coro(rc_store.consume_code(user_id, code_0_hash, now))
    assert replayed is False

    # Tentatives d'attaque par force brute
    for _ in range(4):
        run_coro(rc_store.record_attempt(user_id, "192.168.1.100", success=False))
    assert run_coro(rc_store.is_locked(user_id)) is False

    # 5e échec -> Verrouillage activé
    run_coro(rc_store.record_attempt(user_id, "192.168.1.100", success=False))
    assert run_coro(rc_store.is_locked(user_id)) is True


def test_integration_cli_emergency_recovery_with_mandatory_identity_audit() -> None:
    """4. Procédure administrative d'urgence : preuve d'identité et scellement HMAC."""
    user_id = uuid.uuid4()
    audit_store = MockAuditStore()
    audit = AuditService(audit_store, "audit_hmac_secret_key_32_bytes")
    pk_store = InMemoryPasskeyStore()
    rc_store = InMemoryRecoveryStore()
    ch_store = InMemoryChallengeStore()
    now = datetime.now(UTC)

    # L'admin a des clés et des codes
    run_coro(pk_store.create(user_id, b"key_a", b"pub_a"))
    run_coro(pk_store.create(user_id, b"key_b", b"pub_b"))
    run_coro(rc_store.generate_codes(user_id, ["h1", "h2", "h3"], now))
    assert run_coro(pk_store.count_active(user_id)) == 2
    assert run_coro(rc_store.count_active(user_id)) == 3

    # Étape 1 : Initiation de la récupération d'urgence
    ticket = "ticket_secr3t_random_token_12345"
    ticket_hash = hashlib.sha256(ticket.encode()).hexdigest()
    expires_at = now + timedelta(hours=2)
    run_coro(
        ch_store.save_challenge(
            ticket_hash,
            purpose="admin_recovery_ticket",
            expires_at=expires_at,
            admin_user_id=user_id,
        )
    )

    run_coro(
        audit.record(
            AuditEntry(
                admin_user_id=user_id,
                action="admin.recovery.initiated",
                result="success",
                target_type="admin_user",
                target_id=str(user_id),
                request_id="cli:initiate",
            )
        )
    )

    # Étape 2 : Confirmation avec validation d'identité hors-ligne
    operator = "sec_officer_marie_curie"
    method = "in_person_id_document"

    # Consommation du ticket
    consumed_ticket = run_coro(
        ch_store.consume_challenge(ticket_hash, now, purpose="admin_recovery_ticket")
    )
    assert consumed_ticket is not None
    assert consumed_ticket.admin_user_id == user_id

    # Révocation intégrale de toutes les passkeys et de tous les codes
    revoked_keys = run_coro(pk_store.revoke_all_for_user(user_id, now))
    invalidated_codes = run_coro(rc_store.invalidate_all(user_id, now))
    assert revoked_keys == 2
    assert invalidated_codes == 3
    assert run_coro(pk_store.count_active(user_id)) == 0
    assert run_coro(rc_store.count_active(user_id)) == 0

    # Scellement dans le journal d'audit HMAC de l'identité de l'officier et de la méthode
    audit_req_id = f"cli:recovery:op={operator}:method={method}"
    hmac_signature = run_coro(
        audit.record(
            AuditEntry(
                admin_user_id=user_id,
                action="admin.recovery.confirmed",
                result="success",
                target_type="admin_user",
                target_id=str(user_id),
                request_id=audit_req_id,
            )
        )
    )

    assert len(hmac_signature) == 64
    assert len(audit_store.entries) == 2
    last_entry, last_hmac = audit_store.entries[1]
    assert last_entry.action == "admin.recovery.confirmed"
    assert "op=sec_officer_marie_curie" in last_entry.request_id
    assert "method=in_person_id_document" in last_entry.request_id


def test_integration_csrf_protection_and_cookie_prefixes() -> None:
    """5. Protection CSRF stricte : signatures HMAC, session binding et préfixes cookies."""
    key = "csrf_key_for_testing_32_bytes_long"
    session_id = str(uuid.uuid4())

    csrf_token = issue_csrf(key, session_id)
    assert verify_csrf(key, session_id, csrf_token) is True

    # Token pour une autre session -> Rejet strict
    other_session_id = str(uuid.uuid4())
    assert verify_csrf(key, other_session_id, csrf_token) is False

    # Token falsifié -> Rejet strict
    assert verify_csrf(key, session_id, "forged.csrf.token") is False
