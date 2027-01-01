import asyncio
from unittest.mock import patch

from app.providers.stripe import fetch_summary


class FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


class FakeClient:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.headers: dict[str, str] = {}
        self.path: str | None = None

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def get(self, path: str) -> FakeResponse:
        self.path = path
        return self.response


def test_stripe_summary_uses_authenticated_agent_btp_endpoint() -> None:
    payload = {
        "connection": "configured",
        "balance": {"available": [], "pending": []},
        "payments": [{"id": "ch_1", "amount": 1000, "currency": "eur"}],
        "subscriptions": [],
        "invoices": [],
        "refunds": [],
        "fees": [],
        "errors": [],
    }
    client = FakeClient(FakeResponse(200, payload))

    with patch(
        "app.providers.stripe.httpx.AsyncClient",
        return_value=client,
    ) as factory:
        result = asyncio.run(fetch_summary("https://agent.example", "server-key"))

    assert result["connection"] == "configured"
    assert result["payments"] == payload["payments"]
    assert client.path == "/api/admin/stripe/finance"
    assert factory.call_args.kwargs["headers"] == {"X-Admin-Secret": "server-key"}


def test_stripe_summary_fails_closed_when_agent_btp_is_not_configured() -> None:
    with patch("app.providers.stripe.httpx.AsyncClient") as factory:
        result = asyncio.run(fetch_summary("", ""))

    assert result["connection"] == "not_configured"
    assert result["payments"] == []
    factory.assert_not_called()


def test_stripe_summary_reports_authentication_failure() -> None:
    client = FakeClient(FakeResponse(403, {"error": "forbidden"}))
    with patch("app.providers.stripe.httpx.AsyncClient", return_value=client):
        result = asyncio.run(fetch_summary("https://agent.example", "server-key"))

    assert result["connection"] == "error"
    assert result["errors"] == ["Agent BTP Stripe: HTTP 403"]
