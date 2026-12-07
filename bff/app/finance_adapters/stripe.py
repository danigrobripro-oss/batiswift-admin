"""Adaptateur Stripe -> registre financier (lecture seule)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import FinancialEntry


def _minor(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(value) / Decimal(100)


async def sync_stripe(session: AsyncSession, stripe_summary: dict[str, Any]) -> dict[str, int]:
    created = 0
    # payments (charges succeeded)
    for p in stripe_summary.get("payments", []):
        if p.get("status") != "succeeded":
            continue
        ref = f"stripe:charge:{p.get('id')}"
        await _upsert(
            session,
            external_ref=ref,
            category="revenue",
            provider="stripe",
            amount=_minor(p.get("amount")),
            currency=(p.get("currency") or "eur").upper(),
            occurred_at=_ts(p.get("created")),
            status="billed",
            source="stripe_charges",
        )
        created += 1
    # refunds
    for r in stripe_summary.get("refunds", []):
        ref = f"stripe:refund:{r.get('id')}"
        await _upsert(
            session,
            external_ref=ref,
            category="refund",
            provider="stripe",
            amount=_minor(r.get("amount")),
            currency=(r.get("currency") or "eur").upper(),
            occurred_at=_ts(r.get("created")),
            status="billed",
            source="stripe_refunds",
        )
        created += 1
    # fees (balance transactions)
    for f in stripe_summary.get("fees", []):
        ref = f"stripe:fee:{f.get('id')}"
        await _upsert(
            session,
            external_ref=ref,
            category="fee",
            provider="stripe",
            amount=_minor(f.get("fee")),
            currency=(f.get("currency") or "eur").upper(),
            occurred_at=_ts(f.get("created")),
            status="billed",
            source="stripe_balance_transactions",
        )
        created += 1
    await session.commit()
    return {"created_or_updated": created}


async def _upsert(
    session: AsyncSession,
    *,
    external_ref: str,
    category: str,
    provider: str,
    amount: Decimal,
    currency: str,
    occurred_at: Any,
    status: str,
    source: str,
) -> None:
    result = await session.execute(
        select(FinancialEntry).where(FinancialEntry.external_ref == external_ref)
    )
    existing = result.scalar_one_or_none()
    if existing is None:
        entry = FinancialEntry(
            category=category,
            provider=provider,
            amount=amount,
            currency=currency,
            occurred_at=occurred_at,
            external_ref=external_ref,
            status=status,
            source=source,
        )
        session.add(entry)
    else:
        existing.amount = amount
        existing.currency = currency
        existing.status = status


def _ts(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError, OSError):
        return None
