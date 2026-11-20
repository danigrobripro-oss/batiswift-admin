"""Endpoints du cockpit administratif, en lecture seule."""

from __future__ import annotations

import os
from decimal import Decimal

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
    # populate from stripe if available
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
    commercial = {
        "customers": _metric("Nombre de clients"),
        "artisans": _metric("Nombre d'artisans"),
        "active_users": _metric("Utilisateurs actifs"),
        "work_requests": _metric("Demandes de travaux"),
        "leads_available": _metric("Leads disponibles"),
        "leads_sold": _metric("Leads vendus"),
        "active_subscriptions": _metric("Abonnements actifs"),
    }
    # populate commercial from Agent BTP if configured
    settings = request.app.state.settings
    if settings.agent_btp_api_url and settings.agent_btp_api_key:
        try:
            cs = await fetch_commercial_summary(
                settings.agent_btp_api_url, settings.agent_btp_api_key.get_secret_value()
            )
            keys = (
                "customers",
                "artisans",
                "work_requests",
                "leads_available",
                "leads_sold",
                "active_subscriptions",
            )
            for key in keys:
                if cs.get(key) is not None:
                    label = commercial[key].label
                    commercial[key] = Metric(
                        value=cs[key], status="billed", source="agent_btp", label=label
                    )
        except Exception:
            pass
    providers = [
        _provider("Clever Cloud", ("CLEVERCLOUD_API_TOKEN",)),
        _provider("Mistral", ("MISTRAL_API_KEY",)),
        _provider("Stripe", ("STRIPE_SECRET_KEY",)),
        _provider("Brevo", ("BREVO_API_KEY",)),
    ]
    infrastructure = {
        "services": {"status": "unknown", "detail": "Aucune sonde de service configurée."},
        "database": {
            "status": (
                "configured"
                if bool(request.app.state.settings.database_configured)
                else "not_configured"
            ),
        },
        "incidents": [],
        "alerts": [],
        "last_sync": None,
    }
    agent = {
        "level": "observer",
        "status": "not_configured",
        "detail": "Le collecteur IA n'est pas connecté.",
        "allowed_actions": [],
    }
    return CockpitResponse(
        period="Données disponibles",
        financial=financial,
        commercial=commercial,
        infrastructure=infrastructure,
        providers=providers,
        agent=agent,
    )
