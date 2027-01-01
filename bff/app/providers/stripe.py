"""Client en lecture seule des données Stripe centralisées dans Agent BTP."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

STRIPE_FINANCE_PATH = "/api/admin/stripe/finance"


def _empty_summary(connection: str, error: str | None = None) -> dict[str, Any]:
    return {
        "connection": connection,
        "balance": {"available": [], "pending": []},
        "payments": [],
        "subscriptions": [],
        "invoices": [],
        "refunds": [],
        "fees": [],
        "last_sync": None,
        "errors": [error] if error else [],
    }


async def fetch_summary(base_url: str | None, api_key: str | None) -> dict[str, Any]:
    """Fetch Stripe data from the authenticated Agent BTP admin endpoint."""
    base = (base_url or "").strip().rstrip("/")
    key = (api_key or "").strip()
    if not base or not key:
        return _empty_summary("not_configured")

    try:
        async with httpx.AsyncClient(
            base_url=base,
            headers={"X-Admin-Secret": key},
            timeout=20.0,
        ) as client:
            response = await client.get(STRIPE_FINANCE_PATH)
    except httpx.HTTPError as exc:
        return _empty_summary("error", f"Agent BTP Stripe: {type(exc).__name__}")

    try:
        payload = response.json()
    except (TypeError, ValueError):
        return _empty_summary(
            "error",
            f"Agent BTP Stripe: HTTP {response.status_code}, invalid JSON",
        )
    if not isinstance(payload, dict):
        return _empty_summary("error", "Agent BTP Stripe: réponse JSON invalide")

    if response.status_code == 503 and payload.get("connection") == "not_configured":
        return {
            **_empty_summary("not_configured"),
            "errors": payload.get("errors", []),
        }
    if response.status_code != 200:
        return _empty_summary("error", f"Agent BTP Stripe: HTTP {response.status_code}")

    required_lists = ("payments", "subscriptions", "invoices", "refunds", "fees")
    if not all(isinstance(payload.get(name), list) for name in required_lists):
        return _empty_summary("error", "Agent BTP Stripe: structure de réponse inattendue")
    if not isinstance(payload.get("balance"), dict):
        return _empty_summary("error", "Agent BTP Stripe: solde absent")

    result = {
        **_empty_summary(str(payload.get("connection") or "configured")),
        **payload,
        "last_sync": payload.get("last_sync") or datetime.now(UTC).isoformat(),
    }
    return result
