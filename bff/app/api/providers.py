"""Endpoints prestataires (lecture seule)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.models import FinancialEntry, ProviderSyncLog
from app.errors import ServiceUnavailableError
from app.finance_adapters.clevercloud import sync_clevercloud as sync_cc_entries
from app.finance_adapters.mistral import sync_mistral as sync_mistral_entries
from app.finance_adapters.stripe import sync_stripe as sync_stripe_entries
from app.providers.clevercloud import fetch_invoices
from app.providers.clevercloud import fetch_summary as fetch_clevercloud
from app.providers.commercial import fetch_commercial_summary
from app.providers.mistral import fetch_summary as fetch_mistral
from app.providers.stripe import fetch_summary as fetch_stripe
from app.security import current_session, require_csrf, require_session

router = APIRouter(tags=["providers"])


class ManualFinancialEntryPayload(BaseModel):
    category: Literal["revenue", "expense"]
    provider: str = Field(min_length=1, max_length=60)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="EUR", min_length=3, max_length=10)
    period: str | None = Field(default=None, max_length=20)
    description: str | None = Field(default=None, max_length=90)


async def _record_sync(
    services: object, provider: str, started: datetime, status: str, count: int, errors: list
) -> None:
    if services is None:
        return
    engine = getattr(services, "engine", None)
    if engine is None:
        return
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            log = ProviderSyncLog(
                provider=provider,
                started_at=started,
                finished_at=datetime.now(UTC),
                status=status,
                resources_count=count,
                errors="; ".join(errors) if errors else None,
                source="provider_api",
                last_success_at=datetime.now(UTC) if status == "success" else None,
            )
            session.add(log)
            await session.commit()
    except Exception:
        pass


@router.get("/api/providers/clevercloud")
async def clevercloud(request: Request) -> dict:
    await current_session(request)
    require_session(request)
    settings = request.app.state.settings
    token = (
        settings.clevercloud_api_token.get_secret_value()
        if settings.clevercloud_api_token
        else None
    )
    base = settings.clevercloud_api_base
    if not token or not base:
        return {
            "connection": "not_configured",
            "organisations": [],
            "applications": [],
            "addons": [],
            "consumption": "unavailable",
            "cost": "unavailable",
            "billing": "unavailable",
            "last_sync": None,
            "errors": [],
        }
    return await fetch_clevercloud(token, base)


@router.get("/api/providers/stripe")
async def stripe_provider(request: Request) -> dict:
    await current_session(request)
    require_session(request)
    settings = request.app.state.settings
    services = request.app.state.services
    api_key = (
        settings.agent_btp_api_key.get_secret_value()
        if settings.agent_btp_api_key
        else None
    )
    base_url = settings.agent_btp_api_url
    started = datetime.now(UTC)
    if not base_url or not api_key:
        await _record_sync(services, "stripe", started, "not_configured", 0, [])
        return {
            "connection": "not_configured",
            "balance": {"available": [], "pending": []},
            "payments": [],
            "subscriptions": [],
            "invoices": [],
            "refunds": [],
            "fees": [],
            "last_sync": None,
            "errors": [],
        }
    data = await fetch_stripe(base_url, api_key)
    status = (
        "success"
        if data.get("connection") == "configured" and not data.get("errors")
        else "partial"
        if data.get("connection") == "partial"
        else "error"
        if data.get("connection") == "error"
        else "not_configured"
    )
    count = (
        len(data.get("payments", []))
        + len(data.get("subscriptions", []))
        + len(data.get("invoices", []))
        + len(data.get("refunds", []))
        + len(data.get("fees", []))
    )
    await _record_sync(services, "stripe", started, status, count, data.get("errors", []))
    return data


@router.get("/api/providers/mistral")
async def mistral_provider(request: Request) -> dict:
    await current_session(request)
    require_session(request)
    settings = request.app.state.settings
    services = request.app.state.services
    token = (
        settings.mistral_api_key.get_secret_value()
        if settings.mistral_api_key
        else None
    )
    started = datetime.now(UTC)
    if not token:
        await _record_sync(services, "mistral", started, "not_configured", 0, [])
        return {
            "connection": "not_configured",
            "admin_connection": "not_configured",
            "models": [],
            "admin_usage": None,
            "spend_limit": None,
            "rate_limit": None,
            "admin_errors": [],
            "errors": [],
            "last_sync": None,
        }
    admin_key = (
        settings.mistral_admin_api_key.get_secret_value()
        if settings.mistral_admin_api_key
        else None
    )
    data = await fetch_mistral(token, admin_key)
    status = "success" if not data.get("errors") and not data.get("admin_errors") else "partial"
    if data.get("connection") == "error":
        status = "error"
    count = len(data.get("models", []))
    errors = data.get("errors", []) + data.get("admin_errors", [])
    await _record_sync(services, "mistral", started, status, count, errors)
    return data


@router.get("/api/commercial/summary")
async def commercial_summary(request: Request) -> dict:
    await current_session(request)
    require_session(request)
    settings = request.app.state.settings
    base = settings.agent_btp_api_url
    key = settings.agent_btp_api_key.get_secret_value() if settings.agent_btp_api_key else None
    if not base or not key:
        return {"connection": "not_configured", "errors": []}
    return await fetch_commercial_summary(base, key)


@router.post("/api/finance/sync/stripe")
async def finance_sync_stripe(request: Request) -> dict:
    await current_session(request)
    context = require_session(request)
    require_csrf(request, context)
    settings = request.app.state.settings
    services = request.app.state.services
    api_key = (
        settings.agent_btp_api_key.get_secret_value()
        if settings.agent_btp_api_key
        else None
    )
    base_url = settings.agent_btp_api_url
    started = datetime.now(UTC)
    if (
        not base_url
        or not api_key
        or services is None
        or getattr(services, "engine", None) is None
    ):
        return {"status": "not_configured", "created_or_updated": 0, "errors": []}
    try:
        data = await fetch_stripe(base_url, api_key)
    except Exception as exc:
        await _record_sync(services, "stripe", started, "error", 0, [type(exc).__name__])
        return {"status": "error", "created_or_updated": 0, "errors": [type(exc).__name__]}
    if data.get("connection") not in {"configured", "partial"}:
        status = str(data.get("connection") or "error")
        errors = data.get("errors", [])
        await _record_sync(services, "stripe", started, status, 0, errors)
        return {"status": status, "created_or_updated": 0, "errors": errors}
    factory = async_sessionmaker(services.engine, expire_on_commit=False)
    async with factory() as session:
        result = await sync_stripe_entries(session, data)
    status = "success" if not data.get("errors") else "partial"
    count = result.get("created_or_updated", 0)
    errors = data.get("errors", [])
    await _record_sync(services, "stripe", started, status, count, errors)
    return {"status": status, "created_or_updated": count, "errors": errors}


@router.post("/api/finance/sync/clevercloud")
async def finance_sync_clevercloud(request: Request) -> dict:
    await current_session(request)
    context = require_session(request)
    require_csrf(request, context)
    settings = request.app.state.settings
    services = request.app.state.services
    token = (
        settings.clevercloud_api_token.get_secret_value()
        if settings.clevercloud_api_token
        else None
    )
    base = settings.clevercloud_api_base
    started = datetime.now(UTC)
    if not token or not base or services is None or getattr(services, "engine", None) is None:
        return {"status": "not_configured", "created_or_updated": 0, "errors": []}
    try:
        invoices = await fetch_invoices(token, base)
    except Exception as exc:
        await _record_sync(services, "clevercloud", started, "error", 0, [type(exc).__name__])
        return {"status": "error", "created_or_updated": 0, "errors": [type(exc).__name__]}
    factory = async_sessionmaker(services.engine, expire_on_commit=False)
    async with factory() as session:
        result = await sync_cc_entries(session, invoices)
    count = result.get("created_or_updated", 0)
    status = "success"
    await _record_sync(services, "clevercloud", started, status, count, [])
    return {"status": status, "created_or_updated": count, "errors": []}


@router.post("/api/finance/sync/mistral")
async def finance_sync_mistral(request: Request) -> dict:
    await current_session(request)
    context = require_session(request)
    require_csrf(request, context)
    settings = request.app.state.settings
    services = request.app.state.services
    token = (
        settings.mistral_api_key.get_secret_value()
        if settings.mistral_api_key
        else None
    )
    started = datetime.now(UTC)
    if not token or services is None or getattr(services, "engine", None) is None:
        return {"status": "not_configured", "created_or_updated": 0, "errors": []}
    admin_key = (
        settings.mistral_admin_api_key.get_secret_value()
        if settings.mistral_admin_api_key
        else None
    )
    try:
        data = await fetch_mistral(token, admin_key)
    except Exception as exc:
        await _record_sync(services, "mistral", started, "error", 0, [type(exc).__name__])
        return {"status": "error", "created_or_updated": 0, "errors": [type(exc).__name__]}
    factory = async_sessionmaker(services.engine, expire_on_commit=False)
    async with factory() as session:
        result = await sync_mistral_entries(session, data)
    count = result.get("created_or_updated", 0)
    status = "success" if not data.get("errors") and not data.get("admin_errors") else "partial"
    errors = data.get("errors", []) + data.get("admin_errors", [])
    await _record_sync(services, "mistral", started, status, count, errors)
    return {"status": status, "created_or_updated": count, "errors": errors}


@router.get("/api/admin/stripe/overview")
async def stripe_overview(request: Request) -> dict:
    return await stripe_provider(request)


@router.get("/api/admin/stripe/payments")
async def stripe_payments(request: Request) -> dict:
    data = await stripe_provider(request)
    return {"payments": data.get("payments", [])}


@router.get("/api/admin/stripe/subscriptions")
async def stripe_subscriptions(request: Request) -> dict:
    data = await stripe_provider(request)
    return {"subscriptions": data.get("subscriptions", [])}


@router.get("/api/finance/entries")
async def list_financial_entries(request: Request) -> dict:
    await current_session(request)
    require_session(request)
    services = request.app.state.services
    engine = getattr(services, "engine", None) if services is not None else None
    if engine is None:
        return {
            "database_configured": False,
            "entries": [],
            "summary": {
                "revenue_eur": 0.0,
                "expenses_eur": 0.0,
                "by_currency": {},
                "complete": False,
            },
        }
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        rows = (
            await session.execute(
                select(FinancialEntry)
                .order_by(FinancialEntry.collected_at.desc(), FinancialEntry.id.desc())
                .limit(100)
            )
        ).scalars().all()
        totals = (
            await session.execute(
                select(
                    FinancialEntry.currency,
                    FinancialEntry.category,
                    func.sum(FinancialEntry.amount),
                ).group_by(FinancialEntry.currency, FinancialEntry.category)
            )
        ).all()
    entries = []
    for row in rows:
        amt = Decimal(row.amount)
        entries.append({
            "id": row.id,
            "category": row.category,
            "provider": row.provider,
            "amount": float(amt),
            "currency": row.currency,
            "period": row.period,
            "status": row.status,
            "source": row.source,
            "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
            "collected_at": row.collected_at.isoformat() if row.collected_at else None,
        })
    summary = _financial_entry_summary(totals)
    return {
        "database_configured": True,
        "entries": entries,
        "summary": summary,
    }


def _financial_entry_summary(rows: list[tuple[str, str, Decimal]]) -> dict:
    by_currency: dict[str, dict[str, Decimal]] = {}
    has_unclassified_category = False
    for currency, category, amount in rows:
        code = (currency or "UNKNOWN").strip().upper() or "UNKNOWN"
        totals = by_currency.setdefault(
            code, {"revenue": Decimal("0"), "expenses": Decimal("0")}
        )
        if category == "revenue":
            totals["revenue"] += Decimal(amount or 0)
        elif category in {"expense", "fee", "refund"}:
            totals["expenses"] += Decimal(amount or 0)
        else:
            has_unclassified_category = True

    eur = by_currency.get("EUR", {"revenue": Decimal("0"), "expenses": Decimal("0")})
    return {
        "revenue_eur": float(eur["revenue"]),
        "expenses_eur": float(eur["expenses"]),
        "by_currency": {
            code: {key: float(value) for key, value in values.items()}
            for code, values in sorted(by_currency.items())
        },
        # The aggregation query covers every entry; the displayed entry table is paged.
        "complete": not has_unclassified_category,
    }


@router.post("/api/finance/entries", status_code=201)
async def create_manual_financial_entry(
    request: Request,
    payload: ManualFinancialEntryPayload,
) -> dict:
    await current_session(request)
    context = require_session(request)
    require_csrf(request, context)
    services = request.app.state.services
    engine = getattr(services, "engine", None) if services is not None else None
    if engine is None:
        raise ServiceUnavailableError(
            detail="Base de données non configurée pour la saisie financière manuelle."
        )
    provider = payload.provider.strip()
    desc = (payload.description or "").strip()
    source = f"manual:{desc}" if desc else "manual"
    entry = FinancialEntry(
        category=payload.category,
        provider=provider,
        amount=payload.amount,
        currency=payload.currency.strip().upper(),
        period=payload.period.strip() if payload.period else None,
        occurred_at=datetime.now(UTC),
        external_ref=f"manual:{uuid4().hex}",
        status="manual",
        source=source[:120],
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(entry)
        await session.commit()
        await session.refresh(entry)
    return {
        "id": entry.id,
        "category": entry.category,
        "provider": entry.provider,
        "amount": float(entry.amount),
        "currency": entry.currency,
        "period": entry.period,
        "status": entry.status,
        "source": entry.source,
        "occurred_at": entry.occurred_at.isoformat() if entry.occurred_at else None,
    }
