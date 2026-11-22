"""Runner d'exécution des tests de sécurité approfondis WebAuthn."""

from __future__ import annotations

import sys

from tests import test_webauthn_security_audit as sec

tests = [
    (
        "Concurrence : challenge consommé simultanément",
        sec.test_concurrent_challenge_consumption,
    ),
    (
        "Cross-Purpose : rejet challenge registration en login",
        sec.test_cross_purpose_challenge_rejection,
    ),
    (
        "Isolation des comptes : credential lié à son admin",
        sec.test_credential_account_isolation,
    ),
    (
        "Incohérence userHandle : détection usurpation",
        sec.test_user_handle_mismatch_detection,
    ),
    (
        "Jeton enrôlement : expiration 24h, usage unique",
        sec.test_enrollment_token_security,
    ),
    (
        "Validation origine stricte",
        sec.test_strict_origin_validation,
    ),
    (
        "Validation RP ID stricte",
        sec.test_strict_rp_id_validation,
    ),
    (
        "Protection CSRF : en-tête obligatoire & signature HMAC",
        sec.test_csrf_protection_requires_header,
    ),
    (
        "Échec connexion : aucune session créée",
        sec.test_login_failure_leaves_no_session,
    ),
]

print("\n" + "=" * 65)
print("  TESTS APPROFONDIS DE SÉCURITÉ WEBAUTHN / AUDIT BÂTISWIFT")
print("=" * 65 + "\n")

passed = 0
for name, fn in tests:
    try:
        fn()
        print(f"  [OK] {name}")
        passed += 1
    except Exception as exc:
        print(f"  [FAIL] {name} -> {exc}")

print("\n" + "-" * 65)
print(f"  RÉSULTAT SÉCURITÉ : {passed}/{len(tests)} tests d'attaque validés.")
print("-" * 65 + "\n")

sys.exit(0 if passed == len(tests) else 1)
