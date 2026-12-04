"""Tests de la configuration et des garde-fous de production."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import PRODUCTION_SECRET_MIN_LENGTH, Settings

_KEYS = {
    "session_secret": "s" * 40,
    "csrf_key": "c" * 40,
    "token_enc_key": "t" * 40,
    "audit_hmac_key": "a" * 40,
    "database_url": "postgresql://user:pass@localhost:5432/admin",
    "oidc_issuer": "https://idp.example/realms/admin",
    "oidc_client_id": "bff",
    "oidc_client_secret": "secret-oidc",
    "oidc_redirect_uri": "https://admin.example/auth/callback",
    "oidc_expected_acr": "2",
    "cookie_secure": True,
    "allowed_hosts": "admin.example",
    "webauthn_rp_id": "admin.example",
    "webauthn_origin": "https://admin.example",
}


def _production(**overrides: object) -> Settings:
    values = dict(_KEYS)
    values.update(overrides)
    return Settings(app_env="production", **values)


def test_development_works_without_secrets() -> None:
    settings = Settings(app_env="development")

    assert settings.is_production is False
    assert settings.docs_enabled is True
    assert settings.database_configured is False
    assert settings.oidc_configured is False
    assert settings.session_cookie_name == "bsadmin_session"


def test_production_requires_session_secret() -> None:
    values = dict(_KEYS)
    values.pop("session_secret")
    with pytest.raises(ValidationError) as excinfo:
        Settings(app_env="production", **values)

    assert "SESSION_SECRET" in str(excinfo.value)


def test_production_requires_all_distinct_keys() -> None:
    for name in ("csrf_key", "token_enc_key", "audit_hmac_key"):
        values = dict(_KEYS)
        values.pop(name)
        with pytest.raises(ValidationError) as excinfo:
            Settings(app_env="production", **values)
        assert name.upper() in str(excinfo.value)


def test_production_rejects_short_key() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(session_secret="court")

    assert "SESSION_SECRET" in str(excinfo.value)


def test_production_requires_secure_cookie() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(cookie_secure=False)

    assert "COOKIE_SECURE" in str(excinfo.value)


def test_production_accepts_complete_configuration() -> None:
    settings = _production()

    assert settings.is_production is True
    assert settings.docs_enabled is False
    assert settings.session_cookie_name == "__Host-bsadmin_session"
    assert settings.oidc_cookie_name == "__Host-bsadmin_oidc"
    assert settings.database_dsn == "postgresql+asyncpg://user:pass@localhost:5432/admin"
    assert "s" * 40 not in repr(settings)


def test_production_rejects_debug_mode() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(debug=True)

    assert "DEBUG" in str(excinfo.value)


def test_production_requires_expected_acr() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(oidc_expected_acr="")

    assert "OIDC_EXPECTED_ACR" in str(excinfo.value)


def test_production_requires_host_and_https_webauthn_origin() -> None:
    with pytest.raises(ValidationError) as host_error:
        _production(allowed_hosts="")
    assert "ALLOWED_HOSTS" in str(host_error.value)

    with pytest.raises(ValidationError) as origin_error:
        _production(webauthn_origin="http://admin.example")
    assert "WEBAUTHN_ORIGIN" in str(origin_error.value)


def test_production_rejects_webauthn_origin_outside_rp_domain() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(webauthn_origin="https://attacker.example")

    assert "WEBAUTHN_ORIGIN" in str(excinfo.value)


def test_invalid_environment_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(app_env="recette")


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError) as excinfo:
        Settings(log_level="verbeux")

    assert "LOG_LEVEL" in str(excinfo.value)


def test_log_level_is_normalised() -> None:
    assert Settings(log_level="debug").log_level == "DEBUG"


def test_allowed_hosts_are_split() -> None:
    settings = Settings(app_env="test", allowed_hosts="admin.example.fr, localhost ")

    assert settings.allowed_hosts_list == ["admin.example.fr", "localhost"]


def test_production_secret_minimum_is_enforced() -> None:
    assert PRODUCTION_SECRET_MIN_LENGTH == 32
