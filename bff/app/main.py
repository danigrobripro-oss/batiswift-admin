"""Fabrique d'application du BFF BâtiSwift Admin."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp

from app.agent import router as agent_router
from app.api.cockpit import router as cockpit_router
from app.api.health import router as health_router
from app.api.me import router as me_router
from app.api.providers import router as providers_router
from app.api.providers_catalog import router as catalog_router
from app.audit_checklist import router as audit_router
from app.auth.routes import router as auth_router
from app.auth.webauthn_routes import router as webauthn_router
from app.config import Settings, get_settings
from app.container import Services, build_services
from app.errors import register_exception_handlers
from app.logging import configure_logging
from app.security import set_session_cookies

logger = logging.getLogger("batiswift.bff")

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

_PRODUCTION_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
    "form-action 'self'"
)


class RequestContextMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        super().__init__(app)
        self._settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.error(
                "http_request_failed",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
                exc_info=True,
            )
            raise

        response.headers["X-Request-ID"] = request_id
        session_context = getattr(request.state, "session_context", None)
        rotated_token = getattr(session_context, "new_token", None)
        if (
            response.status_code < 400
            and session_context is not None
            and rotated_token
            and not getattr(request.state, "session_revoked", False)
        ):
            set_session_cookies(
                response,
                self._settings,
                rotated_token,
                str(session_context.session.id),
            )
        response.headers.setdefault("Cache-Control", "no-store")
        for name, value in _SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if self._settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
            response.headers.setdefault("Content-Security-Policy", _PRODUCTION_CSP)

        logger.info(
            "http_request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response


async def _verify_audit_guard(services: Services) -> None:
    async with services.engine.connect() as connection:
        enabled = await connection.scalar(
            text(
                "SELECT count(*) FROM pg_trigger "
                "WHERE tgrelid = to_regclass('admin_audit_log') "
                "AND tgname IN ('trg_admin_audit_immutable', 'trg_admin_audit_no_truncate') "
                "AND tgenabled IN ('O', 'A')"
            )
        )
    if enabled != 2:
        raise RuntimeError(
            "Protections d'audit absentes ou désactivées : démarrage refusé."
        )


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    resolved = settings or get_settings()
    configure_logging(resolved)
    resolved_services = services if services is not None else build_services(resolved)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if resolved.is_production and resolved_services is not None:
            await _verify_audit_guard(resolved_services)
        logger.info("bff_startup", extra={"event": "startup"})
        yield
        if resolved_services is not None and resolved_services.engine is not None:
            await resolved_services.engine.dispose()
        logger.info("bff_shutdown", extra={"event": "shutdown"})

    application = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        description="API interne du centre de pilotage BâtiSwift Admin.",
        docs_url="/docs" if resolved.docs_enabled else None,
        redoc_url="/redoc" if resolved.docs_enabled else None,
        openapi_url="/openapi.json" if resolved.docs_enabled else None,
        lifespan=lifespan,
    )
    application.state.settings = resolved
    application.state.services = resolved_services

    application.add_middleware(RequestContextMiddleware, settings=resolved)
    if resolved.allowed_origins_list:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=resolved.allowed_origins_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=[
                "Content-Type",
                "X-CSRF-Token",
                "X-Reauth-Token",
                "Authorization",
                "X-Request-ID",
            ],
            max_age=600,
        )
    if resolved.allowed_hosts_list:
        application.add_middleware(TrustedHostMiddleware, allowed_hosts=resolved.allowed_hosts_list)

    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(webauthn_router)
    application.include_router(me_router)
    application.include_router(cockpit_router)
    application.include_router(agent_router)
    application.include_router(audit_router)
    application.include_router(providers_router)
    application.include_router(catalog_router)
    return application


app = create_app()
