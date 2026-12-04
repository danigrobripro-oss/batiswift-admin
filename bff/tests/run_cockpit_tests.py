"""Validation autonome et déterministe du cockpit BâtiSwift Admin et de l'adaptateur commercial."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from unittest.mock import patch

import httpx

from app.api.cockpit import calculate_management_result
from app.providers.commercial import fetch_commercial_summary


class FakeResp:
    def __init__(self, data, status=200):
        self.data = data
        self.status_code = status

    def json(self):
        return self.data


class FakeClient:
    def __init__(self, responses):
        self.responses = responses

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, path):
        response = self.responses[path]
        if isinstance(response, Exception):
            raise response
        return response


def test_calculate_management_result():
    res = calculate_management_result(Decimal("1250.40"), Decimal("900.15"))
    assert res == Decimal("350.25"), f"Expected 350.25, got {res}"
    print("  [OK] calculate_management_result: 1250.40 - 900.15 = 350.25")


def test_commercial_adapter_success():
    mock_metrics = {
        "status": "ok",
        "overview": {
            "total_leads": 120,
            "leads_disponibles": 45,
            "leads_vendus": 75,
            "leads_archives": 0,
            "total_sales": 75,
            "total_revenue_eur": 2450.0,
            "needs_human_review": 3,
        },
        "quality": {
            "average_score": 78.5,
            "elevee": 60,
            "moyenne": 45,
            "faible": 15,
        },
        "price_tiers": {
            "depannage": {
                "label": "Dépannage",
                "price_eur": 5,
                "total_leads": 20,
                "sales_count": 18,
                "revenue_eur": 90.0,
            },
            "intermediaire": {
                "label": "Intermédiaire",
                "price_eur": 10,
                "total_leads": 35,
                "sales_count": 25,
                "revenue_eur": 250.0,
            },
            "projet_moyen": {
                "label": "Projet moyen",
                "price_eur": 30,
                "total_leads": 40,
                "sales_count": 20,
                "revenue_eur": 600.0,
            },
            "gros_projet": {
                "label": "Gros projet",
                "price_eur": 50,
                "total_leads": 15,
                "sales_count": 8,
                "revenue_eur": 400.0,
            },
            "construction_complete": {
                "label": "Construction",
                "price_eur": 100,
                "total_leads": 10,
                "sales_count": 4,
                "revenue_eur": 400.0,
            },
        },
        "sectors": {"btp": 100, "energie": 15, "industrie": 5},
        "departments": {"75": 40, "69": 25, "13": 20},
        "payments": {
            "total_attempts": 80,
            "succeeded": 75,
            "failed": 3,
            "refunded": 2,
            "canceled": 0,
        },
    }

    async def run():
        fake_client = FakeClient({
            "/api/admin/marketplace/metrics": FakeResp(mock_metrics),
            "/api/admin/stats": FakeResp({
                "total_artisans": 52,
                "total_leads": 120,
                "leads_disponibles": 45,
                "leads_vendus": 75,
            }),
            "/api/admin/stripe/subscriptions": FakeResp([
                {"status": "active"},
                {"status": "active"},
            ]),
        })
        with patch(
            "app.providers.commercial.httpx.AsyncClient",
            return_value=fake_client,
        ) as client_factory:
            res = await fetch_commercial_summary("http://localhost:8000", "test-secret")

            assert client_factory.call_args.kwargs["headers"] == {
                "X-Admin-Secret": "test-secret"
            }
            assert res["connection"] == "connected"
            assert all(
                component["status"] == "available"
                for component in res["components"].values()
            )
            assert res["total_leads"] == 120
            assert res["leads_available"] == 45
            assert res["leads_sold"] == 75
            assert res["total_sales"] == 75
            assert res["marketplace_revenue"] == 2450.0
            assert res["needs_human_review"] == 3
            assert res["quality_average"] == 78.5
            assert res["artisans"] == 52
            assert res["active_subscriptions"] == 2
            assert len(res["price_tiers"]) == 5
            assert res["payments"]["failed"] == 3

    asyncio.run(run())
    print("  [OK] commercial_adapter_success: Métriques consolidées du marketplace validées")


def test_commercial_adapter_graceful_fallback():
    async def run():
        failure = httpx.ConnectError("Connexion réseau refusée")
        fake_client = FakeClient({
            "/api/admin/marketplace/metrics": failure,
            "/api/admin/stats": failure,
            "/api/admin/stripe/subscriptions": failure,
        })
        with patch(
            "app.providers.commercial.httpx.AsyncClient",
            return_value=fake_client,
        ):
            res = await fetch_commercial_summary("http://invalid-url:9999", "secret")
            assert res["connection"] == "error"
            assert len(res["errors"]) > 0
            assert res["components"]["marketplace_metrics"]["status"] == "unreachable"
            assert res["total_leads"] is None

    asyncio.run(run())
    print("  [OK] commercial_adapter_graceful_fallback: Tolérance aux pannes réseau validée")


def main():
    print("\n" + "=" * 65)
    print("  VALIDATION COCKPIT & MARKETPLACE — BÂTISWIFT ADMIN")
    print("=" * 65 + "\n")
    test_calculate_management_result()
    test_commercial_adapter_success()
    test_commercial_adapter_graceful_fallback()
    print("\n" + "-" * 65)
    print("  RÉSULTAT : 3/3 tests cockpit validés avec succès.")
    print("-" * 65 + "\n")


if __name__ == "__main__":
    main()
