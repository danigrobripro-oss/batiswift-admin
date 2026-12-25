import httpx
import pytest
from pydantic import SecretStr
from test_api_me import _app

from app.api.laz_admin import _company_segment
from app.errors import AppError
from app.providers.laz import fetch_laz_metadata


@pytest.mark.asyncio
async def test_laz_adapter_whitelists_metadata_fields(monkeypatch):
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Admin-Key"] == "test-key"
        return httpx.Response(
            200,
            json=[
                {
                    "id": "cmp_1",
                    "name": "Entreprise test",
                    "email": "private@example.com",
                    "subscription_plan": "Laz Essentiel",
                }
            ],
        )

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    result = await fetch_laz_metadata(
        "https://laz.example.test",
        "test-key",
        "/companies",
        kind="companies",
    )
    assert result == [
        {"id": "cmp_1", "name": "Entreprise test", "subscription_plan": "Laz Essentiel"}
    ]
    assert "email" not in result[0]


def test_laz_admin_routes_allow_read_role_and_filter_upstream(monkeypatch):
    client, _ = _app(("admin_read",))
    client.cookies.set("bsadmin_session", "good-token")
    client.app.state.settings.laz_api_url = "https://laz.example.test"
    client.app.state.settings.laz_admin_api_key = SecretStr("test-key")

    async def fake_fetch(base_url, api_key, path, *, kind, request_id=None):
        assert path == "/companies"
        return [{"id": "cmp_1", "name": "Entreprise test"}]

    monkeypatch.setattr("app.api.laz_admin.fetch_laz_metadata", fake_fetch)
    response = client.get("/api/admin/laz/companies")
    assert response.status_code == 200, response.text
    assert response.json() == [{"id": "cmp_1", "name": "Entreprise test"}]


def test_laz_admin_routes_reject_unauthorized_role():
    client, _ = _app(("admin_finance",))
    client.cookies.set("bsadmin_session", "good-token")
    response = client.get("/api/admin/laz/companies")
    assert response.status_code == 403


def test_laz_admin_rejects_unsafe_company_segments():
    assert _company_segment("cmp_123") == "cmp_123"
    for value in ("..", "../companies", "cmp/1", "cmp 1", "x" * 65):
        with pytest.raises(AppError) as exc:
            _company_segment(value)
        assert exc.value.status_code == 400
