"""Connecteur lecture seule vers Agent BTP."""

from __future__ import annotations

from typing import Any

import httpx


async def fetch_commercial_summary(base_url: str, api_key: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {api_key}"}
    result: dict[str, Any] = {
        "connection": "configured",
        "customers": None,
        "artisans": None,
        "work_requests": None,
        "leads_available": None,
        "leads_sold": None,
        "active_subscriptions": None,
        "errors": [],
    }
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=15.0) as client:
        endpoints = {
            "customers": "/api/admin/metrics/customers",
            "artisans": "/api/admin/metrics/artisans",
            "work_requests": "/api/admin/metrics/work-requests",
            "leads_available": "/api/admin/metrics/leads-available",
            "leads_sold": "/api/admin/metrics/leads-sold",
            "active_subscriptions": "/api/admin/metrics/subscriptions",
        }
        for key, path in endpoints.items():
            try:
                resp = await client.get(path)
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, dict) and "value" in data:
                    result[key] = data["value"]
                elif isinstance(data, (int, float)):
                    result[key] = data
            except httpx.HTTPError as exc:
                result["errors"].append(f"{key}: {type(exc).__name__}")
    if result["errors"] and all(
        result[k] is None for k in ("customers", "artisans", "work_requests")
    ):
        result["connection"] = "error"
    return result
