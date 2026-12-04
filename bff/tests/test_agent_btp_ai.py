from __future__ import annotations

import asyncio
from unittest.mock import patch

import httpx

from app.providers.agent_btp_ai import fetch_ai_usage_summary


class FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self.payload = payload

    def json(self) -> object:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeClient:
    def __init__(self, response: object) -> None:
        self.response = response
        self.headers = {}
        self.path = None

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def get(self, path: str) -> object:
        self.path = path
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _result(response: object) -> tuple[dict, FakeClient]:
    client = FakeClient(response)
    with patch("app.providers.agent_btp_ai.httpx.AsyncClient", return_value=client) as factory:
        result = asyncio.run(fetch_ai_usage_summary("https://agent.example", "shared-secret"))
    assert factory.call_args.kwargs["headers"] == {"X-Admin-Secret": "shared-secret"}
    assert client.path == "/api/admin/ai/usage"
    return result, client


def test_ai_usage_adapter_preserves_measured_tokens_and_unknown_costs() -> None:
    result, _ = _result(FakeResponse(200, {
        "period_days": 30,
        "current_provider": "gemini",
        "current_providers": ["gemini", "openai_compatible"],
        "providers": {
            "gemini": {
                "configured": True,
                "model": "gemini-test",
                "usage_status": "measured",
                "calls": 3,
                "successful_calls": 3,
                "failed_calls": 0,
                "input_tokens": 120,
                "output_tokens": 45,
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
                "successful_calls": 2,
                "failed_calls": 0,
                "input_tokens": 25,
                "output_tokens": 15,
                "total_tokens": 40,
                "cost_eur": None,
                "cost_status": "unavailable",
                "last_call_at": "2026-12-02T11:00:00",
            },
        },
        "tasks": [{
            "task": "pro_chat",
            "calls": 3,
            "total_tokens": 165,
            "usage_status": "measured",
        }],
        "cost_status": "unavailable",
    }))

    assert result["connection"] == "available"
    assert result["providers"]["gemini"]["total_tokens"] == 165
    assert result["providers"]["gemini"]["cost_eur"] is None
    assert result["providers"]["openai_compatible"]["total_tokens"] == 40
    assert result["current_providers"] == ["gemini", "openai_compatible"]
    assert result["tasks"][0]["task"] == "pro_chat"


def test_ai_usage_adapter_keeps_auth_and_network_failures_explicit() -> None:
    unauthorized, _ = _result(FakeResponse(403, {}))
    unreachable, _ = _result(httpx.ConnectError("connection refused"))
    unconfigured = asyncio.run(fetch_ai_usage_summary("", ""))

    assert unauthorized["connection"] == "unauthorized"
    assert unreachable["connection"] == "unreachable"
    assert unconfigured["connection"] == "not_configured"


def test_ai_usage_adapter_rejects_malformed_provider_metrics() -> None:
    result, _ = _result(FakeResponse(200, {
        "period_days": 30,
        "providers": {"gemini": {"calls": -1}},
        "tasks": [],
    }))

    assert result["connection"] == "invalid_response"
    assert result["providers"] == {}
