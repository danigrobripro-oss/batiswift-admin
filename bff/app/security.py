"""Cookies, session courante et protection CSRF."""

from __future__ import annotations

from datetime import timedelta

from fastapi import Request, Response

from app.auth.session import SessionContext
from app.auth.tokens import issue_csrf, verify_csrf
from app.config import Settings
from app.errors import ForbiddenError, ServiceUnavailableError, UnauthorizedError


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _path_matches(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


async def current_session(request: Request) -> SessionContext | None:
    services = getattr(request.app.state, "services", None)
    if services is None:
        return None
    raw = request.cookies.get(request.app.state.settings.session_cookie_name)
    if not raw:
        return None
    context = await services.sessions.resolve(raw)
    if context is not None:
        admin = await services.admins.get_by_id(context.session.admin_user_id)
        if not admin or admin.get("status") != "active":
            await services.sessions.revoke(context.session.id)
            return None
        request.state.session_context = context
        request.state.session_roles = set((admin or {}).get("roles", []))
    return context


def require_session(request: Request) -> SessionContext:
    context = getattr(request.state, "session_context", None)
    if context is None:
        raise UnauthorizedError()
    roles = getattr(request.state, "session_roles", set())
    path = request.url.path
    method = request.method.upper()

    # Le rôle finance est en lecture seule et limité aux données financières.
    finance_paths = (
        "/api/finance",
        "/api/providers/stripe",
        "/api/providers/clevercloud",
        "/api/providers/mistral",
        "/api/admin/stripe",
        "/api/commercial",
    )
    pii_paths = (
        "/api/me",
        "/api/audit/checklist",
        "/auth/webauthn/devices",
        "/auth/recovery/status",
    )
    read_paths = (
        "/api/me",
        "/api/agent/status",
        "/api/agent/events",
        "/api/catalog/providers",
        "/api/catalog/active",
        "/api/catalog/switching-guide",
        "/api/catalog/categories",
        "/api/admin/laz",
    )
    # Ces routes agissent uniquement sur le compte de la session courante.
    # Leurs contrôles propres (CSRF, propriété du passkey et step-up) restent
    # obligatoires dans les routes ; ils ne doivent pas être bloqués par le rôle.
    self_service_paths = (
        "/auth/webauthn/register-options",
        "/auth/webauthn/register-verify",
        "/auth/webauthn/devices",
        "/auth/webauthn/reauth-options",
        "/auth/webauthn/reauth-verify",
        "/auth/recovery/generate",
        "/auth/recovery/status",
    )
    if "admin" not in roles:
        self_service = _path_matches(path, self_service_paths)
        if (
            method not in {"GET", "HEAD", "OPTIONS"}
            and path != "/auth/logout"
            and not self_service
        ):
            raise ForbiddenError(detail="Seul le rôle administrateur peut modifier ces données.")
        allowed = path == "/auth/logout" or self_service
        if "admin_finance" in roles:
            allowed = allowed or _path_matches(path, finance_paths)
        if "admin_pii" in roles:
            allowed = allowed or _path_matches(path, pii_paths)
        if "admin_read" in roles:
            allowed = allowed or _path_matches(path, read_paths)
        if not allowed:
            raise ForbiddenError(detail="Votre rôle ne permet pas de consulter cette ressource.")
    return context


def require_csrf(request: Request, context: SessionContext) -> None:
    settings: Settings = request.app.state.settings
    if settings.csrf_key is None:
        raise ServiceUnavailableError(detail="Protection CSRF non configurée.")
    provided = request.headers.get("X-CSRF-Token", "")
    if not provided:
        raise ForbiddenError(detail="En-tête X-CSRF-Token manquant.")
    if not verify_csrf(settings.csrf_key.get_secret_value(), str(context.session.id), provided):
        raise ForbiddenError(detail="Jeton CSRF invalide ou expiré.")


def set_session_cookies(
    response: Response, settings: Settings, raw_token: str, session_id: str
) -> None:
    max_age = int(timedelta(hours=settings.session_ttl_hours).total_seconds())
    response.set_cookie(
        settings.session_cookie_name,
        raw_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    assert settings.csrf_key is not None
    response.set_cookie(
        settings.csrf_cookie_name,
        issue_csrf(settings.csrf_key.get_secret_value(), session_id),
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookies(response: Response, settings: Settings) -> None:
    for name in (settings.session_cookie_name, settings.csrf_cookie_name):
        response.delete_cookie(name, path="/")
