"""Runner d'exécution des tests de la Phase 2 : Multi-passkeys et récupération sécurisée."""

from __future__ import annotations

import sys

from tests import test_phase2_security as p2

tests = [
    (
        "Multi-passkeys : gestion, renommage et listage",
        p2.test_multi_passkeys_management,
    ),
    (
        "Révocation : refus immédiat de connexion après révocation",
        p2.test_passkey_revocation_prevents_login,
    ),
    (
        "Blocage : interdiction de révoquer la dernière méthode d'accès",
        p2.test_cannot_revoke_last_access_method_without_backup,
    ),
    (
        "Codes de secours : format XXXX-XXXX, usage unique et invalidation",
        p2.test_recovery_codes_single_use_and_invalidation,
    ),
    (
        "Anti-bruteforce : limitation des tentatives de codes de secours",
        p2.test_recovery_attempts_rate_limiting,
    ),
    (
        "Step-Up Authentication : jeton de réauthentification temporaire",
        p2.test_step_up_reauth_token,
    ),
    (
        "Récupération administrative : révocation complète et remise à zéro",
        p2.test_administrative_full_recovery_revocations,
    ),
]

print("\n" + "=" * 65)
print("  VALIDATION OFFICIELLE PHASE 2 — BÂTISWIFT ADMIN 2.0")
print("  Multi-appareils, codes de récupération & sécurité administrative")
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
print(f"  RÉSULTAT PHASE 2 : {passed}/{len(tests)} tests validés avec succès.")
print("-" * 65 + "\n")

sys.exit(0 if passed == len(tests) else 1)
