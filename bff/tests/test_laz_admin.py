import httpx
import pytest
from pydantic import SecretStr
from test_api_me import _app

from app.api.laz_admin import _company_segment, _membership_segment
from app.auth.tokens import issue_csrf, issue_reauth_token
from app.errors import AppError
from app.providers.laz import fetch_laz_metadata, patch_laz_access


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


def test_laz_admin_rejects_unsafe_membership_segments():
    assert _membership_segment("mbr_123") == "mbr_123"
    for value in ("..", "../access", "mbr/1", "mbr 1", "x" * 65):
        with pytest.raises(AppError) as exc:
            _membership_segment(value)
        assert exc.value.status_code == 400


class _CapturingAudit:
    def __init__(self) -> None:
        self.entries: list = []

    async def record(self, entry) -> str:
        self.entries.append(entry)
        return "hmac"


def _authed_client(roles: tuple[str, ...] = ("admin",)):
    client, sessions = _app(roles)
    client.cookies.set("bsadmin_session", "good-token")
    csrf = issue_csrf("c" * 40, str(sessions.context.session.id))
    reauth = issue_reauth_token("c" * 40, str(sessions.context.session.admin_user_id))
    return client, sessions, {"X-CSRF-Token": csrf, "X-Reauth-Token": reauth}


_PATCH_URL = "/api/admin/laz/companies/cmp_1/access/mbr_1"


def test_laz_patch_requires_authentication():
    client, _ = _app()
    response = client.patch(_PATCH_URL, json={"role": "manager"})
    assert response.status_code == 401


def test_laz_patch_admin_read_role_is_forbidden():
    client, _, headers = _authed_client(("admin_read",))
    response = client.patch(
        _PATCH_URL,
        json={"role": "manager"},
        headers={**headers, "X-Admin-Confirm": "confirm"},
    )
    assert response.status_code == 403


def test_laz_patch_requires_csrf_token():
    client, _, _ = _authed_client()
    response = client.patch(
        _PATCH_URL, json={"role": "manager"}, headers={"X-Admin-Confirm": "confirm"}
    )
    assert response.status_code == 403


def test_laz_patch_requires_recent_reauthentication():
    client, _, headers = _authed_client()
    headers.pop("X-Reauth-Token")
    response = client.patch(
        _PATCH_URL,
        json={"role": "manager"},
        headers={**headers, "X-Admin-Confirm": "confirm"},
    )
    assert response.status_code == 403


def test_laz_patch_requires_confirmation_header_and_journals_denied():
    client, _, headers = _authed_client()
    audit = _CapturingAudit()
    client.app.state.services.audit = audit
    response = client.patch(_PATCH_URL, json={"role": "manager"}, headers=headers)
    assert response.status_code == 400
    assert audit.entries[-1].action == "laz.access.update"
    assert audit.entries[-1].result == "denied"
    assert audit.entries[-1].target_id == "mbr_1"


def test_laz_patch_refuses_unauthorized_roles_and_empty_body(monkeypatch):
    client, _, headers = _authed_client()
    audit = _CapturingAudit()
    client.app.state.services.audit = audit
    calls = []

    async def fake_patch(*args, **kwargs):
        calls.append(args)
        return {}

    monkeypatch.setattr("app.api.laz_admin.patch_laz_access", fake_patch)
    for payload in ({"role": "owner"}, {"role": "superadmin"}, {}):
        response = client.patch(
            _PATCH_URL, json=payload, headers={**headers, "X-Admin-Confirm": "confirm"}
        )
        assert response.status_code == 400, payload
    # Le proxy Laz n'a jamais été appelé et chaque refus est journalisé.
    assert calls == []
    assert [entry.result for entry in audit.entries] == ["denied", "denied", "denied"]


def test_laz_patch_success_proxies_mutation_and_journals(monkeypatch):
    client, _, headers = _authed_client()
    client.app.state.settings.laz_api_url = "https://laz.example.test"
    client.app.state.settings.laz_admin_api_key = SecretStr("test-key")
    audit = _CapturingAudit()
    client.app.state.services.audit = audit
    calls = {}

    async def fake_patch(base_url, api_key, company_id, membership_id, payload, *, request_id=None):
        calls.update(
            base_url=base_url,
            api_key=api_key,
            company_id=company_id,
            membership_id=membership_id,
            payload=payload,
        )
        return {
            "company_id": company_id,
            "membership_id": membership_id,
            "user_id": "usr_1",
            "role": "manager",
            "is_active": True,
        }

    monkeypatch.setattr("app.api.laz_admin.patch_laz_access", fake_patch)
    response = client.patch(
        _PATCH_URL,
        json={"role": "manager"},
        headers={**headers, "X-Admin-Confirm": "confirm"},
    )
    assert response.status_code == 200, response.text
    assert calls["base_url"] == "https://laz.example.test"
    assert calls["api_key"] == "test-key"
    assert calls["company_id"] == "cmp_1"
    assert calls["membership_id"] == "mbr_1"
    assert calls["payload"] == {"role": "manager"}
    assert response.json()["role"] == "manager"
    assert audit.entries[-1].result == "success"
    assert audit.entries[-1].target_type == "laz_membership"
    assert audit.entries[-1].target_id == "mbr_1"


def test_laz_patch_upstream_refusal_is_journaled(monkeypatch):
    client, _, headers = _authed_client()
    client.app.state.settings.laz_api_url = "https://laz.example.test"
    client.app.state.settings.laz_admin_api_key = SecretStr("test-key")
    audit = _CapturingAudit()
    client.app.state.services.audit = audit

    async def fake_patch(*args, **kwargs):
        raise AppError("Conflit Laz : mutation refusée.", status_code=409)

    monkeypatch.setattr("app.api.laz_admin.patch_laz_access", fake_patch)
    response = client.patch(
        _PATCH_URL,
        json={"is_active": False},
        headers={**headers, "X-Admin-Confirm": "confirm"},
    )
    assert response.status_code == 409
    assert audit.entries[-1].result == "denied"


@pytest.mark.asyncio
async def test_laz_patch_adapter_whitelists_fields_and_sends_confirmation(monkeypatch):
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PATCH"
        assert request.url.path == "/api/v1/admin/ecosystem/companies/cmp_1/access/mbr_1"
        assert request.headers["X-Admin-Key"] == "test-key"
        assert request.headers["X-Admin-Confirm"] == "confirm"
        return httpx.Response(
            200,
            json={
                "company_id": "cmp_1",
                "membership_id": "mbr_1",
                "user_id": "usr_1",
                "role": "manager",
                "is_active": True,
                "email": "private@example.com",
            },
        )

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    result = await patch_laz_access(
        "https://laz.example.test", "test-key", "cmp_1", "mbr_1", {"role": "manager"}
    )
    assert result == {
        "company_id": "cmp_1",
        "membership_id": "mbr_1",
        "user_id": "usr_1",
        "role": "manager",
        "is_active": True,
    }
    assert "email" not in result


@pytest.mark.asyncio
async def test_laz_patch_adapter_refuses_foreign_fields(monkeypatch):
    with pytest.raises(AppError) as exc:
        await patch_laz_access(
            "https://laz.example.test", "test-key", "cmp_1", "mbr_1", {"entitlements": {}}
        )
    assert exc.value.status_code == 400
