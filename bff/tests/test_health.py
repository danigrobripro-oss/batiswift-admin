"""Tests de la sonde de vie et des en-têtes HTTP."""

from __future__ import annotations

from datetime import datetime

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
    "oidc_redirect_uri": "https://admin.test/auth/callback",
    "oidc_expected_acr": "2",
    "cookie_secure": True,
    "allowed_hosts": "admin.test,testserver",
    "webauthn_rp_id": "admin.test",
    "webauthn_origin": "https://admin.test",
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


def test_production_adds_hsts_and_csp(skip_audit_guard: None) -> None:
    with TestClient(create_app(_production_settings())) as production_client:
        response = production_client.get("/healthz")
        providers_page = production_client.get("/prestataires.html")
        providers_script = production_client.get("/js/prestataires.js")

    assert "max-age=31536000" in response.headers["Strict-Transport-Security"]
    csp = response.headers["Content-Security-Policy"]
    assert csp.startswith("default-src 'self'")
    assert "script-src 'self';" in csp
    assert "style-src 'self' 'unsafe-inline';" in csp
    assert "script-src 'self' 'unsafe-inline'" not in csp
    assert providers_page.status_code == 200
    assert b'<script src="/js/prestataires.js" defer></script>' in providers_page.content
    assert providers_script.status_code == 200
