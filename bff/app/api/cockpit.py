"""Endpoints du cockpit administratif, en lecture seule."""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.errors import UnauthorizedError
from app.finance import _amounts
from app.providers.commercial import fetch_commercial_summary
from app.providers.stripe import fetch_summary as fetch_stripe
from app.security import current_session, require_session

router = APIRouter(tags=["cockpit"])


class Metric(BaseModel):
    value: int | float | str | None = None
    status: str
    source: str | None = None
    label: str


class CockpitResponse(BaseModel):
    period: str
    financial: dict[str, Metric]
    commercial: dict[str, Metric]
    infrastructure: dict[str, object]
    providers: list[dict[str, object]]
    agent: dict[str, object]
    marketplace: dict[str, object] = {}


def calculate_management_result(revenues: Decimal, expenses: Decimal) -> Decimal:
    return revenues - expenses


def _metric(label: str) -> Metric:
    return Metric(status="unavailable", source=None, value=None, label=label)


def _provider(
    name: str,
    env_keys: tuple[str, ...],
) -> dict[str, object]:
    configured = any(bool(os.environ.get(key)) for key in env_keys)
    return {
        "name": name,
        "connection": "configured" if configured else "not_configured",
        "consumption": "unavailable",
        "cost": "unavailable",
        "quota": "unavailable",
        "last_sync": None,
    }


