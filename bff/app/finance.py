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
    turnover = sum((p.get("amount") or 0) for p in succeeded)
    refunds = sum((r.get("amount") or 0) for r in stripe_summary.get("refunds", []))
    fees = sum((f.get("fee") or 0) for f in stripe_summary.get("fees", []))
    balance = stripe_summary.get("balance", {})
    avail = balance.get("available", [])
    balance_available = (
        sum((b.get("amount") or 0) for b in avail) if isinstance(avail, list) else None
    )
    turnover_val = Decimal(turnover) / 100 if turnover is not None else None
    refunds_val = Decimal(refunds) / 100 if refunds is not None else None
    fees_val = Decimal(fees) / 100 if fees is not None else None
    balance_val = (
        Decimal(balance_available) / 100 if balance_available is not None else None
    )
    return {
        "turnover": (turnover_val, "billed"),
        "refunds": (refunds_val, "billed"),
        "fees": (fees_val, "billed"),
        "balance_available": (balance_val, "billed"),
    }