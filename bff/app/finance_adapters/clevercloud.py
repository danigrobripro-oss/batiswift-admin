"""Adaptateur Clever Cloud -> registre financier (lecture seule)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import FinancialEntry


def _minor(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    # Clever Cloud amounts may be in cents or euros; assume cents if int large
    return Decimal(value) / Decimal(100) if isinstance(value, int) else Decimal(str(value))


async def sync_clevercloud(session: AsyncSession, invoices: list[dict]) -> dict[str, int]:
    count = 0
    for inv in invoices:
        inv_id = inv.get("id") or inv.get("invoiceId")
        if not inv_id:
            continue
        ref = f"clevercloud:invoice:{inv_id}"
        amount = _minor(inv.get("total") or inv.get("amount") or inv.get("totalAmount"))
        currency = (inv.get("currency") or "eur").upper()
        await _upsert(session, ref, "expense", "clevercloud", amount, currency, inv)
        count += 1
    await session.commit()
    return {"created_or_updated": count}


async def _upsert(
    session: AsyncSession,
    ref: str,
    category: str,
    provider: str,
    amount: Decimal,
    currency: str,
    inv: dict,
) -> None:
    result = await session.execute(select(FinancialEntry).where(FinancialEntry.external_ref == ref))
    existing = result.scalar_one_or_none()
    if existing is None:
        entry = FinancialEntry(
            category=category,
            provider=provider,
            amount=amount,
            currency=currency,
            external_ref=ref,
            status="billed",
            source="clevercloud_invoices",
        )
        session.add(entry)
    else:
        existing.amount = amount
        existing.currency = currency
        existing.status = "billed"
