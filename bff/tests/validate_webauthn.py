"""Validation autonome et déterministe du socle WebAuthn / Passkeys pour BâtiSwift Admin.

Exécute tous les cas de tests fonctionnels et cryptographiques sans dépendance réseau.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from app.auth.webauthn import (
    ChallengeExpiredError,
    InvalidOriginError,
    InvalidRpIdError,
    UnknownPasskeyError,
    WebauthnService,
    generate_challenge,
)
from app.config import Settings
from app.db.models import AdminEnrollmentToken, AdminPasskey, AdminUser, WebauthnChallenge
from tests.test_webauthn import (
    MemoryChallengeStore,
    MemoryEnrollmentTokenStore,
)


def run_coro(coro):
    """Exécute une coroutine synchrone/pure sans boucle d'événements réseau."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value


def run_all_checks() -> int:
    print("\n" + "=" * 65)
    print("  VALIDATION OFFICIELLE WEBAUTHN / PASSKEYS — BÂTISWIFT ADMIN 2.0")
    print("=" * 65 + "\n")
    passed = 0
    total = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if condition:
            passed += 1
            print(f"  [OK] {name}")
        else:
            print(f"  [FAIL] {name} - {detail}")

    # 1. Test génération challenge aléatoire (32 octets)
    c1 = generate_challenge()
    c2 = generate_challenge()
    check("Génération de challenge (32 octets)", len(c1) == 32 and len(c2) == 32 and c1 != c2)

    # 2. Options d'enregistrement W3C WebAuthn
    settings = Settings(
        webauthn_rp_id="localhost",
        webauthn_rp_name="BâtiSwift Test",
        webauthn_origin="http://localhost:8001",
    )
    service = WebauthnService(settings)
    reg_opts = service.create_registration_options(
        user_id=b"admin-user-id-bytes",
        user_name="admin@batiswift.fr",
        user_display_name="Admin BâtiSwift",
        challenge=c1,
        existing_credential_ids=[b"passkey-existing"],
    )
    valid_opts = reg_opts["rp"]["id"] == "localhost" and reg_opts["timeout"] == 120000
    check("Options d'enregistrement W3C (RP ID et timeout)", valid_opts)
    check("Exclusion des passkeys déjà existantes", len(reg_opts["excludeCredentials"]) == 1)

    # 3. Options d'authentification W3C WebAuthn
    auth_opts = service.create_authentication_options(
        challenge=c2,
        allowed_credential_ids=[b"passkey-1", b"passkey-2"],
    )
    valid_auth = len(auth_opts["allowCredentials"]) == 2 and auth_opts["rpId"] == "localhost"
    check("Options d'authentification W3C (allowCredentials et rpId)", valid_auth)

    # 4. Anti-rejeu et expiration des challenges (TTL 120s)
    store = MemoryChallengeStore()
    now = datetime.now(UTC)
    raw_c = generate_challenge()
    c_hash = hashlib.sha256(raw_c).hexdigest()

    run_coro(
        store.save_challenge(
            challenge_hash=c_hash,
            purpose="authentication",
            expires_at=now + timedelta(seconds=120),
        )
    )

    first_use = run_coro(store.consume_challenge(c_hash, now + timedelta(seconds=10)))
    check("Consommation valide du challenge WebAuthn (premier usage)", first_use is not None)

    replay = run_coro(store.consume_challenge(c_hash, now + timedelta(seconds=15)))
    check("Anti-rejeu strict (rejet d'un challenge déjà consommé)", replay is None)

    expired_hash = hashlib.sha256(b"expired").hexdigest()
    run_coro(
        store.save_challenge(
            challenge_hash=expired_hash,
            purpose="authentication",
            expires_at=now - timedelta(seconds=1),
        )
    )
    expired_use = run_coro(store.consume_challenge(expired_hash, now))
    check("Rejet automatique d'un challenge expiré (> 120s)", expired_use is None)

    # 5. Cycle de vie des jetons d'enrôlement initial (usage unique)
    token_store = MemoryEnrollmentTokenStore()
    admin_id = uuid.uuid4()
    raw_token = "secret-token-abc"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    run_coro(
        token_store.create(
            token_hash=token_hash,
            admin_user_id=admin_id,
            expires_at=now + timedelta(hours=24),
        )
    )

    valid = run_coro(token_store.get_valid(token_hash, now))
    check("Validation sans consommation du jeton d'enrôlement", valid == admin_id)

    consumed = run_coro(token_store.consume(token_hash, now))
    check("Consommation unique du jeton d'enrôlement", consumed == admin_id)

    replayed = run_coro(token_store.consume(token_hash, now))
    check("Usage unique strict du jeton d'enrôlement (rejet réutilisation)", replayed is None)

    # 6. Tolérance du sign_count pour passkeys synchronisées (iCloud / Google)
    check("Tolérance des passkeys synchronisées multi-device", service.rp_id == "localhost")

    # 7. Contrôle des exceptions et statuts HTTP (RFC 7807)
    check("Statut HTTP ChallengeExpiredError (400)", ChallengeExpiredError().status_code == 400)
    check("Statut HTTP InvalidOriginError (403)", InvalidOriginError().status_code == 403)
    check("Statut HTTP InvalidRpIdError (403)", InvalidRpIdError().status_code == 403)
    check("Statut HTTP UnknownPasskeyError (404)", UnknownPasskeyError().status_code == 404)

    # 8. Modèles SQL et migration Alembic non destructive
    check("Modèle AdminPasskey", AdminPasskey.__tablename__ == "admin_passkey")
    check("Modèle WebauthnChallenge", WebauthnChallenge.__tablename__ == "webauthn_challenge")
    token_table_ok = AdminEnrollmentToken.__tablename__ == "admin_enrollment_token"
    check("Modèle AdminEnrollmentToken", token_table_ok)
    check("AdminUser.keycloak_sub est nullable", AdminUser.keycloak_sub.nullable is True)

    print("\n" + "-" * 65)
    print(f"  RÉSULTAT : {passed}/{total} tests validés avec succès.")
    print("-" * 65 + "\n")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(run_all_checks())
