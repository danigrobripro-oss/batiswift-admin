"""Tests du cockpit administratif."""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.cockpit import calculate_management_result
from app.auth.tokens import issue_csrf
from app.config import Settings
from app.main import create_app


class FakeSessions:
    def __init__(self, session_id: uuid.UUID | None = None) -> None:
        self.session_id = session_id or uuid.uuid4()
        self.revoked = False

    async def resolve(self, raw: str) -> object | None:
        session = SimpleNamespace(admin_user_id=uuid.uuid4(), id=self.session_id)
        return SimpleNamespace(session=session) if raw == "good" else None

    async def revoke(self, session_id: uuid.UUID) -> None:
        self.revoked = True


class FakeAdmins:
    def __init__(self) -> None:
        self.active = True

    async def get_by_id(self, user_id: uuid.UUID) -> dict:
        return {
            "id": user_id,
            "status": "active" if self.active else "disabled",
            "roles": ["admin"],
        }


def _app(
    admins: FakeAdmins | None = None,
    settings: Settings | None = None,
    session_id: uuid.UUID | None = None,
    engine: object | None = None,
) -> TestClient:
    services = SimpleNamespace(
        sessions=FakeSessions(session_id=session_id),
        admins=admins or FakeAdmins(),
        attempts=None,
        oidc=None,
        audit=None,
        engine=engine,
    )
    settings = settings or Settings(app_env="test", csrf_key="c" * 40)
    return TestClient(create_app(settings, services=services))


def test_cockpit_requires_session() -> None:
    assert _app().get("/api/cockpit").status_code == 401


def test_cockpit_returns_explicit_unavailable_states() -> None:
    client = _app()
    client.cookies.set("bsadmin_session", "good")

    response = client.get("/api/cockpit")

    assert response.status_code == 200
    body = response.json()
    assert body["financial"]["turnover"]["status"] == "unavailable"
    assert body["financial"]["cash"]["status"] == "unavailable"
    assert body["financial"]["expenses"]["status"] == "unavailable"
    assert body["financial"]["management_result"]["status"] == "unavailable"
    assert body["commercial"]["customers"]["value"] is None
    assert body["marketplace"]["connection"] == "not_configured"
    assert body["infrastructure"]["services"]["status"] == "not_configured"
    assert {provider["name"] for provider in body["providers"]} >= {
        "Clever Cloud",
        "OpenAI compatible",
        "Mistral",
        "Stripe",
        "Brevo",
    }
    assert body["agent"]["level"] == "observer"
    assert body["agent"]["ai_usage"]["gemini"]["calls"] is None
    assert body["agent"]["ai_usage"]["gemini"]["cost_eur"] is None


def test_cockpit_rejects_disabled_admin() -> None:
    admins = FakeAdmins()
    admins.active = False
    client = _app(admins)
    client.cookies.set("bsadmin_session", "good")

    assert client.get("/api/cockpit").status_code == 401


def test_management_result_is_revenue_minus_expenses() -> None:
    assert calculate_management_result(Decimal("1250.40"), Decimal("900.15")) == Decimal("350.25")


