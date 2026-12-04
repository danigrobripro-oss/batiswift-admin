from __future__ import annotations

import asyncio
from unittest.mock import patch

import httpx

from app.providers.commercial import fetch_commercial_summary


class FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self.payload = payload

    def json(self) -> object:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeClient:
    def __init__(self, responses: dict[str, object]) -> None:
        self.responses = responses
        self.headers = {}

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def get(self, path: str) -> FakeResponse:
        response = self.responses[path]
        if isinstance(response, Exception):
            raise response
        return response


def _result(responses: dict[str, object]) -> tuple[dict, FakeClient]:
    client = FakeClient(responses)
    with patch("app.providers.commercial.httpx.AsyncClient", return_value=client) as factory:
        result = asyncio.run(fetch_commercial_summary("https://agent.example", "secret"))
    assert factory.call_args.kwargs["headers"] == {"X-Admin-Secret": "secret"}
    return result, client


def test_commercial_adapter_reports_unsupported_endpoints_instead_of_connected() -> None:
    result, _ = _result({
        "/api/admin/marketplace/metrics": FakeResponse(404, {}),
        "/api/admin/stats": FakeResponse(404, {}),
        "/api/admin/stripe/subscriptions": FakeResponse(404, {}),
    })

    assert result["connection"] == "not_supported"
    assert all(
        component["status"] == "not_supported"
        for component in result["components"].values()
    )
    assert result["total_leads"] is None
    assert result["metrics_available"] is False


def test_commercial_adapter_reports_partial_connectivity_and_real_metrics() -> None:
    result, _ = _result({
        "/api/admin/marketplace/metrics": FakeResponse(200, {
            "overview": {
                "total_leads": 12,
                "leads_disponibles": 5,
                "leads_vendus": 7,
                "total_sales": 7,
                "total_revenue_eur": 210,
                "needs_human_review": 1,
            },
        }),
        "/api/admin/stats": httpx.ConnectError("connection refused"),
        "/api/admin/stripe/subscriptions": FakeResponse(404, {}),
    })

    assert result["connection"] == "partial"
    assert result["components"]["marketplace_metrics"]["status"] == "available"
    assert result["components"]["platform_stats"]["status"] == "unreachable"
    assert result["total_leads"] == 12
    assert result["errors"] == ["platform_stats: ConnectError"]
    assert result["metrics_available"] is True


def test_commercial_adapter_identifies_authentication_failure() -> None:
    result, _ = _result({
        "/api/admin/marketplace/metrics": FakeResponse(403, {}),
        "/api/admin/stats": FakeResponse(403, {}),
        "/api/admin/stripe/subscriptions": FakeResponse(403, {}),
    })

    assert result["connection"] == "unauthorized"
    assert all(
        component["status"] == "unauthorized"
        for component in result["components"].values()
    )


def test_commercial_adapter_reports_disabled_stripe_as_not_configured() -> None:
    result, _ = _result({
        "/api/admin/marketplace/metrics": FakeResponse(200, {
            "overview": {"total_leads": 0},
        }),
        "/api/admin/stats": FakeResponse(200, {}),
        "/api/admin/stripe/subscriptions": FakeResponse(503, {
            "error": "Stripe n'est pas configuré.",
            "code": "stripe_not_configured",
        }),
    })

    assert result["connection"] == "connected"
    assert result["components"]["subscriptions"] == {
        "status": "not_configured",
        "detail": "Stripe n'est pas configuré.",
    }
    assert result["active_subscriptions"] is None
    assert result["errors"] == []
