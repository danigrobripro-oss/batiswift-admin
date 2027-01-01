"""Endpoints du cockpit administratif, en lecture seule."""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.models import FinancialEntry
from app.errors import UnauthorizedError
from app.finance import _amounts, _amounts_by_currency
from app.providers.agent_btp_ai import fetch_ai_usage_summary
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
    financial_by_currency: dict[str, dict[str, float]] = Field(default_factory=dict)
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
    provider_id: str | None = None,
) -> dict[str, object]:
    configured = any(bool(os.environ.get(key)) for key in env_keys)
    if name == "Stripe":
        configured = all(bool(os.environ.get(key)) for key in env_keys)
    return {
        "id": provider_id or name.lower().replace(" ", "_"),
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
    if settings.agent_btp_api_url and settings.agent_btp_api_key:
        try:
            stripe_summary = await fetch_stripe(
                settings.agent_btp_api_url,
                settings.agent_btp_api_key.get_secret_value(),
            )
        except Exception:
            stripe_summary = None
    amounts = _amounts(stripe_summary)
    financial_by_currency = _amounts_by_currency(stripe_summary)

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
    elif amounts["turnover"][1] == "currency_unavailable":
        financial["turnover"] = Metric(
            status="currency_unavailable",
            source="stripe",
            label="Chiffre d'affaires EUR (autres devises séparées)",
        )
    if amounts["balance_available"][0] is not None:
        cash_val = float(amounts["balance_available"][0])
        financial["cash"] = Metric(
            value=cash_val,
            status=amounts["balance_available"][1],
            source="stripe",
            label="Trésorerie disponible",
        )
    elif amounts["balance_available"][1] == "currency_unavailable":
        financial["cash"] = Metric(
            status="currency_unavailable",
            source="stripe",
            label="Trésorerie EUR (autres devises séparées)",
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

    marketplace_data: dict[str, Any] = {
        "connection": "not_configured",
        "components": {
            "marketplace_metrics": {"status": "not_configured", "detail": None},
            "platform_stats": {"status": "not_configured", "detail": None},
            "subscriptions": {"status": "not_configured", "detail": None},
        },
        "errors": [],
    }
    alerts: list[dict[str, str]] = []

    if settings.agent_btp_api_url and settings.agent_btp_api_key:
        cs = await fetch_commercial_summary(
            settings.agent_btp_api_url, settings.agent_btp_api_key.get_secret_value()
        )
        marketplace_data = {
            "connection": cs.get("connection", "unknown"),
            "components": cs.get("components", {}),
            "errors": cs.get("errors", []),
            "metrics_available": cs.get("metrics_available", False),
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
                metric_status = (
                    "measured_unbilled"
                    if "lead" in comm_key or "human" in comm_key or "quality" in comm_key
                    else "billed"
                )
                commercial[comm_key] = Metric(
                    value=cs[res_key],
                    status=metric_status,
                    source="agent_btp",
                    label=label,
                )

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

        if cs.get("needs_human_review") and cs["needs_human_review"] > 0:
            count_review = cs["needs_human_review"]
            alerts.append({
                "level": "warning",
                "title": "Vérification humaine requise",
                "message": f"{count_review} lead(s) nécessite(nt) une validation humaine.",
            })
        failed_p = cs.get("payments", {}).get("failed", 0)
        if failed_p > 0:
            alerts.append({
                "level": "warning",
                "title": "Échecs de paiement",
                "message": f"{failed_p} tentative(s) de paiement Stripe échouée(s).",
            })

    engine = getattr(services, "engine", None)
    if engine is not None:
        try:
            factory = async_sessionmaker(engine, expire_on_commit=False)
            async with factory() as session:
                entries = (await session.execute(select(FinancialEntry))).scalars().all()
            if entries:
                entries_source_is_current = (
                    stripe_summary is not None
                    and stripe_summary.get("connection") == "configured"
                )
                report_entries = [
                    entry for entry in entries
                    if not (entries_source_is_current and entry.provider == "stripe")
                ]
                rev_entries = [
                    entry for entry in report_entries if entry.category == "revenue"
                ]
                exp_entries = [
                    entry for entry in report_entries
                    if entry.category in {"expense", "fee", "refund"}
                ]
                entry_categories = {
                    "revenue": "turnover",
                    "expense": "expenses",
                    "fee": "fees",
                    "refund": "refunds",
                }
                for entry in report_entries:
                    currency = str(entry.currency or "").upper()
                    bucket = entry_categories.get(entry.category)
                    if not currency or not bucket:
                        continue
                    currency_totals = financial_by_currency.setdefault(currency, {})
                    currency_totals[bucket] = currency_totals.get(bucket, 0.0) + float(
                        Decimal(entry.amount)
                    )

                eur_exp_entries = [
                    entry for entry in exp_entries
                    if str(entry.currency or "").upper() == "EUR"
                ]
                if eur_exp_entries:
                    exp_sum = sum(
                        (Decimal(e.amount) for e in eur_exp_entries), Decimal(0)
                    )
                    exp_status = (
                        "billed"
                        if all(e.status == "billed" for e in eur_exp_entries)
                        else "measured"
                    )
                    financial["expenses"] = Metric(
                        value=float(exp_sum),
                        status=exp_status,
                        source="financial_entry",
                        label="Dépenses EUR (autres devises séparées)",
                    )
                elif exp_entries:
                    financial["expenses"] = Metric(
                        status="currency_unavailable",
                        source="financial_entry",
                        label="Dépenses EUR (autres devises séparées)",
                    )
                eur_rev_entries = [
                    entry for entry in rev_entries
                    if str(entry.currency or "").upper() == "EUR"
                ]
                if eur_rev_entries and financial["turnover"].value is None:
                    rev_sum = sum(
                        (Decimal(e.amount) for e in eur_rev_entries), Decimal(0)
                    )
                    rev_status = (
                        "billed"
                        if all(e.status == "billed" for e in eur_rev_entries)
                        else "measured"
                    )
                    financial["turnover"] = Metric(
                        value=float(rev_sum),
                        status=rev_status,
                        source="financial_entry",
                        label="Chiffre d'affaires EUR",
                    )
        except Exception:
            pass

    # Do not publish a management result unless both inputs are measured.
    if (
        financial["turnover"].value is not None
        and financial["expenses"].value is not None
    ):
        t_val = Decimal(str(financial["turnover"].value))
        exp_val = Decimal(str(financial["expenses"].value))
        res_val = calculate_management_result(t_val, exp_val)
        financial["management_result"] = Metric(
            value=float(res_val),
            status="measured",
            source="cockpit",
            label="Résultat de gestion",
        )

    # 3. Provider catalog status (Module D)
    providers = [
        _provider("Render", ("RENDER_API_KEY", "RENDER_SERVICE_ID")),
        _provider("Clever Cloud", ("CLEVERCLOUD_API_TOKEN",)),
        _provider("Scaleway", ("SCALEWAY_API_KEY", "SCW_SECRET_KEY")),
        _provider("PostgreSQL", ("DATABASE_URL",)),
        _provider("Gemini", (), "gemini"),
        _provider(
            "OpenAI compatible",
            (),
            "openai_compatible",
        ),
        _provider("Mistral", ("MISTRAL_API_KEY",)),
        _provider("Stripe", ("AGENT_BTP_API_URL", "AGENT_BTP_API_KEY")),
        _provider("Brevo", ("BREVO_API_KEY",)),
        _provider("Infobip", ("INFOBIP_API_KEY",)),
    ]

    ai_usage_summary: dict[str, Any] = {
        "connection": "not_configured",
        "usage_status": "unavailable",
        "period_days": None,
        "providers": {},
        "tasks": [],
        "cost_status": "unavailable",
    }
    if settings.agent_btp_api_url and settings.agent_btp_api_key:
        ai_usage_summary = await fetch_ai_usage_summary(
            settings.agent_btp_api_url,
            settings.agent_btp_api_key.get_secret_value(),
        )

    ai_usage: dict[str, Any] = {
        "connection": ai_usage_summary["connection"],
        "period_days": ai_usage_summary.get("period_days"),
        "cost_status": ai_usage_summary.get("cost_status", "unavailable"),
        "current_providers": ai_usage_summary.get("current_providers", []),
        "tasks": ai_usage_summary.get("tasks", []),
        "errors": ai_usage_summary.get("errors", []),
        "providers": {},
    }
    for provider_name, source in ai_usage_summary.get("providers", {}).items():
        if not isinstance(provider_name, str) or not isinstance(source, dict):
            continue
        provider_usage = {
            "model": source.get("model"),
            "status": "configured" if source.get("configured") else "not_configured",
            "usage_status": source.get("usage_status", "unavailable"),
            "calls": source.get("calls"),
            "tokens": source.get("total_tokens"),
            "cost_eur": source.get("cost_eur"),
            "cost_status": source.get("cost_status", "unavailable"),
            "last_call_at": source.get("last_call_at"),
        }
        ai_usage["providers"][provider_name] = provider_usage
        ai_usage[provider_name] = provider_usage
    for provider_name in ("gemini", "mistral"):
        if provider_name not in ai_usage:
            ai_usage[provider_name] = {
                "model": None,
                "status": "unknown",
                "usage_status": "unavailable",
                "calls": None,
                "tokens": None,
                "cost_eur": None,
            }

    for provider in providers:
        if provider["id"] not in {"gemini", "openai_compatible"}:
            continue
        if ai_usage_summary["connection"] != "available":
            provider["connection"] = ai_usage_summary["connection"]
            continue
        provider_usage = ai_usage["providers"].get(provider["id"])
        provider["connection"] = (
            provider_usage["status"] if provider_usage is not None else "not_configured"
        )

    if ai_usage_summary["connection"] == "available":
        period = ai_usage["period_days"]
        for provider in providers:
            if provider["id"] not in {"gemini", "openai_compatible"}:
                continue
            provider_id = provider["id"]
            provider_usage = ai_usage["providers"].get(provider_id)
            if provider_usage is None:
                continue
            calls = provider_usage["calls"]
            tokens = provider_usage["tokens"]
            if calls is None:
                provider["consumption"] = "unavailable"
            elif tokens is None:
                provider["consumption"] = (
                    f"{calls:,} appels / {period} jours — jetons non mesurés"
                )
            else:
                provider["consumption"] = (
                    f"{tokens:,} jetons · {calls:,} appels / {period} jours"
                )
            if provider_usage["cost_eur"] is None:
                provider["cost"] = "unavailable"
            else:
                provider["cost"] = f'{provider_usage["cost_eur"]} €'
            provider["last_sync"] = provider_usage["last_call_at"]

    # 4. Infrastructure & Technical surveillance (Module E)
    agent_btp_connection = marketplace_data["connection"]
    service_detail = {
        "connected": "Au moins un endpoint Agent BTP répond.",
        "partial": "Agent BTP répond, mais certains endpoints sont en erreur.",
        "not_supported": "Les endpoints commerciaux interrogés ne sont pas pris en charge.",
        "not_configured": "Le connecteur Agent BTP n'est pas configuré.",
        "unauthorized": "Agent BTP refuse les identifiants du connecteur.",
        "error": "Les endpoints Agent BTP sont en erreur ou injoignables.",
    }.get(agent_btp_connection, "La connexion Agent BTP n'a pas pu être vérifiée.")
    incidents: list[dict[str, str]] = [
        {"source": "marketplace", "severity": "error", "message": str(err)}
        for err in marketplace_data.get("errors", [])
    ] + [
        {"source": "ai_usage", "severity": "error", "message": str(err)}
        for err in ai_usage_summary.get("errors", [])
    ]
    if agent_btp_connection in {"unauthorized", "error", "partial"}:
        alerts.append({
            "level": "error" if agent_btp_connection != "partial" else "warning",
            "title": "Connecteur Agent BTP",
            "message": service_detail,
        })
    if ai_usage_summary.get("connection") in {
        "unauthorized",
        "error",
        "invalid_response",
        "timeout",
        "unreachable",
    }:
        alerts.append({
            "level": "error",
            "title": "Télémétrie IA Agent BTP",
            "message": f"État connecteur IA : {ai_usage_summary['connection']}.",
        })
    infrastructure = {
        "services": {
            "status": agent_btp_connection,
            "detail": service_detail,
            "components": marketplace_data.get("components", {}),
        },
        "database": {
            "status": (
                "configured"
                if bool(request.app.state.settings.database_configured)
                else "not_configured"
            ),
        },
        "incidents": incidents,
        "alerts": alerts,
        "last_sync": None,
    }

    # 5. AI surveillance (Module C)
    has_ai = any(
        item.get("configured")
        for item in ai_usage_summary.get("providers", {}).values()
        if isinstance(item, dict)
    )
    if ai_usage_summary["connection"] == "available" and has_ai:
        ai_usage_detail = (
            "Consommation mesurée depuis Agent BTP ; les coûts restent indisponibles "
            "sans tarif fournisseur vérifié."
        )
    elif ai_usage_summary["connection"] == "available":
        ai_usage_detail = "Agent BTP répond, mais aucun fournisseur IA n'est configuré."
    else:
        ai_usage_detail = "Les métriques de consommation IA Agent BTP ne sont pas disponibles."
    agent = {
        "level": "supervisor" if has_ai else "observer",
        "status": "configured" if has_ai else ai_usage_summary["connection"],
        "detail": ai_usage_detail,
        "ai_usage": ai_usage,
        "allowed_actions": ["view_metrics", "audit_logs", "reclassify_lead", "trigger_sync"],
    }

    return CockpitResponse(
        period="Données disponibles",
        financial=financial,
        financial_by_currency=financial_by_currency,
        commercial=commercial,
        infrastructure=infrastructure,
        providers=providers,
        agent=agent,
        marketplace=marketplace_data,
    )
