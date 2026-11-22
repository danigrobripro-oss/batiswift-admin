"""Runner d'exécution des tests d'intégration de la Phase 3 : Audit & Robustesse."""

from __future__ import annotations

import sys

from tests import test_phase3_integration as p3

tests = [
    (
        "Cycle de vie Passkey : Enrôlement, authentification, multi-devices, renommage",
        p3.test_integration_full_passkey_lifecycle,
    ),
    (
        "Sécurité Step-Up : Réauthentification requise & Règle dernière méthode d'accès",
        p3.test_integration_step_up_reauth_and_last_access_rule,
    ),
    (
        "Codes de secours : Consommation atomique, usage unique & Anti-bruteforce",
        p3.test_integration_recovery_code_atomic_consumption_and_bruteforce,
    ),
    (
        "Procédure administrative CLI : Contrôle d'identité formel & Scellement HMAC",
        p3.test_integration_cli_emergency_recovery_with_mandatory_identity_audit,
    ),
    (
        "Sécurité CSRF & Cookies : Liaison de session et validation cryptographique",
        p3.test_integration_csrf_protection_and_cookie_prefixes,
    ),
]

print("\n" + "=" * 65)
print("  VALIDATION OFFICIELLE PHASE 3 — BÂTISWIFT ADMIN 2.0")
print("  Audit d'intégration, robustesse & sécurité globale")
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
print(f"  RÉSULTAT PHASE 3 : {passed}/{len(tests)} tests d'intégration validés.")
print("-" * 65 + "\n")

sys.exit(0 if passed == len(tests) else 1)
