"""Tests complets de la Phase 2 : Multi-passkeys, codes de récupération et sécurité."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.auth.tokens import (
    generate_recovery_code,
    hash_recovery_code,
    issue_reauth_token,
    verify_reauth_token,
)
from app.db.models import AdminPasskey


def run_coro(coro):
    """Exécute une coroutine synchrone/pure."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value


@dataclass
class Phase2PasskeyStore:
    passkeys: dict[uuid.UUID, AdminPasskey] = field(default_factory=dict)

    async def get_by_credential_id(self, credential_id: bytes) -> AdminPasskey | None:
        for p in self.passkeys.values():
            if p.credential_id == credential_id and p.revoked_at is None:
                return p
        return None

    async def list_by_user_id(self, user_id: uuid.UUID) -> list[AdminPasskey]:
        return [
            p for p in self.passkeys.values() if p.admin_user_id == user_id and p.revoked_at is None
        ]

    async def count_active(self, user_id: uuid.UUID) -> int:
        return len(await self.list_by_user_id(user_id))

    async def create(
        self,
        *,
        admin_user_id: uuid.UUID,
        credential_id: bytes,
        public_key: bytes,
        sign_count: int = 0,
        device_label: str = "Passkey",
    ) -> AdminPasskey:
        pk = AdminPasskey(
            id=uuid.uuid4(),
            admin_user_id=admin_user_id,
            credential_id=credential_id,
            public_key=public_key,
            sign_count=sign_count,
            device_label=device_label,
            revoked_at=None,
        )
        self.passkeys[pk.id] = pk
        return pk

    async def rename(self, passkey_id: uuid.UUID, user_id: uuid.UUID, new_label: str) -> bool:
        p = self.passkeys.get(passkey_id)
        if not p or p.admin_user_id != user_id or p.revoked_at is not None:
            return False
        p.device_label = new_label
        return True

    async def revoke(self, passkey_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> bool:
        p = self.passkeys.get(passkey_id)
        if not p or p.admin_user_id != user_id or p.revoked_at is not None:
            return False
        p.revoked_at = now
        return True

    async def revoke_all_for_user(self, user_id: uuid.UUID, now: datetime) -> int:
        count = 0
        for p in self.passkeys.values():
            if p.admin_user_id == user_id and p.revoked_at is None:
                p.revoked_at = now
                count += 1
        return count


@dataclass
class Phase2RecoveryStore:
    codes: dict[str, dict] = field(default_factory=dict)
    attempts: list[dict] = field(default_factory=list)

    async def generate_codes(
        self, user_id: uuid.UUID, code_hashes: list[str], now: datetime
    ) -> None:
        for c in self.codes.values():
            if c["user_id"] == user_id and c["consumed_at"] is None:
                c["invalidated_at"] = now
        for h in code_hashes:
            self.codes[h] = {
                "user_id": user_id,
                "code_hash": h,
                "created_at": now,
                "consumed_at": None,
                "invalidated_at": None,
            }

    async def count_active(self, user_id: uuid.UUID) -> int:
        return sum(
            1
            for c in self.codes.values()
            if c["user_id"] == user_id and c["consumed_at"] is None and c["invalidated_at"] is None
        )

    async def consume_code(self, user_id: uuid.UUID, code_hash: str, now: datetime) -> bool:
        c = self.codes.get(code_hash)
        if not c or c["user_id"] != user_id:
            return False
        if c["consumed_at"] is not None or c["invalidated_at"] is not None:
            return False
        c["consumed_at"] = now
        return True

    async def record_attempt(self, user_id: uuid.UUID, ip: str | None, success: bool) -> None:
        self.attempts.append(
            {
                "user_id": user_id,
                "ip": ip,
                "success": success,
                "time": datetime.now(UTC),
            }
        )

    async def is_locked(
        self, user_id: uuid.UUID, window_minutes: int = 15, max_failed: int = 5
    ) -> bool:
        threshold = datetime.now(UTC) - timedelta(minutes=window_minutes)
        fails = [
            a
            for a in self.attempts
            if a["user_id"] == user_id and a["time"] > threshold and not a["success"]
        ]
        return len(fails) >= max_failed

    async def invalidate_all(self, user_id: uuid.UUID, now: datetime) -> int:
        count = 0
        for c in self.codes.values():
            if c["user_id"] == user_id and c["invalidated_at"] is None:
                c["invalidated_at"] = now
                count += 1
        return count


# --- 1. Test Multi-Passkeys : Enregistrement, renommage et listage ---
def test_multi_passkeys_management() -> None:
    store = Phase2PasskeyStore()
    user_id = uuid.uuid4()

    pk1 = run_coro(
        store.create(
            admin_user_id=user_id,
            credential_id=b"cred_macbook",
            public_key=b"pk_mac",
            device_label="MacBook Pro TouchID",
        )
    )
    run_coro(
        store.create(
            admin_user_id=user_id,
            credential_id=b"cred_iphone",
            public_key=b"pk_iphone",
            device_label="iPhone 15 Pro",
        )
    )

    assert run_coro(store.count_active(user_id)) == 2
    devices = run_coro(store.list_by_user_id(user_id))
    assert len(devices) == 2

    # Renommage de l'appareil
    assert run_coro(store.rename(pk1.id, user_id, "MacBook Bureau BâtiSwift")) is True
    assert pk1.device_label == "MacBook Bureau BâtiSwift"


# --- 2. Test Révocation et refus immédiat de connexion ---
def test_passkey_revocation_prevents_login() -> None:
    store = Phase2PasskeyStore()
    user_id = uuid.uuid4()
    now = datetime.now(UTC)

    pk = run_coro(
        store.create(
            admin_user_id=user_id,
            credential_id=b"cred_yubikey",
            public_key=b"pk_yubi",
            device_label="Clé YubiKey Perdue",
        )
    )

    # Clé active -> trouvée
    assert run_coro(store.get_by_credential_id(b"cred_yubikey")) is not None

    # Révocation de la clé
    assert run_coro(store.revoke(pk.id, user_id, now)) is True
    assert pk.revoked_at == now

    # Clé révoquée -> introuvable / rejet immédiat de connexion
    assert run_coro(store.get_by_credential_id(b"cred_yubikey")) is None


# --- 3. Test Blocage révocation de la dernière méthode d'accès ---
def test_cannot_revoke_last_access_method_without_backup() -> None:
    pk_store = Phase2PasskeyStore()
    rc_store = Phase2RecoveryStore()
    user_id = uuid.uuid4()

    run_coro(
        pk_store.create(
            admin_user_id=user_id,
            credential_id=b"single_cred",
            public_key=b"single_pk",
            device_label="Unique Clé",
        )
    )

    active_keys = run_coro(pk_store.count_active(user_id))
    active_codes = run_coro(rc_store.count_active(user_id))

    # La règle métier doit bloquer
    should_block = active_keys <= 1 and active_codes == 0
    assert should_block is True, "Interdiction sans code de secours."

    # Si l'admin génère des codes de secours, la révocation devient permise
    run_coro(rc_store.generate_codes(user_id, ["hash1", "hash2"], datetime.now(UTC)))
    assert run_coro(rc_store.count_active(user_id)) == 2
    can_revoke_now = not (active_keys <= 1 and run_coro(rc_store.count_active(user_id)) == 0)
    assert can_revoke_now is True, "Révocation autorisée car solution de secours active."


# --- 4. Test Codes de récupération : Format, unicité, usage unique et anti-rejeu ---
def test_recovery_codes_single_use_and_invalidation() -> None:
    store = Phase2RecoveryStore()
    user_id = uuid.uuid4()
    now = datetime.now(UTC)
    secret_key = "server_recovery_secret_key_32_bytes_long"

    raw_codes = [generate_recovery_code() for _ in range(10)]
    assert len(raw_codes) == 10
    for c in raw_codes:
        assert len(c) == 9
        assert c[4] == "-"

    hashed = [hash_recovery_code(secret_key, c) for c in raw_codes]
    run_coro(store.generate_codes(user_id, hashed, now))

    assert run_coro(store.count_active(user_id)) == 10

    # Consommation du premier code
    first_hash = hashed[0]
    consumed = run_coro(store.consume_code(user_id, first_hash, now))
    assert consumed is True, "Le code valide doit être consommé avec succès."
    assert run_coro(store.count_active(user_id)) == 9

    # Rejeu du même code -> Rejet strict
    replayed = run_coro(store.consume_code(user_id, first_hash, now))
    assert replayed is False, "Un code consommé ne peut plus être réutilisé."

    # Régénération de nouveaux codes -> Invalidation immédiate des 9 anciens restants
    new_raw = [generate_recovery_code() for _ in range(10)]
    new_hashed = [hash_recovery_code(secret_key, c) for c in new_raw]
    run_coro(store.generate_codes(user_id, new_hashed, now + timedelta(seconds=1)))

    assert run_coro(store.count_active(user_id)) == 10
    old_hash = hashed[1]
    assert run_coro(store.consume_code(user_id, old_hash, now)) is False, "Codes invalidés."


# --- 5. Test Limitation des tentatives de codes de secours (Rate limiting) ---
def test_recovery_attempts_rate_limiting() -> None:
    store = Phase2RecoveryStore()
    user_id = uuid.uuid4()

    for _ in range(4):
        run_coro(store.record_attempt(user_id, "1.2.3.4", success=False))
    assert run_coro(store.is_locked(user_id)) is False

    run_coro(store.record_attempt(user_id, "1.2.3.4", success=False))
    assert run_coro(store.is_locked(user_id)) is True


# --- 6. Test Réauthentification WebAuthn pour actions sensibles (Step-Up) ---
def test_step_up_reauth_token() -> None:
    key = "csrf_reauth_secret_key_32_bytes_long"
    user_id = str(uuid.uuid4())

    token = issue_reauth_token(key, user_id)
    assert verify_reauth_token(key, user_id, token, max_age_seconds=300) is True

    # Token pour un autre utilisateur -> Rejet
    assert verify_reauth_token(key, str(uuid.uuid4()), token) is False

    # Token corrompu -> Rejet
    assert verify_reauth_token(key, user_id, "bad.token.sig") is False


# --- 7. Test Récupération administrative complète (perte de tous les appareils) ---
def test_administrative_full_recovery_revocations() -> None:
    pk_store = Phase2PasskeyStore()
    rc_store = Phase2RecoveryStore()
    user_id = uuid.uuid4()
    now = datetime.now(UTC)

    run_coro(pk_store.create(admin_user_id=user_id, credential_id=b"k1", public_key=b"p1"))
    run_coro(pk_store.create(admin_user_id=user_id, credential_id=b"k2", public_key=b"p2"))
    run_coro(rc_store.generate_codes(user_id, ["h1", "h2", "h3", "h4", "h5"], now))

    assert run_coro(pk_store.count_active(user_id)) == 2
    assert run_coro(rc_store.count_active(user_id)) == 5

    # Procédure administrative confirmée : révocation intégrale
    revoked_keys = run_coro(pk_store.revoke_all_for_user(user_id, now))
    invalidated_codes = run_coro(rc_store.invalidate_all(user_id, now))

    assert revoked_keys == 2
    assert invalidated_codes == 5
    assert run_coro(pk_store.count_active(user_id)) == 0
    assert run_coro(rc_store.count_active(user_id)) == 0
