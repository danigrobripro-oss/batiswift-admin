"""Routes BâtiAdmin vers le control-plane Laz en lecture seule."""
from __future__ import annotations

import re

from fastapi import APIRouter, Request

from app.errors import AppError, ForbiddenError, ServiceUnavailableError
from app.providers.laz import fetch_laz_metadata
from app.security import current_session, require_session

router = APIRouter(prefix="/api/admin/laz", tags=["Administration Laz"])
_COMPANY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _company_segment(company_id: str) -> str:
    if not _COMPANY_ID_PATTERN.fullmatch(company_id):
        raise AppError("Identifiant entreprise invalide.", status_code=400)
    return company_id


async def _authorize(request: Request) -> None:
    await current_session(request)
    require_session(request)
    roles = getattr(request.state, "session_roles", set())
    if not roles.intersection({"admin", "admin_read"}):
        raise ForbiddenError(detail="Le rôle ne permet pas de consulter Laz.")


def _configuration(request: Request) -> tuple[str, str]:
    settings = request.app.state.settings
    base_url = settings.laz_api_url or ""
    secret = settings.laz_admin_api_key
    api_key = secret.get_secret_value() if secret else ""
    if not base_url.strip() or not api_key.strip():
        raise ServiceUnavailableError(detail="Control-plane Laz non configuré.")
    return base_url, api_key


async def _metadata(request: Request, path: str, kind: str):
    await _authorize(request)
    base_url, api_key = _configuration(request)
    return await fetch_laz_metadata(
        base_url,
        api_key,
        path,
        kind=kind,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/companies")
async def laz_companies(request: Request):
    return await _metadata(request, "/companies", "companies")


@router.get("/companies/{company_id}/access")
async def laz_company_access(company_id: str, request: Request):
    return await _metadata(
        request,
        f"/companies/{_company_segment(company_id)}/access",
        "access",
    )


@router.get("/companies/{company_id}/entitlements")
async def laz_company_entitlements(company_id: str, request: Request):
    return await _metadata(
        request,
        f"/companies/{_company_segment(company_id)}/entitlements",
        "entitlements",
    )


@router.get("/health")
async def laz_health(request: Request):
    return await _metadata(request, "/health", "health")


@router.get("/integrations")
async def laz_integrations(request: Request):
    return await _metadata(request, "/integrations", "integrations")
