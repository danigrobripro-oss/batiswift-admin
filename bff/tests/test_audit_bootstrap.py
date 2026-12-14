"""Tests de la chaîne HMAC d'audit et de la CLI de bootstrap."""

from __future__ import annotations

import argparse
import uuid

import pytest

from app.audit import AuditEntry, AuditService, compute_hmac
from app.cli import main, validate_args


class FakeAuditStore:
    def __init__(self) -> None:
        self.entries: list[tuple[AuditEntry, str | None, str]] = []

    async def append(self, entry: AuditEntry, key: str) -> str:
        previous = self.entries[-1][2] if self.entries else None
        digest = compute_hmac(key, previous, entry)
        self.entries.append((entry, previous, digest))
        return digest


def _entry(action: str = "auth.login") -> AuditEntry:
    return AuditEntry(admin_user_id=None, action=action, result="success")


@pytest.mark.asyncio
async def test_audit_chain_links_entries() -> None:
    store = FakeAuditStore()
    service = AuditService(store, "a" * 40)

    first = await service.record(_entry("first"))
    second = await service.record(_entry("second"))

    assert store.entries[0][1] is None
    assert store.entries[1][1] == first
    assert second != first


@pytest.mark.asyncio
async def test_audit_hmac_is_deterministic_and_key_dependent() -> None:
    entry = _entry()

    assert compute_hmac("k1", None, entry) == compute_hmac("k1", None, entry)
    assert compute_hmac("k1", None, entry) != compute_hmac("k2", None, entry)
    assert compute_hmac("k1", "prev", entry) != compute_hmac("k1", None, entry)


def test_validate_args_accepts_valid_input() -> None:
    args = argparse.Namespace(sub=str(uuid.uuid4()), email="admin@example.test", role="admin")

    assert validate_args(args) is None


def test_validate_args_rejects_bad_sub() -> None:
    args = argparse.Namespace(sub="pas-un-uuid", email="a@b.fr", role="admin")
    assert validate_args(args) is not None


def test_validate_args_rejects_bad_email() -> None:
    args = argparse.Namespace(sub=str(uuid.uuid4()), email="invalide", role="admin")
    assert validate_args(args) is not None


def test_validate_args_rejects_unknown_role() -> None:
    args = argparse.Namespace(sub=str(uuid.uuid4()), email="a@b.fr", role="super-admin")
    assert validate_args(args) is not None


def test_bootstrap_refuses_production_without_double_confirmation(
    monkeypatch,
) -> None:
    for name, value in {
        "APP_ENV": "production",
        "SESSION_SECRET": "s" * 40,
        "CSRF_KEY": "c" * 40,
        "TOKEN_ENC_KEY": "t" * 40,
        "AUDIT_HMAC_KEY": "a" * 40,
        "DATABASE_URL": "postgresql://u:p@localhost:5432/x",
        "OIDC_ISSUER": "https://idp.test/realms/x",
        "OIDC_CLIENT_ID": "bff",
        "OIDC_CLIENT_SECRET": "secret",
        "OIDC_REDIRECT_URI": "https://bff.test/auth/callback",
        "OIDC_EXPECTED_ACR": "2",
        "FRONTEND_URL": "https://frontend.test",
        "BFF_URL": "https://bff.test",
        "COOKIE_SECURE": "true",
        "ALLOWED_HOSTS": "bff.test",
        "ALLOWED_ORIGINS": "https://frontend.test",
        "WEBAUTHN_RP_ID": "frontend.test",
        "WEBAUTHN_ORIGIN": "https://frontend.test",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("BOOTSTRAP_ALLOW_PROD", raising=False)

    code = main(
        [
            "create-admin",
            "--sub",
            str(uuid.uuid4()),
            "--email",
            "admin@example.test",
        ]
    )

    assert code == 2
