"""Adaptateur Mistral -> registre financier (lecture seule)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import FinancialEntry


async def sync_mistral(session: AsyncSession, mistral_summary: dict[str, Any]) -> dict[str, int]:
    count = 0
    usage = mistral_summary.get("admin_usage")
    if isinstance(usage, dict):
        # Only record if an explicit cost/amount field exists
        cost = usage.get("total_cost") or usage.get("cost") or usage.get("amount")
        if cost is not None:
            currency = (usage.get("currency") or "eur").upper()
            ref = "mistral:usage:" + str(usage.get("period") or usage.get("month") or "current")
            from sqlalchemy import select

            result = await session.execute(
                select(FinancialEntry).where(FinancialEntry.external_ref == ref)
            )
            existing = result.scalar_one_or_none()
            if existing is None:
                session.add(
                    FinancialEntry(
                        category="expense",
                        provider="mistral",
                        amount=cost,
                        currency=currency,
                        external_ref=ref,
                        status="measured_unbilled",
                        source="mistral_admin_usage",
                    )
                )
            else:
                existing.amount = cost
                existing.currency = currency
            count += 1
    await session.commit()
    return {"created_or_updated": count}