def test_cockpit_displays_agent_btp_measured_tokens_without_inventing_costs() -> None:
    settings = Settings(
        app_env="test",
        csrf_key="c" * 40,
        agent_btp_api_url="https://agent.example",
        agent_btp_api_key="shared-secret",
    )
    client = _app(settings=settings)
    client.cookies.set("bsadmin_session", "good")
    commercial = {
        "connection": "connected",
        "components": {},
        "metrics_available": False,
        "errors": [],
        "price_tiers": {},
        "quality": {},
        "sectors": {},
        "departments": {},
        "payments": {},
    }
    usage = {
        "connection": "available",
        "usage_status": "measured",
        "period_days": 30,
        "current_providers": ["gemini", "openai_compatible"],
        "providers": {
            "gemini": {
                "configured": True,
                "model": "gemini-test",
                "usage_status": "measured",
                "calls": 3,
                "total_tokens": 165,
                "cost_eur": None,
                "cost_status": "unavailable",
                "last_call_at": "2026-12-02T10:00:00",
            },
            "openai_compatible": {
                "configured": True,
                "model": "local-test-model",
                "usage_status": "measured",
                "calls": 2,
                "total_tokens": 40,
                "cost_eur": None,
                "cost_status": "unavailable",
                "last_call_at": "2026-12-02T11:00:00",
            },
        },
        "tasks": [],
        "cost_status": "unavailable",
    }

    with patch(
        "app.api.cockpit.fetch_commercial_summary",
        return_value=commercial,
    ), patch(
        "app.api.cockpit.fetch_ai_usage_summary",
        return_value=usage,
    ):
        response = client.get("/api/cockpit")

    assert response.status_code == 200
    body = response.json()
    assert body["agent"]["ai_usage"]["gemini"]["calls"] == 3
    assert body["agent"]["ai_usage"]["gemini"]["tokens"] == 165
    assert body["agent"]["ai_usage"]["gemini"]["cost_eur"] is None
    assert body["agent"]["ai_usage"]["current_providers"] == [
        "gemini",
        "openai_compatible",
    ]
    assert body["agent"]["ai_usage"]["providers"]["openai_compatible"]["calls"] == 2
    assert body["agent"]["ai_usage"]["providers"]["openai_compatible"]["tokens"] == 40
    gemini = next(item for item in body["providers"] if item["name"] == "Gemini")
    assert "165" in gemini["consumption"]
    assert gemini["cost"] == "unavailable"
    compatible = next(
        item for item in body["providers"] if item["name"] == "OpenAI compatible"
    )
    assert "40" in compatible["consumption"]


def test_cockpit_reads_stripe_through_agent_btp_and_keeps_currencies_separate() -> None:
    settings = Settings(
        app_env="test",
        csrf_key="c" * 40,
        agent_btp_api_url="https://agent.example",
        agent_btp_api_key="shared-secret",
    )
    client = _app(settings=settings)
    client.cookies.set("bsadmin_session", "good")
    commercial = {
        "connection": "connected",
        "components": {},
        "metrics_available": False,
        "errors": [],
        "price_tiers": {},
        "quality": {},
        "sectors": {},
        "departments": {},
        "payments": {},
    }
    usage = {
        "connection": "not_configured",
        "providers": {},
        "tasks": [],
        "errors": [],
    }
    stripe_summary = {
        "connection": "configured",
        "balance": {
            "available": [
                {"amount": 1000, "currency": "eur"},
                {"amount": 2000, "currency": "usd"},
            ],
            "pending": [],
        },
        "payments": [
            {"status": "succeeded", "amount": 5000, "currency": "eur"},
            {"status": "succeeded", "amount": 7000, "currency": "usd"},
        ],
        "refunds": [],
        "fees": [],
        "subscriptions": [],
        "invoices": [],
        "errors": [],
    }

    with patch(
        "app.api.cockpit.fetch_stripe",
        return_value=stripe_summary,
    ) as fetch_stripe, patch(
        "app.api.cockpit.fetch_commercial_summary",
        return_value=commercial,
    ), patch(
        "app.api.cockpit.fetch_ai_usage_summary",
        return_value=usage,
    ):
        response = client.get("/api/cockpit")

    assert response.status_code == 200
    body = response.json()
    fetch_stripe.assert_awaited_once_with("https://agent.example", "shared-secret")
    assert body["financial"]["turnover"]["status"] == "currency_unavailable"
    assert body["financial_by_currency"]["EUR"]["turnover"] == 50.0
    assert body["financial_by_currency"]["USD"]["turnover"] == 70.0
    assert body["financial_by_currency"]["USD"]["balance_available"] == 20.0


