"""Tests de la sonde de vie et des en-têtes HTTP."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

_PRODUCTION = {
    "session_secret": "s" * 40,
    "csrf_key": "c" * 40,
    "token_enc_key": "t" * 40,
    "audit_hmac_key": "a" * 40,
    "database_url": "postgresql://user:pass@localhost:5432/admin",
    "oidc_issuer": "https://idp.test/realms/admin",
    "oidc_client_id": "bff",
    "oidc_client_secret": "secret",
    "oidc_redirect_uri": "https://bff.test/auth/callback",
    "oidc_expected_acr": "2",
    "frontend_url": "https://frontend.test",
    "bff_url": "https://bff.test",
    "cookie_secure": True,
    "allowed_hosts": "bff.test,testserver",
    "allowed_origins": "https://frontend.test",
    "webauthn_rp_id": "frontend.test",
    "webauthn_origin": "https://frontend.test",
}


def _production_settings() -> Settings:
    return Settings(app_env="production", **_PRODUCTION)


@pytest.fixture()
def skip_audit_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _noop(_: object) -> None:
        return None

    monkeypatch.setattr("app.main._verify_audit_guard", _noop)


def test_healthz_returns_200(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200


def test_healthz_payload_is_structured(client: TestClient) -> None:
    body = client.get("/healthz").json()

    assert set(body) == {"status", "service", "version", "environment", "timestamp"}
    assert body["status"] == "ok"
    assert body["service"] == "BatiSwift Admin BFF"
    assert body["version"] == "0.2.0"
    assert body["environment"] == "test"
    assert isinstance(body["timestamp"], str)
    assert datetime.fromisoformat(body["timestamp"]).tzinfo is not None


def test_healthz_generates_request_id(client: TestClient) -> None:
    response = client.get("/healthz")
    request_id = response.headers.get("X-Request-ID")

    assert request_id is not None
    assert len(request_id) == 32


def test_healthz_forwards_request_id(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "trace-abc-123"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "trace-abc-123"


def test_security_and_cache_headers(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"


def test_docs_available_outside_production(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_docs_disabled_in_production(skip_audit_guard: None) -> None:
    application = create_app(_production_settings())

    with TestClient(application) as production_client:
        assert production_client.get("/docs").status_code == 404
        assert production_client.get("/openapi.json").status_code == 404
        assert production_client.get("/healthz").status_code == 200


def test_production_adds_hsts_and_csp_without_serving_frontend(skip_audit_guard: None) -> None:
    with TestClient(create_app(_production_settings())) as production_client:
        response = production_client.get("/healthz")
        frontend_page = production_client.get("/")

    assert "max-age=31536000" in response.headers["Strict-Transport-Security"]
    csp = response.headers["Content-Security-Policy"]
    assert csp.startswith("default-src 'self'")
    assert "script-src 'self';" in csp
    assert "style-src 'self' 'unsafe-inline';" in csp
    assert "script-src 'self' 'unsafe-inline'" not in csp
    assert frontend_page.status_code == 404


def test_production_cors_allows_only_configured_frontend(skip_audit_guard: None) -> None:
    with TestClient(create_app(_production_settings())) as client:
        allowed = client.options(
            "/api/me",
            headers={
                "Origin": "https://frontend.test",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-csrf-token",
            },
        )
        denied = client.options(
            "/api/me",
            headers={
                "Origin": "https://untrusted.test",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "https://frontend.test"
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in denied.headers


def test_database_unavailable_fails_production_startup() -> None:
    @asynccontextmanager
    async def unavailable_connection():
        raise OSError("simulated PostgreSQL outage")
        yield  # pragma: no cover

    services = SimpleNamespace(engine=SimpleNamespace(connect=unavailable_connection))
    app = create_app(_production_settings(), services=services)

    with pytest.raises(OSError, match="simulated PostgreSQL outage"):
        with TestClient(app):
            pass


class _AuditGuardConnection:
    def __init__(self, enabled_count: int) -> None:
        self.enabled_count = enabled_count

    async def scalar(self, query: object) -> int:
        statement = str(query)
        assert "trg_admin_audit_immutable" in statement
        assert "trg_admin_audit_no_truncate" in statement
        assert "admin_audit_log" in statement
        return self.enabled_count


class _AuditGuardEngine:
    def __init__(self, enabled_count: int) -> None:
        self.connection = _AuditGuardConnection(enabled_count)

    @asynccontextmanager
    async def connect(self):
        yield self.connection

    async def dispose(self) -> None:
        return None


@pytest.mark.parametrize("enabled_count", [0, 1])
def test_production_startup_fails_if_either_audit_trigger_is_missing_or_disabled(
    enabled_count: int,
) -> None:
    engine = _AuditGuardEngine(enabled_count)
    services = SimpleNamespace(engine=engine)
    app = create_app(_production_settings(), services=services)

    with pytest.raises(RuntimeError, match="Protections d'audit absentes ou désactivées"):
        with TestClient(app):
            pass


def test_production_startup_accepts_both_enabled_audit_triggers() -> None:
    engine = _AuditGuardEngine(2)
    services = SimpleNamespace(engine=engine)

    with TestClient(create_app(_production_settings(), services=services)) as client:
        assert client.get("/healthz").status_code == 200
