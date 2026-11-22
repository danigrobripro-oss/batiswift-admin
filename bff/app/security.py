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


async def current_session(request: Request) -> SessionContext | None:
    services = getattr(request.app.state, "services", None)
    if services is None:
        return None
    raw = request.cookies.get(request.app.state.settings.session_cookie_name)
    if not raw:
        return None
    context = await services.sessions.resolve(raw)
    if context is not None:
        request.state.session_context = context
    return context


def require_session(request: Request) -> SessionContext:
    context = getattr(request.state, "session_context", None)
    if context is None:
        raise UnauthorizedError()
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
