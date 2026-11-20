"""Client Mistral en lecture seule."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

MISTRAL_API = "https://api." + "mistral.ai/v1"


async def fetch_summary(api_key: str, admin_key: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "connection": "configured",
        "admin_connection": "not_configured" if not admin_key else "configured",
        "models": [],
        "admin_usage": None,
        "spend_limit": None,
        "rate_limit": None,
        "admin_errors": [],
        "errors": [],
        "last_sync": datetime.now(UTC).isoformat(),
    }
    # standard
    async with httpx.AsyncClient(base_url=MISTRAL_API, timeout=20.0) as client:
        client.headers["Authorization"] = f"Bearer {api_key}"
        try:
            r = await client.get("/models")
            r.raise_for_status()
            data = r.json()
            models = data.get("data", []) if isinstance(data, dict) else []
            result["models"] = [
                {
                    "id": m.get("id"),
                    "owned_by": m.get("owned_by"),
                    "max_context_length": m.get("max_context_length"),
                }
                for m in models
                if isinstance(m, dict)
            ]
        except httpx.HTTPError as exc:
            result["errors"].append(f"models: {type(exc).__name__}")
            result["connection"] = "error"

    # admin (optional)
    if admin_key:
        now = datetime.now(UTC)
        async with httpx.AsyncClient(base_url=MISTRAL_API, timeout=20.0) as client:
            client.headers["x-api-key"] = admin_key
            # usage
            try:
                r = await client.get(
                    "/admin/usage", params={"month": now.month, "year": now.year}
                )
                r.raise_for_status()
                result["admin_usage"] = r.json()
            except httpx.HTTPError as exc:
                result["admin_errors"].append(f"usage: {type(exc).__name__}")
                result["admin_connection"] = "error"
            # spend limit
            try:
                r = await client.get("/admin/spend-limit")
                r.raise_for_status()
                result["spend_limit"] = r.json()
            except httpx.HTTPError as exc:
                result["admin_errors"].append(f"spend_limit: {type(exc).__name__}")
            # rate limit
            try:
                r = await client.get("/admin/rate-limit")
                r.raise_for_status()
                result["rate_limit"] = r.json()
            except httpx.HTTPError as exc:
                result["admin_errors"].append(f"rate_limit: {type(exc).__name__}")
        if (
            result["admin_errors"]
            and result["admin_usage"] is None
            and result["spend_limit"] is None
            and result["rate_limit"] is None
        ):
            result["admin_connection"] = "error"
        elif result["admin_errors"]:
            result["admin_connection"] = "partial"
    return result