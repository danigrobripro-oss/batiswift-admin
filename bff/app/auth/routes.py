"""Routes OIDC : login, callback, logout."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.audit import AuditEntry
from app.auth.oidc import MfaRequiredError, OidcError
from app.auth.tokens import issue_csrf
from app.errors import ForbiddenError, ServiceUnavailableError, UnauthorizedError
from app.security import (
    clear_session_cookies,
    client_ip,
    current_session,
    require_csrf,
    require_session,
    set_session_cookies,
)

router = APIRouter(tags=["authentification"])

_COOKIE_MAX_AGE = 300


def _signer(request: Request) -> URLSafeTimedSerializer:
    settings = request.app.state.settings
    assert settings.session_secret is not None
    return URLSafeTimedSerializer(settings.session_secret.get_secret_value(), salt="bsadmin-oidc")


def _safe_return_to(value: str | None) -> str:
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/"
    return value


def _require_services(request: Request):
    services = request.app.state.services
    if services is None:
        raise ServiceUnavailableError(detail="Authentification non configurée sur cette instance.")
    return services


@router.get("/auth/login")
async def login(request: Request) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings

    start = await services.attempts.start(
        return_to=_safe_return_to(request.query_params.get("next")),
        ip=client_ip(request),
    )
    await services.oidc.metadata()
    url = services.oidc.authorize_url(
        state=start.state, nonce=start.nonce, code_challenge=start.code_challenge
    )
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        settings.oidc_cookie_name,
        _signer(request).dumps({"attempt": start.attempt_id}),
        max_age=_COOKIE_MAX_AGE,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/auth/callback")
async def callback(request: Request) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings

    cookie = request.cookies.get(settings.oidc_cookie_name)
    if not cookie:
        raise UnauthorizedError(detail="Tentative de connexion absente.")
    try:
        payload = _signer(request).loads(cookie, max_age=_COOKIE_MAX_AGE)
    except BadSignature as exc:
        raise UnauthorizedError(detail="Tentative de connexion invalide.") from exc

    state = request.query_params.get("state", "")
    code = request.query_params.get("code", "")
    if not state or not code:
        raise UnauthorizedError(detail="Réponse du fournisseur incomplète.")

    consumed = await services.attempts.consume(payload.get("attempt", ""), state)
    if consumed is None:
        raise UnauthorizedError(detail="Tentative expirée ou déjà utilisée.")

    try:
        tokens = await services.oidc.exchange_code(code, consumed.code_verifier)
        claims = await services.oidc.validate_id_token(
            tokens["id_token"], nonce_hash=consumed.nonce_hash
        )
    except MfaRequiredError:
        await services.audit.record(
            AuditEntry(
                admin_user_id=None,
                action="auth.login",
                result="denied_mfa",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise ForbiddenError(detail="Authentification multifacteur non démontrée.") from None
    except OidcError as exc:
        raise UnauthorizedError(detail=exc.detail) from None

    admin = await services.admins.get_by_sub(str(claims.get("sub")))
    if admin is None or admin["status"] != "active":
        await services.audit.record(
            AuditEntry(
                admin_user_id=None,
                action="auth.login",
                result="denied_unknown_account",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise ForbiddenError(detail="Compte administrateur non autorisé.")

    raw_token, record = await services.sessions.create(
        admin["id"],
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        oidc_sid=claims.get("sid"),
    )
    await services.admins.mark_login(admin["id"], record.created_at)
    await services.audit.record(
        AuditEntry(
            admin_user_id=admin["id"],
            action="auth.login",
            result="success",
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )

    destination = consumed.return_to
    if settings.frontend_url:
        destination = f"{settings.frontend_url.rstrip('/')}{consumed.return_to}"
    response = RedirectResponse(destination, status_code=302)
    set_session_cookies(response, settings, raw_token, str(record.id))
    response.delete_cookie(
        settings.oidc_cookie_name, path="/", secure=settings.cookie_secure
    )
    return response


@router.get("/auth/csrf")
async def csrf_token(request: Request) -> Response:
    """Émet un jeton CSRF lié à la session pour le frontend cross-origin."""
    await current_session(request)
    context = require_session(request)
    settings = request.app.state.settings
    if settings.csrf_key is None:
        raise ServiceUnavailableError(detail="Protection CSRF non configurée.")
    response = JSONResponse(
        {"token": issue_csrf(settings.csrf_key.get_secret_value(), str(context.session.id))}
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/auth/logout")
async def logout(request: Request) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings

    await current_session(request)
    context = require_session(request)
    require_csrf(request, context)

    await services.sessions.revoke(context.session.id)
    request.state.session_revoked = True
    await services.audit.record(
        AuditEntry(
            admin_user_id=context.session.admin_user_id,
            action="auth.logout",
            result="success",
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )
    response = Response(status_code=204)
    clear_session_cookies(response, settings)
    return response
