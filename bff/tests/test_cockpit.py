"""Tests du cockpit administratif."""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.cockpit import calculate_management_result
from app.config import Settings
from app.main import create_app


class FakeSessions:
    async def resolve(self, raw: str) -> object | None:
        session = SimpleNamespace(admin_user_id=uuid.uuid4(), id=uuid.uuid4())
        return SimpleNamespace(session=session) if raw == "good" else None


class FakeAdmins:
    def __init__(self) -> None:
        self.active = True

    async def get_by_id(self, user_id: uuid.UUID) -> dict:
        return {
            "id": user_id,
            "status": "active" if self.active else "disabled",
        }


def _app(admins: FakeAdmins | None = None) -> TestClient:
    services = SimpleNamespace(
        sessions=FakeSessions(),
        admins=admins or FakeAdmins(),
        attempts=None,
        oidc=None,
        audit=None,
    )
    settings = Settings(app_env="test", csrf_key="c" * 40)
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
    assert body["commercial"]["customers"]["value"] is None
    assert {provider["name"] for provider in body["providers"]} == {
        "Clever Cloud",
        "Mistral",
        "Stripe",
        "Brevo",
    }
    assert body["agent"]["level"] == "observer"


def test_cockpit_rejects_disabled_admin() -> None:
    admins = FakeAdmins()
    admins.active = False
    client = _app(admins)
    client.cookies.set("bsadmin_session", "good")

    assert client.get("/api/cockpit").status_code == 401


def test_management_result_is_revenue_minus_expenses() -> None:
    assert calculate_management_result(Decimal("1250.40"), Decimal("900.15")) == Decimal("350.25")