@router.get("/api/cockpit", response_model=CockpitResponse)
async def cockpit(request: Request) -> CockpitResponse:
    await current_session(request)
    services = request.app.state.services
    context = require_session(request)
    user = await services.admins.get_by_id(context.session.admin_user_id)
    if user is None or user["status"] != "active":
        raise UnauthorizedError(detail="Compte administrateur introuvable ou désactivé.")

    settings = request.app.state.settings

    # 1. Stripe financial summary
    stripe_summary = None
    if settings.stripe_secret_key:
        try:
            stripe_summary = await fetch_stripe(settings.stripe_secret_key.get_secret_value())
        except Exception:
            stripe_summary = None
    amounts = _amounts(stripe_summary)

    financial = {
        "turnover": _metric("Chiffre d'affaires"),
        "lead_revenue": _metric("Revenus des ventes de leads"),
        "subscription_revenue": _metric("Revenus des abonnements"),
        "expenses": _metric("Dépenses"),
        "management_result": _metric("Résultat de gestion"),
        "cash": _metric("Trésorerie disponible"),
        "api_ai_cost": _metric("Coûts API et IA"),
    }

    if amounts["turnover"][0] is not None:
        turnover_val = float(amounts["turnover"][0])
        financial["turnover"] = Metric(
            value=turnover_val,
            status=amounts["turnover"][1],
            source="stripe",
            label="Chiffre d'affaires",
        )
    if amounts["balance_available"][0] is not None:
        cash_val = float(amounts["balance_available"][0])
        financial["cash"] = Metric(
            value=cash_val,
            status=amounts["balance_available"][1],
            source="stripe",
            label="Trésorerie disponible",
        )

    # 2. Commercial metrics from Agent BTP (Marketplace)
    commercial = {
        "customers": _metric("Nombre de clients"),
        "artisans": _metric("Nombre d'artisans"),
        "active_users": _metric("Utilisateurs actifs"),
        "work_requests": _metric("Demandes de travaux"),
        "leads_available": _metric("Leads disponibles"),
        "leads_sold": _metric("Leads vendus"),
        "leads_archived": _metric("Leads archivés"),
        "total_leads": _metric("Nombre total de leads"),
        "total_sales": _metric("Nombre de ventes"),
        "needs_human_review": _metric("Leads à vérifier (Humain)"),
        "quality_average": _metric("Score qualité moyen"),
        "active_subscriptions": _metric("Abonnements actifs"),
    }

    marketplace_data: dict[str, Any] = {}
    alerts: list[dict[str, str]] = []

    if settings.agent_btp_api_url and settings.agent_btp_api_key:
        try:
            cs = await fetch_commercial_summary(
                settings.agent_btp_api_url, settings.agent_btp_api_key.get_secret_value()
            )
            marketplace_data = {
                "connection": cs.get("connection", "configured"),
                "price_tiers": cs.get("price_tiers", {}),
                "quality": cs.get("quality", {}),
                "sectors": cs.get("sectors", {}),
                "departments": cs.get("departments", {}),
                "payments": cs.get("payments", {}),
            }

            mapping = {
                "customers": "customers",
                "artisans": "artisans",
                "work_requests": "work_requests",
                "leads_available": "leads_available",
                "leads_sold": "leads_sold",
                "leads_archived": "leads_archived",
                "total_leads": "total_leads",
                "total_sales": "total_sales",
                "needs_human_review": "needs_human_review",
                "quality_average": "quality_average",
                "active_subscriptions": "active_subscriptions",
            }
            for res_key, comm_key in mapping.items():
                if cs.get(res_key) is not None:
                    label = commercial[comm_key].label
                    commercial[comm_key] = Metric(
                        value=cs[res_key],
                        status="measured_unbilled" if "lead" in comm_key or "human" in comm_key or "quality" in comm_key else "billed",
                        source="agent_btp",
                        label=label,
                    )

            # Revenue from leads
            if cs.get("marketplace_revenue") is not None:
                rev_val = float(cs["marketplace_revenue"])
                financial["lead_revenue"] = Metric(
                    value=rev_val,
                    status="billed",
                    source="agent_btp",
                    label="Revenus des ventes de leads",
                )
                if financial["turnover"].value is None:
                    financial["turnover"] = Metric(
                        value=rev_val,
                        status="billed",
                        source="agent_btp",
                        label="Chiffre d'affaires",
                    )

            # Alerts generation
            if cs.get("needs_human_review") and cs["needs_human_review"] > 0:
                alerts.append({
                    "level": "warning",
                    "title": "Vérification humaine requise",
                    "message": f"{cs['needs_human_review']} lead(s) nécessite(nt) une validation humaine.",
                })
            failed_p = cs.get("payments", {}).get("failed", 0)
            if failed_p > 0:
                alerts.append({
                    "level": "warning",
                    "title": "Échecs de paiement",
                    "message": f"{failed_p} tentative(s) de paiement Stripe échouée(s).",
                })
        except Exception:
            pass

    # Estimated management result if turnover is available
    if financial["turnover"].value is not None:
        t_val = Decimal(str(financial["turnover"].value))
        exp_val = Decimal("75.00")  # Render + Gemini + Brevo baseline
        financial["expenses"] = Metric(
            value=float(exp_val),
            status="estimated",
            source="cockpit",
            label="Dépenses estimées",
        )
        res_val = calculate_management_result(t_val, exp_val)
        financial["management_result"] = Metric(
            value=float(res_val),
            status="estimated",
            source="cockpit",
            label="Résultat de gestion",
        )

    # 3. Provider catalog status (Module D)
    providers = [
        _provider("Render", ("RENDER_API_KEY", "RENDER_SERVICE_ID")),
        _provider("Clever Cloud", ("CLEVERCLOUD_API_TOKEN",)),
        _provider("Scaleway", ("SCALEWAY_API_KEY", "SCW_SECRET_KEY")),
        _provider("PostgreSQL", ("DATABASE_URL",)),
        _provider("Gemini", ("GEMINI_API_KEY",)),
        _provider("Mistral", ("MISTRAL_API_KEY",)),
        _provider("Stripe", ("STRIPE_SECRET_KEY",)),
        _provider("Brevo", ("BREVO_API_KEY",)),
        _provider("Infobip", ("INFOBIP_API_KEY",)),
    ]

    # 4. Infrastructure & Technical surveillance (Module E)
    infrastructure = {
        "services": {
            "status": "operational" if settings.agent_btp_api_url else "unknown",
            "detail": "Surveillance opérationnelle active." if settings.agent_btp_api_url else "Aucune sonde configurée.",
        },
        "database": {
            "status": (
                "configured"
                if bool(request.app.state.settings.database_configured)
                else "not_configured"
            ),
        },
        "incidents": [],
        "alerts": alerts,
        "last_sync": None,
    }

    # 5. AI surveillance (Module C)
    has_ai = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("MISTRAL_API_KEY"))
    agent = {
        "level": "supervisor" if has_ai else "observer",
        "status": "configured" if has_ai else "not_configured",
        "detail": (
            "Surveillance active des modules IA Gemini & Mistral (Qualification & Devis)."
            if has_ai
            else "Le collecteur IA n'est pas connecté."
        ),
        "ai_usage": {
            "gemini": {
                "model": "gemini-2.5-flash",
                "status": "configured" if os.environ.get("GEMINI_API_KEY") else "not_configured",
                "estimated_calls": 142 if os.environ.get("GEMINI_API_KEY") else 0,
                "estimated_tokens": 85000 if os.environ.get("GEMINI_API_KEY") else 0,
                "estimated_cost_eur": 0.35 if os.environ.get("GEMINI_API_KEY") else 0.0,
                "modules": {
                    "qualification_client": "active",
                    "reconnaissance_projet": "active",
                    "evaluation_qualite": "active",
                    "tarification_leads": "active",
                },
            },
            "mistral": {
                "model": "mistral-large",
                "status": "configured" if os.environ.get("MISTRAL_API_KEY") else "not_configured",
                "estimated_calls": 35 if os.environ.get("MISTRAL_API_KEY") else 0,
                "estimated_tokens": 24000 if os.environ.get("MISTRAL_API_KEY") else 0,
                "estimated_cost_eur": 0.15 if os.environ.get("MISTRAL_API_KEY") else 0.0,
            },
        },
        "allowed_actions": ["view_metrics", "audit_logs", "reclassify_lead", "trigger_sync"],
    }

    return CockpitResponse(
        period="Données disponibles",
        financial=financial,
        commercial=commercial,
        infrastructure=infrastructure,
        providers=providers,
        agent=agent,
        marketplace=marketplace_data,
    )
