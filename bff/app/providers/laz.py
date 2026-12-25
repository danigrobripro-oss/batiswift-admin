"""Adaptateur metadata-only vers le control-plane Laz."""
from __future__ import annotations

from typing import Any

import httpx

from app.errors import AppError

_BASE_PATH = "/api/v1/admin/ecosystem"
_LIST_KEYS = {
    "companies": ("id", "name", "trade", "subscription_plan", "created_at"),
    "access": ("company_id", "user_id", "role", "is_active", "created_at"),
    "integrations": (
        "company_id",
        "pro_client_id",
        "status",
        "active_tokens",
        "revoked_tokens",
    ),
}
_DICT_KEYS = {
    "entitlements": ("company_id", "subscription_plan", "rights", "registry_status"),
    "health": ("status", "database"),
}
_RIGHTS_KEYS = {
    "pro_active",
    "laz_active",
    "plan",
    "max_users",
    "current_period_end",
    "cancel_at_period_end",
}


def _scalar(value: Any) -> Any:
    if value is not None and not isinstance(value, (str, int, float, bool)):
        raise AppError("Réponse Laz invalide.", status_code=503)
    if isinstance(value, str) and len(value) > 500:
        raise AppError("Réponse Laz invalide.", status_code=503)
    return value


def _records(payload: Any, kind: str) -> list[dict[str, Any]]:
    if not isinstance(payload, list) or len(payload) > 200:
        raise AppError("Réponse Laz invalide.", status_code=503)
    allowed = _LIST_KEYS[kind]
    result = []
    for item in payload:
        if not isinstance(item, dict):
            raise AppError("Réponse Laz invalide.", status_code=503)
        result.append({key: _scalar(item[key]) for key in allowed if key in item})
    return result


def _record(payload: Any, kind: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise AppError("Réponse Laz invalide.", status_code=503)
    allowed = _DICT_KEYS[kind]
    result = {}
    for key in allowed:
        if key not in payload:
            continue
        if key == "rights":
            rights = payload[key]
            if rights is not None and not isinstance(rights, dict):
                raise AppError("Réponse Laz invalide.", status_code=503)
            result[key] = (
                {name: _scalar(value) for name, value in rights.items() if name in _RIGHTS_KEYS}
                if isinstance(rights, dict)
                else None
            )
        else:
            result[key] = _scalar(payload[key])
    return result


async def fetch_laz_metadata(
    base_url: str,
    api_key: str,
    path: str,
    *,
    kind: str,
    request_id: str | None = None,
) -> list[dict[str, Any]] | dict[str, Any]:
    """Appelle Laz et ne retourne que les champs autorisés par le contrat."""
    if not base_url.strip() or not api_key.strip():
        raise AppError("Control-plane Laz non configuré.", status_code=503)
    headers = {"X-Admin-Key": api_key.strip()}
    if request_id:
        headers["X-Request-ID"] = request_id
    try:
        async with httpx.AsyncClient(
            base_url=base_url.rstrip("/"), headers=headers, timeout=10.0
        ) as client:
            response = await client.get(f"{_BASE_PATH}{path}")
    except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPError) as exc:
        raise AppError("Control-plane Laz indisponible.", status_code=503) from exc
    if response.status_code == 404:
        raise AppError("Ressource Laz introuvable.", status_code=404)
    if response.status_code != 200:
        raise AppError("Control-plane Laz indisponible.", status_code=503)
    try:
        payload = response.json()
    except (TypeError, ValueError) as exc:
        raise AppError("Réponse Laz invalide.", status_code=503) from exc
    if kind in _LIST_KEYS:
        return _records(payload, kind)
    if kind in _DICT_KEYS:
        return _record(payload, kind)
    raise AppError("Type de métadonnées Laz invalide.", status_code=500)