def test_cockpit_propagates_ai_tasks_and_real_connector_incidents() -> None:
    settings = Settings(
        app_env="test",
        csrf_key="c" * 40,
        agent_btp_api_url="https://agent.example",
        agent_btp_api_key="shared-secret",
    )
    client = _app(settings=settings)
    client.cookies.set("bsadmin_session", "good")
    commercial = {
        "connection": "partial",
        "components": {"marketplace_metrics": {"status": "error", "detail": "HTTP 502"}},
        "metrics_available": False,
        "errors": ["marketplace_metrics: HTTP 502"],
        "price_tiers": {},
        "quality": {},
        "sectors": {},
        "departments": {},
        "payments": {},
    }
    usage = {
        "connection": "available",
        "usage_status": "measured",
        "period_days": 30,
        "current_providers": ["gemini"],
        "providers": {
            "gemini": {
                "configured": True,
                "model": "gemini-test",
                "usage_status": "measured",
                "calls": 4,
                "total_tokens": 210,
                "cost_eur": None,
                "cost_status": "unavailable",
                "last_call_at": "2026-12-03T12:00:00",
            },
        },
        "tasks": [
            {"task": "chantier", "calls": 4, "total_tokens": 210, "usage_status": "measured"},
        ],
        "cost_status": "unavailable",
        "errors": [],
    }

    with patch(
        "app.api.cockpit.fetch_commercial_summary",
        return_value=commercial,
    ), patch(
        "app.api.cockpit.fetch_ai_usage_summary",
        return_value=usage,
    ):
        response = client.get("/api/cockpit")

    assert response.status_code == 200
    body = response.json()
    assert body["agent"]["ai_usage"]["tasks"] == [
        {"task": "chantier", "calls": 4, "total_tokens": 210, "usage_status": "measured"}
    ]
    assert body["infrastructure"]["incidents"] == [
        {"source": "marketplace", "severity": "error", "message": "marketplace_metrics: HTTP 502"}
    ]
    assert any(a["title"] == "Connecteur Agent BTP" for a in body["infrastructure"]["alerts"])


def test_manual_finance_entries_guards_and_creation() -> None:
    session_id = uuid.uuid4()
    csrf = issue_csrf("c" * 40, str(session_id))

    assert _app().get("/api/finance/entries").status_code == 401

    no_db_client = _app(session_id=session_id)
    no_db_client.cookies.set("bsadmin_session", "good")
    listed = no_db_client.get("/api/finance/entries")
    assert listed.status_code == 200
    assert listed.json()["database_configured"] is False

    payload = {
        "category": "expense",
        "provider": "Scaleway",
        "amount": "49.90",
        "currency": "EUR",
        "period": "2026-12",
        "description": "Serveur objet",
    }
    assert no_db_client.post("/api/finance/entries", json=payload).status_code == 403
    assert (
        no_db_client.post(
            "/api/finance/entries",
            json=payload,
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 503
    )

    saved: list[object] = []

    class FakeSession:
        async def __aenter__(self) -> FakeSession:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        def add(self, obj: object) -> None:
            saved.append(obj)

        async def commit(self) -> None:
            return None

        async def refresh(self, obj: object) -> None:
            obj.id = 42

    with patch("app.api.providers.async_sessionmaker", return_value=lambda: FakeSession()):
        db_client = _app(session_id=session_id, engine=object())
        db_client.cookies.set("bsadmin_session", "good")
        created = db_client.post(
            "/api/finance/entries",
            json=payload,
            headers={"X-CSRF-Token": csrf},
        )

    assert created.status_code == 201
    body = created.json()
    assert body["id"] == 42
    assert body["category"] == "expense"
    assert body["provider"] == "Scaleway"
    assert body["amount"] == 49.9
    assert body["status"] == "manual"
    assert body["source"] == "manual:Serveur objet"
    assert len(saved) == 1


def test_updated_admin_pages_use_external_assets_compatible_with_csp() -> None:
    client = _app()
    for page, css_href, js_src in (
        ("/finances.html", "/css/finances.css", "/js/finances.js"),
        ("/agent-ia.html", "/css/agent-ia.css", "/js/agent-ia.js"),
    ):
        resp = client.get(page)
        assert resp.status_code == 200
        html = resp.text
        assert "<script>" not in html
        assert "<style>" not in html
        assert css_href in html
        assert js_src in html
        assert client.get(css_href).status_code == 200
        assert client.get(js_src).status_code == 200
