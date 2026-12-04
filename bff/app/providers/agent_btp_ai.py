"""Read-only adapter for measured Agent BTP AI usage."""

from __future__ import annotations

import math
from typing import Any

import httpx

_ENDPOINT = "/api/admin/ai/usage"


def _unavailable(connection: str, detail: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "connection": connection,
        "usage_status": "unavailable",
        "period_days": None,
        "providers": {},
        "tasks": [],
        "errors": [],
    }
    if detail:
        result["errors"].append(detail)
    return result


def _valid_summary(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    providers = data.get("providers")
    tasks = data.get("tasks")
    current_provider = data.get("current_provider")
    current_providers = data.get("current_providers")
    if (
        not isinstance(data.get("period_days"), int)
        or isinstance(data["period_days"], bool)
        or data["period_days"] < 1
        or not isinstance(providers, dict)
        or len(providers) > 10
        or not isinstance(tasks, list)
        or len(tasks) > 20
        or (
            current_provider is not None
            and (not isinstance(current_provider, str) or len(current_provider) > 40)
        )
        or (
            current_providers is not None
            and (
                not isinstance(current_providers, list)
                or not 1 <= len(current_providers) <= 5
                or any(
                    not isinstance(name, str) or len(name) > 40
                    for name in current_providers
                )
            )
        )
    ):
        return False
    for name, provider in providers.items():
        if (
            not isinstance(name, str)
            or len(name) > 40
            or not isinstance(provider, dict)
            or not isinstance(provider.get("configured"), bool)
            or provider.get("usage_status") not in {"measured", "partial", "unavailable"}
            or not isinstance(provider.get("calls"), int)
            or isinstance(provider["calls"], bool)
            or provider["calls"] < 0
        ):
            return False
        for field in ("input_tokens", "output_tokens", "total_tokens"):
            value = provider.get(field)
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool) or value < 0
            ):
                return False
        model = provider.get("model")
        if model is not None and (not isinstance(model, str) or len(model) > 120):
            return False
        last_call_at = provider.get("last_call_at")
        if last_call_at is not None and (
            not isinstance(last_call_at, str) or len(last_call_at) > 40
        ):
            return False
        cost = provider.get("cost_eur")
        if cost is not None and (
            not isinstance(cost, (int, float))
            or isinstance(cost, bool)
            or not math.isfinite(cost)
            or cost < 0
        ):
            return False
    for task in tasks:
        if (
            not isinstance(task, dict)
            or not isinstance(task.get("task"), str)
            or len(task["task"]) > 120
            or not isinstance(task.get("calls"), int)
            or isinstance(task["calls"], bool)
            or task["calls"] < 0
        ):
            return False
        total_tokens = task.get("total_tokens")
        if total_tokens is not None and (
            not isinstance(total_tokens, int)
            or isinstance(total_tokens, bool)
            or total_tokens < 0
        ):
            return False
    return True


async def fetch_ai_usage_summary(base_url: str, api_key: str) -> dict[str, Any]:
    """Fetches measured token usage; never infers cost from an unknown price list."""
    if not base_url.strip() or not api_key.strip():
        return _unavailable("not_configured")

    try:
        async with httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-Admin-Secret": api_key.strip()},
            timeout=10.0,
        ) as client:
            response = await client.get(_ENDPOINT)
    except httpx.TimeoutException:
        return _unavailable("timeout", "AI usage request timed out")
    except httpx.NetworkError as exc:
        return _unavailable("unreachable", type(exc).__name__)
    except httpx.HTTPError as exc:
        return _unavailable("error", type(exc).__name__)

    if response.status_code == 404:
        return _unavailable("not_supported", "HTTP 404")
    if response.status_code in {401, 403}:
        return _unavailable("unauthorized", f"HTTP {response.status_code}")
    if response.status_code != 200:
        return _unavailable("error", f"HTTP {response.status_code}")

    try:
        data = response.json()
    except (TypeError, ValueError):
        return _unavailable("invalid_response", "invalid JSON")
    if not _valid_summary(data):
        return _unavailable("invalid_response", "unexpected JSON shape")

    normalized_providers = {}
    for name, provider in data["providers"].items():
        normalized_providers[name] = {
            "configured": provider["configured"],
            "model": provider.get("model"),
            "usage_status": provider["usage_status"],
            "calls": provider["calls"],
            "successful_calls": provider.get("successful_calls"),
            "failed_calls": provider.get("failed_calls"),
            "input_tokens": provider.get("input_tokens"),
            "output_tokens": provider.get("output_tokens"),
            "total_tokens": provider.get("total_tokens"),
            "cost_eur": provider.get("cost_eur"),
            "cost_status": (
                provider.get("cost_status")
                if provider.get("cost_status") in {"measured", "partial", "unavailable"}
                else "unavailable"
            ),
            "last_call_at": provider.get("last_call_at"),
        }
    normalized_tasks = [
        {
            "task": task["task"],
            "calls": task["calls"],
            "total_tokens": task.get("total_tokens"),
            "usage_status": (
                task.get("usage_status")
                if task.get("usage_status") in {"measured", "partial", "unavailable"}
                else "unavailable"
            ),
        }
        for task in data["tasks"]
    ]
    selected_providers = data.get("current_providers")
    if selected_providers is None:
        selected_providers = [data["current_provider"]] if data.get("current_provider") else []
    return {
        "connection": "available",
        "usage_status": "measured",
        "period_days": data["period_days"],
        "current_provider": data.get("current_provider"),
        "current_providers": selected_providers,
        "providers": normalized_providers,
        "tasks": normalized_tasks,
        "cost_status": (
            data.get("cost_status")
            if data.get("cost_status") in {"measured", "partial", "unavailable"}
            else "unavailable"
        ),
        "errors": [],
    }
