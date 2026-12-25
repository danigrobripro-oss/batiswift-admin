"""Routes BâtiAdmin vers le control-plane Laz.

Lecture de métadonnées de gouvernance (rôles admin et admin_read) et mutation
administrative bornée de l'accès (rôle admin uniquement, CSRF, confirmation,
journalisation). Aucune donnée métier privée n'est exposée et aucune mutation
d'entitlements n'est proxyfiée : le registre central Laz reste la source de
vérité des droits.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.audit import AuditEntry
from app.auth.tokens import verify_reauth_token
from app.errors import AppError, ForbiddenError, ServiceUnavailableError
from app.providers.laz import fetch_laz_metadata, patch_laz_access
from app.security import client_ip, current_session, require_csrf, require_session

router = APIRouter(prefix="/api/admin/laz", tags=["Administration Laz"])
_COMPANY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Rôles gérables via le control-plane Laz (owner exclu, comme côté Laz).
_ALLOWED_MANAGED_ROLES = {"admin", "manager", "member"}


class LazAccessPatch(BaseModel):
    """Corps de la mutation d'accès Laz (au moins un champ requis)."""

    role: str | None = None
    is_active: bool | None = None


def _company_segment(company_id: str) -> str:
    if not _COMPANY_ID_PATTERN.fullmatch(company_id):
        raise AppError("Identifiant entreprise invalide.", status_code=400)
    return company_id


def _membership_segment(membership_id: str) -> str:
    if not _COMPANY_ID_PATTERN.fullmatch(membership_id):
        raise AppError("Identifiant d'appartenance invalide.", status_code=400)
    return membership_id


def _require_laz_reauth(request: Request, context) -> None:
    settings = request.app.state.settings
    token = request.headers.get("X-Reauth-Token", "").strip()
    key = settings.csrf_key
    if (
        not token
        or key is None
        or not verify_reauth_token(
            key.get_secret_value(),
            str(context.session.admin_user_id),
            token,
        )
    ):
        raise ForbiddenError(
            detail="Réauthentification récente requise pour modifier l'accès Laz."
        )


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


async def _record_laz_audit(request: Request, context, result: str, membership_id: str) -> None:
    services = getattr(request.app.state, "services", None)
    audit = getattr(services, "audit", None) if services is not None else None
    if audit is None:
        return
    await audit.record(
        AuditEntry(
            admin_user_id=context.session.admin_user_id,
            action="laz.access.update",
            result=result,
            target_type="laz_membership",
            target_id=membership_id,
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )


@router.patch("/companies/{company_id}/access/{membership_id}")
async def laz_update_company_access(
    company_id: str,
    membership_id: str,
    payload: LazAccessPatch,
    request: Request,
):
    """Mutation bornée de l'accès Laz, réservée au rôle admin.

    Exige la session admin, un jeton CSRF valide, une réauthentification récente
    (``X-Reauth-Token``) et l'en-tête ``X-Admin-Confirm: confirm``. Chaque
    tentative aboutie ou refusée est journalisée dans le audit log append-only du BFF.
    """
    company = _company_segment(company_id)
    membership = _membership_segment(membership_id)
    await current_session(request)
    context = require_session(request)
    try:
        roles = getattr(request.state, "session_roles", set())
        if "admin" not in roles:
            raise ForbiddenError(detail="Le rôle ne permet pas de modifier l'accès Laz.")
        require_csrf(request, context)
        _require_laz_reauth(request, context)
        if payload.role is None and payload.is_active is None:
            raise AppError("Au moins un champ 'role' ou 'is_active' est requis.", status_code=400)
        if payload.role is not None and payload.role not in _ALLOWED_MANAGED_ROLES:
            raise AppError(
                "Rôle non autorisé : seuls admin, manager et member sont gérables via Laz.",
                status_code=400,
            )
        confirmation = request.headers.get("X-Admin-Confirm", "").strip().lower()
        if confirmation != "confirm":
            raise AppError(
                "En-tête 'X-Admin-Confirm: confirm' requis pour cette mutation sensible.",
                status_code=400,
            )
        base_url, api_key = _configuration(request)
        body = {
            key: value
            for key, value in {"role": payload.role, "is_active": payload.is_active}.items()
            if value is not None
        }
        result = await patch_laz_access(
            base_url,
            api_key,
            company,
            membership,
            body,
            request_id=getattr(request.state, "request_id", None),
        )
    except AppError:
        await _record_laz_audit(request, context, "denied", membership)
        raise
    await _record_laz_audit(request, context, "success", membership)
    return result
