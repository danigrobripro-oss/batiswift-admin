"""Client Stripe en lecture seule via API REST."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

STRIPE_API = "https://api." + "stripe.com/v1"
MAX_PAGES = 5


def _auth(token: str) -> httpx.BasicAuth:
    return httpx.BasicAuth(token, "")


async def _paginate(
    client: httpx.AsyncClient, path: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        q = dict(params or {})
        q["limit"] = 100
        if cursor:
            q["starting_after"] = cursor
        resp = await client.get(path, params=q)
        resp.raise_for_status()
        data = resp.json()
        batch = data.get("data", [])
        if not isinstance(batch, list):
            break
        items.extend(batch)
        if not data.get("has_more"):
            break
        if batch:
            cursor = batch[-1].get("id")
        else:
            break
    return items


async def fetch_summary(token: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "connection": "configured",
        "balance": {"available": [], "pending": []},
        "payments": [],
        "subscriptions": [],
        "invoices": [],
        "refunds": [],
        "fees": [],
        "last_sync": datetime.now(UTC).isoformat(),
        "errors": [],
    }
    async with httpx.AsyncClient(base_url=STRIPE_API, auth=_auth(token), timeout=20.0) as client:
        # balance
        try:
            r = await client.get("/balance")
            r.raise_for_status()
            b = r.json()
            result["balance"] = {
                "available": b.get("available", []),
                "pending": b.get("pending", []),
            }
        except httpx.HTTPError as exc:
            result["errors"].append(f"balance: {type(exc).__name__}")
            result["connection"] = "error"
        # charges (payments)
        try:
            charges = await _paginate(client, "/charges")
            result["payments"] = [
                {
                    "id": c.get("id"),
                    "amount": c.get("amount"),
                    "currency": c.get("currency"),
                    "status": c.get("status"),
                    "created": c.get("created"),
                    "customer": c.get("customer"),
                }
                for c in charges
            ]
        except httpx.HTTPError as exc:
            result["errors"].append(f"charges: {type(exc).__name__}")
        # subscriptions
        try:
            subs = await _paginate(client, "/subscriptions")
            result["subscriptions"] = [
                {
                    "id": s.get("id"),
                    "status": s.get("status"),
                    "current_period_start": s.get("current_period_start"),
                    "current_period_end": s.get("current_period_end"),
                    "items": s.get("items", {}).get("data", []),
                }
                for s in subs
            ]
        except httpx.HTTPError as exc:
            result["errors"].append(f"subscriptions: {type(exc).__name__}")
        # invoices
        try:
            invs = await _paginate(client, "/invoices")
            result["invoices"] = [
                {
                    "id": i.get("id"),
                    "amount_due": i.get("amount_due"),
                    "amount_paid": i.get("amount_paid"),
                    "currency": i.get("currency"),
                    "status": i.get("status"),
                    "created": i.get("created"),
                }
                for i in invs
            ]
        except httpx.HTTPError as exc:
            result["errors"].append(f"invoices: {type(exc).__name__}")
        # refunds
        try:
            refs = await _paginate(client, "/refunds")
            result["refunds"] = [
                {
                    "id": r.get("id"),
                    "amount": r.get("amount"),
                    "currency": r.get("currency"),
                    "status": r.get("status"),
                    "created": r.get("created"),
                    "charge": r.get("charge"),
                }
                for r in refs
            ]
        except httpx.HTTPError as exc:
            result["errors"].append(f"refunds: {type(exc).__name__}")
        # balance transactions (fees)
        try:
            bts = await _paginate(client, "/balance_transactions")
            result["fees"] = [
                {
                    "id": bt.get("id"),
                    "amount": bt.get("amount"),
                    "fee": bt.get("fee"),
                    "net": bt.get("net"),
                    "currency": bt.get("currency"),
                    "type": bt.get("type"),
                    "created": bt.get("created"),
                }
                for bt in bts
            ]
        except httpx.HTTPError as exc:
            result["errors"].append(f"balance_transactions: {type(exc).__name__}")
    return result
