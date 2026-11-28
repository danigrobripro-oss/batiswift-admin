"""Connecteur lecture seule vers Agent BTP et observabilité du Marketplace BâtiSwift."""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger("batiswift.bff.commercial")


async def fetch_commercial_summary(base_url: str, api_key: str) -> dict[str, Any]:
    """Récupère les métriques réelles du backend commercial agent-btp."""
    headers = {
        "X-Admin-Secret": api_key,
        "Authorization": f"Bearer {api_key}",
    }
    result: dict[str, Any] = {
        "connection": "configured",
        "customers": None,
        "artisans": None,
        "work_requests": None,
        "leads_available": None,
        "leads_sold": None,
        "leads_archived": None,
        "active_subscriptions": None,
        "total_leads": None,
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
            "depannage": {"label": "Dépannage & petite réparation", "price_eur": 5, "total_leads": 0, "sales_count": 0, "revenue_eur": 0},
            "intermediaire": {"label": "Intervention intermédiaire", "price_eur": 10, "total_leads": 0, "sales_count": 0, "revenue_eur": 0},
            "projet_moyen": {"label": "Projet moyen / lot unique", "price_eur": 30, "total_leads": 0, "sales_count": 0, "revenue_eur": 0},
            "gros_projet": {"label": "Gros projet / rénovation complète", "price_eur": 50, "total_leads": 0, "sales_count": 0, "revenue_eur": 0},
            "construction_complete": {"label": "Construction complète qualifiée", "price_eur": 100, "total_leads": 0, "sales_count": 0, "revenue_eur": 0},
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
        "errors": [],
    }

    clean_base = base_url.rstrip("/")
    async with httpx.AsyncClient(base_url=clean_base, headers=headers, timeout=10.0) as client:
        # 1. Endpoint enrichi du marketplace BâtiSwift
        try:
            resp = await client.get("/api/admin/marketplace/metrics")
            if resp.status_code == 200:
                data = resp.json()
                overview = data.get("overview", {})
                result["total_leads"] = overview.get("total_leads")
                result["leads_available"] = overview.get("leads_disponibles")
                result["leads_sold"] = overview.get("leads_vendus")
                result["leads_archived"] = overview.get("leads_archives")
                result["total_sales"] = overview.get("total_sales")
                result["marketplace_revenue"] = overview.get("total_revenue_eur")
                result["needs_human_review"] = overview.get("needs_human_review")

                if "quality" in data:
                    result["quality"] = data["quality"]
                    result["quality_average"] = data["quality"].get("average_score")
                if "price_tiers" in data:
                    result["price_tiers"] = data["price_tiers"]
                if "sectors" in data:
                    result["sectors"] = data["sectors"]
                if "departments" in data:
                    result["departments"] = data["departments"]
                if "payments" in data:
                    result["payments"] = data["payments"]
            elif resp.status_code != 404:
                result["errors"].append(f"marketplace/metrics: HTTP {resp.status_code}")
        except Exception as exc:
            result["errors"].append(f"marketplace/metrics: {type(exc).__name__}")

        # 2. Endpoint des statistiques globales de la plateforme
        try:
            resp = await client.get("/api/admin/stats")
            if resp.status_code == 200:
                data = resp.json()
                result["artisans"] = data.get("total_artisans")
                if result["total_leads"] is None:
                    result["total_leads"] = data.get("total_leads")
                if result["leads_available"] is None:
                    result["leads_available"] = data.get("leads_disponibles")
                if result["leads_sold"] is None:
                    result["leads_sold"] = data.get("leads_vendus")
            elif resp.status_code != 404:
                result["errors"].append(f"stats: HTTP {resp.status_code}")
        except Exception as exc:
            result["errors"].append(f"stats: {type(exc).__name__}")

        # 3. Récupération des abonnements via le proxy Stripe d'agent-btp si nécessaire
        try:
            resp = await client.get("/api/admin/stripe/subscriptions")
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    result["active_subscriptions"] = sum(
                        1 for s in data if s.get("status") == "active"
                    )
        except Exception:
            pass

    if result["total_leads"] is not None or result["artisans"] is not None:
        result["connection"] = "configured"
    elif result["errors"]:
        result["connection"] = "error"
    else:
        result["connection"] = "configured"

    return result
