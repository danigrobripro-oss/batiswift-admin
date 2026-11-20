"""Client minimal Clever Cloud (lecture seule)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

DEFAULT_BASE_URL = None


async def fetch_summary(token: str, base_url: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    result: dict[str, Any] = {
        "connection": "configured",
        "organisations": [],
        "applications": [],
        "addons": [],
        "consumption": "unavailable",
        "cost": "unavailable",
        "billing": "unavailable",
        "last_sync": datetime.now(UTC).isoformat(),
        "errors": [],
    }
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=15.0) as client:
        try:
            resp = await client.get("/v2/self")
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            result["errors"].append(f"self: {type(exc).__name__}")
            result["connection"] = "error"
            return result

        try:
            orgs_resp = await client.get("/v2/organisations")
            orgs_resp.raise_for_status()
            orgs = orgs_resp.json()
            if isinstance(orgs, list):
                result["organisations"] = [
                    {"id": o.get("id"), "name": o.get("name")} for o in orgs
                ]
        except httpx.HTTPError as exc:
            result["errors"].append(f"organisations: {type(exc).__name__}")

        for org in result["organisations"]:
            oid = org["id"]
            if not oid:
                continue
            try:
                apps_resp = await client.get(f"/v2/organisations/{oid}/applications")
                apps_resp.raise_for_status()
                apps = apps_resp.json()
                if isinstance(apps, list):
                    result["applications"].extend(
                        {"id": a.get("id"), "name": a.get("name"), "organisation": oid}
                        for a in apps
                    )
            except httpx.HTTPError as exc:
                result["errors"].append(f"applications:{oid}: {type(exc).__name__}")
            try:
                addons_resp = await client.get(f"/v2/organisations/{oid}/addons")
                addons_resp.raise_for_status()
                addons = addons_resp.json()
                if isinstance(addons, list):
                    result["addons"].extend(
                        {"id": a.get("id"), "name": a.get("name"), "organisation": oid}
                        for a in addons
                    )
            except httpx.HTTPError as exc:
                result["errors"].append(f"addons:{oid}: {type(exc).__name__}")

    return result


async def fetch_invoices(token: str, base_url: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {token}"}
    candidates = ["/v4/billing/invoices", "/v2/billing/invoices", "/v4/invoices"]
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=15.0) as client:
        for path in candidates:
            try:
                resp = await client.get(path)
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, list):
                    return data
                if isinstance(data, dict) and isinstance(data.get("data"), list):
                    return data["data"]
            except httpx.HTTPError:
                continue
    return []