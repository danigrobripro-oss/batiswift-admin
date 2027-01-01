"""Moteur financier minimal (lecture seule)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any


def _amounts(stripe_summary: dict[str, Any] | None) -> dict[str, Any]:
    if not stripe_summary or stripe_summary.get("connection") != "configured":
        return {
            "turnover": (None, "unavailable"),
            "refunds": (None, "unavailable"),
            "fees": (None, "unavailable"),
            "balance_available": (None, "unavailable"),
        }
    payments = stripe_summary.get("payments", [])
    succeeded = [p for p in payments if p.get("status") == "succeeded"]
    def eur_total(rows: list[dict[str, Any]], field: str) -> Decimal | None:
        if not rows:
            return Decimal(0)
        if any((row.get("currency") or "").lower() != "eur" for row in rows):
            return None
        return sum((Decimal(row.get(field) or 0) for row in rows), Decimal(0)) / 100

    turnover_val = eur_total(succeeded, "amount")
    refunds_val = eur_total(stripe_summary.get("refunds", []), "amount")
    fees_val = eur_total(stripe_summary.get("fees", []), "fee")
    balance = stripe_summary.get("balance", {})
    avail = balance.get("available", [])
    balance_val = eur_total(avail, "amount") if isinstance(avail, list) else None

    def metric(value: Decimal | None) -> tuple[Decimal | None, str]:
        return (value, "billed") if value is not None else (None, "currency_unavailable")

    return {
        "turnover": metric(turnover_val),
        "refunds": metric(refunds_val),
        "fees": metric(fees_val),
        "balance_available": metric(balance_val),
    }


def _amounts_by_currency(
    stripe_summary: dict[str, Any] | None,
) -> dict[str, dict[str, float]]:
    """Return Stripe totals per currency without converting or combining them."""
    if not stripe_summary or stripe_summary.get("connection") != "configured":
        return {}

    totals: dict[str, dict[str, Decimal]] = {}

    def add(rows: Any, field: str, bucket: str, succeeded_only: bool = False) -> None:
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            if succeeded_only and row.get("status") != "succeeded":
                continue
            currency = str(row.get("currency") or "").upper()
            amount = row.get(field)
            if not currency or amount is None:
                continue
            totals.setdefault(currency, {}).setdefault(bucket, Decimal(0))
            totals[currency][bucket] += Decimal(str(amount)) / Decimal(100)

    add(stripe_summary.get("payments"), "amount", "turnover", succeeded_only=True)
    add(stripe_summary.get("refunds"), "amount", "refunds")
    add(stripe_summary.get("fees"), "fee", "fees")
    balance = stripe_summary.get("balance")
    if isinstance(balance, dict):
        add(balance.get("available"), "amount", "balance_available")

    return {
        currency: {metric: float(value) for metric, value in values.items()}
        for currency, values in sorted(totals.items())
    }
