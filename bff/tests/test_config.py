"""Tests de la configuration et des garde-fous de production."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from starlette.responses import Response

from app.config import PRODUCTION_SECRET_MIN_LENGTH, Settings
from app.security import set_session_cookies

_KEYS = {
    "session_secret": "s" * 40,
    "csrf_key": "c" * 40,
    "token_enc_key": "t" * 40,
    "audit_hmac_key": "a" * 40,
    "database_url": "postgresql://user:pass@localhost:5432/admin",
    "oidc_issuer": "https://idp.example/realms/admin",
    "oidc_client_id": "bff",
    "oidc_client_secret": "secret-oidc",
    "oidc_redirect_uri": "https://bff.example/auth/callback",
    "oidc_expected_acr": "2",
    "frontend_url": "https://frontend.example",
    "bff_url": "https://bff.example",
    "cookie_secure": True,
    "allowed_hosts": "bff.example",
    "allowed_origins": "https://frontend.example",
    "webauthn_rp_id": "frontend.example",
    "webauthn_origin": "https://frontend.example",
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


def test_production_requires_distinct_security_keys() -> None:
    with pytest.raises(ValidationError, match="doivent être distinctes"):
        _production(csrf_key="s" * 40)


def test_production_requires_frontend_origin_in_cors_allowlist() -> None:
    with pytest.raises(ValidationError, match="ALLOWED_ORIGINS"):
        _production(allowed_origins="https://other.example")
    with pytest.raises(ValidationError, match="origines HTTPS exactes"):
        _production(allowed_origins="*")


def test_production_session_and_csrf_cookies_are_cross_origin_secure() -> None:
    response = Response()
    settings = _production()
    set_session_cookies(response, settings, "opaque-session", "session-id")
    cookie_headers = response.headers.getlist("set-cookie")
    assert len(cookie_headers) == 2
    assert all(
        "secure" in cookie.lower() and "samesite=none" in cookie.lower()
        for cookie in cookie_headers
    )


def test_production_rejects_debug_mode() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(debug=True)

    assert "DEBUG" in str(excinfo.value)


def test_production_requires_expected_acr() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(oidc_expected_acr="")

    assert "OIDC_EXPECTED_ACR" in str(excinfo.value)


def test_production_requires_https_oidc_issuer() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(oidc_issuer="http://idp.example/realms/admin")

    assert "OIDC_ISSUER" in str(excinfo.value)


def test_production_requires_host_and_https_webauthn_origin() -> None:
    with pytest.raises(ValidationError) as host_error:
        _production(allowed_hosts="")
    assert "ALLOWED_HOSTS" in str(host_error.value)

    with pytest.raises(ValidationError) as origin_error:
        _production(webauthn_origin="http://frontend.example")
    assert "WEBAUTHN_ORIGIN" in str(origin_error.value)


def test_production_rejects_webauthn_origin_outside_rp_domain() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _production(webauthn_origin="https://attacker.example", webauthn_rp_id="attacker.example")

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
