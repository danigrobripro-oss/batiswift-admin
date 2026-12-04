"""Connecteur lecture seule vers Agent BTP et diagnostic de ses endpoints."""

from __future__ import annotations

from typing import Any

import httpx

_ENDPOINTS = {
    "marketplace_metrics": "/api/admin/marketplace/metrics",
    "platform_stats": "/api/admin/stats",
    "subscriptions": "/api/admin/stripe/subscriptions",
}


def _record_component(
    result: dict[str, Any],
    component: str,
    status: str,
    detail: str | None = None,
) -> None:
    result["components"][component] = {"status": status, "detail": detail}
    if detail and status not in {"not_supported", "not_configured"}:
        result["errors"].append(f"{component}: {detail}")


async def _get_json(
    client: httpx.AsyncClient,
    component: str,
    expected_type: type,
    result: dict[str, Any],
) -> Any | None:
    try:
        response = await client.get(_ENDPOINTS[component])
    except httpx.TimeoutException:
        _record_component(result, component, "timeout", "timeout")
        return None
    except httpx.NetworkError as exc:
        _record_component(result, component, "unreachable", type(exc).__name__)
        return None
    except httpx.HTTPError as exc:
        _record_component(result, component, "error", type(exc).__name__)
        return None

    if response.status_code == 404:
        _record_component(result, component, "not_supported", "HTTP 404")
        return None
    if response.status_code in {401, 403}:
        _record_component(result, component, "unauthorized", f"HTTP {response.status_code}")
        return None
    if response.status_code == 503 and component == "subscriptions":
        try:
            data = response.json()
        except (TypeError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("code") == "stripe_not_configured":
            _record_component(result, component, "not_configured", "Stripe n'est pas configuré.")
            return None
    if response.status_code != 200:
        _record_component(result, component, "error", f"HTTP {response.status_code}")
        return None

    try:
        data = response.json()
    except (TypeError, ValueError):
        _record_component(result, component, "invalid_response", "invalid JSON")
        return None
    if not isinstance(data, expected_type):
        _record_component(result, component, "invalid_response", "unexpected JSON shape")
        return None

    result["components"][component] = {"status": "available", "detail": None}
    return data


def _connection_status(components: dict[str, dict[str, str | None]]) -> str:
    statuses = [item["status"] for item in components.values()]
    if "available" in statuses:
        if any(
            status in {"error", "timeout", "unreachable", "invalid_response", "unauthorized"}
            for status in statuses
        ):
            return "partial"
        return "connected"
    if "unauthorized" in statuses:
        return "unauthorized"
    if any(
        status in {"error", "timeout", "unreachable", "invalid_response"}
        for status in statuses
    ):
        return "error"
    if statuses and all(status == "not_supported" for status in statuses):
        return "not_supported"
    return "unknown"


async def fetch_commercial_summary(base_url: str, api_key: str) -> dict[str, Any]:
    """Récupère les métriques commerciales et expose le statut de chaque endpoint."""
    result: dict[str, Any] = {
        "connection": "unknown",
        "customers": None,
        "artisans": None,
        "work_requests": None,
        "leads_available": None,
        "leads_sold": None,
        "leads_archived": None,
        "active_subscriptions": None,
        "total_leads": None,
        "metrics_available": False,
        "total_sales": None,
        "marketplace_revenue": None,
        "needs_human_review": None,
        "quality_average": None,
        "quality": {
            "average_score": 0.0,
            "elevee": 0,
            "moyenne": 0,
            "faible": 0,
        },
        "price_tiers": {
            "depannage": {
                "label": "Dépannage & petite réparation",
                "price_eur": 5,
                "total_leads": 0,
                "sales_count": 0,
                "revenue_eur": 0,
            },
            "intermediaire": {
                "label": "Intervention intermédiaire",
                "price_eur": 10,
                "total_leads": 0,
                "sales_count": 0,
                "revenue_eur": 0,
            },
            "projet_moyen": {
                "label": "Projet moyen / lot unique",
                "price_eur": 30,
                "total_leads": 0,
                "sales_count": 0,
                "revenue_eur": 0,
            },
            "gros_projet": {
                "label": "Gros projet / rénovation complète",
                "price_eur": 50,
                "total_leads": 0,
                "sales_count": 0,
                "revenue_eur": 0,
            },
            "construction_complete": {
                "label": "Construction complète qualifiée",
                "price_eur": 100,
                "total_leads": 0,
                "sales_count": 0,
                "revenue_eur": 0,
            },
        },
        "sectors": {},
        "departments": {},
        "payments": {
            "total_attempts": 0,
            "succeeded": 0,
            "failed": 0,
            "refunded": 0,
            "canceled": 0,
        },
        "components": {
            component: {"status": "unknown", "detail": None}
            for component in _ENDPOINTS
        },
        "errors": [],
    }

    if not base_url.strip() or not api_key.strip():
        result["connection"] = "not_configured"
        for component in result["components"]:
            _record_component(result, component, "not_configured")
        return result

    headers = {"X-Admin-Secret": api_key.strip()}
    try:
        client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=10.0,
        )
    except httpx.InvalidURL:
        for component in result["components"]:
            _record_component(result, component, "error", "invalid base URL")
        result["connection"] = "error"
        return result

    async with client:
        metrics = await _get_json(client, "marketplace_metrics", dict, result)
        if metrics is not None:
            overview = metrics.get("overview")
            if not isinstance(overview, dict):
                _record_component(
                    result,
                    "marketplace_metrics",
                    "invalid_response",
                    "missing overview",
                )
            else:
                result["metrics_available"] = True
                result["total_leads"] = overview.get("total_leads")
                result["leads_available"] = overview.get("leads_disponibles")
                result["leads_sold"] = overview.get("leads_vendus")
                result["leads_archived"] = overview.get("leads_archives")
                result["total_sales"] = overview.get("total_sales")
                result["marketplace_revenue"] = overview.get("total_revenue_eur")
                result["needs_human_review"] = overview.get("needs_human_review")

                quality = metrics.get("quality")
                if isinstance(quality, dict):
                    result["quality"] = quality
                    result["quality_average"] = quality.get("average_score")
                for key in ("price_tiers", "sectors", "departments", "payments"):
                    if isinstance(metrics.get(key), dict):
                        result[key] = metrics[key]

        stats = await _get_json(client, "platform_stats", dict, result)
        if stats is not None:
            result["artisans"] = stats.get("total_artisans")
            if result["total_leads"] is None:
                result["total_leads"] = stats.get("total_leads")
            if result["leads_available"] is None:
                result["leads_available"] = stats.get("leads_disponibles")
            if result["leads_sold"] is None:
                result["leads_sold"] = stats.get("leads_vendus")

        subscriptions = await _get_json(client, "subscriptions", list, result)
        if subscriptions is not None:
            result["active_subscriptions"] = sum(
                1
                for item in subscriptions
                if isinstance(item, dict) and item.get("status") == "active"
            )

    result["connection"] = _connection_status(result["components"])
    return result
