"""Tests des modèles (sans base) : structure et contraintes déclarées."""

from __future__ import annotations

from app.db.base import Base
from app.db.models import ROLE_CODES


def test_initial_tables_are_declared() -> None:
    assert set(Base.metadata.tables) == {
        "admin_user",
        "admin_role",
        "admin_user_role",
        "admin_session",
        "oidc_login_attempt",
        "admin_audit_log",
        "provider_sync_log",
        "financial_entry",
        "webauthn_challenge",
        "admin_recovery_attempt",
        "admin_recovery_code",
        "admin_enrollment_token",
        "admin_passkey",
    }


def test_initial_five_tables() -> None:
    initial = {
        "admin_user",
        "admin_role",
        "admin_user_role",
        "admin_session",
        "oidc_login_attempt",
    }
    assert initial.issubset(Base.metadata.tables)


def test_session_has_rotation_grace_columns() -> None:
    table = Base.metadata.tables["admin_session"]
    assert "previous_token_hash" in table.columns
    assert "previous_valid_until" in table.columns
    constraints = {constraint.name for constraint in table.constraints}
    assert "uq_admin_session_token_hash" in constraints


def test_login_attempt_is_unique_on_state_and_attempt() -> None:
    columns = Base.metadata.tables["oidc_login_attempt"].columns
    assert columns["attempt_hash"].unique is True
    assert columns["state_hash"].unique is True


def test_role_codes_are_defined() -> None:
    assert set(ROLE_CODES) == {"admin", "admin_read", "admin_finance", "admin_pii"}
