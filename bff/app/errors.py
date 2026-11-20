"""Gestion centralisée des erreurs du BFF.

Toutes les erreurs HTTP sont renvoyées au format ``application/problem+json``
(RFC 7807) avec un identifiant de requête. Les traces techniques et les valeurs
d'entrée ne sont jamais exposées au client.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("batiswift.bff.errors")

PROBLEM_CONTENT_TYPE = "application/problem+json"
PROBLEM_TYPE_BASE = "https://batiswift.example/problems"

_TITLES = {
    400: "Requête invalide",
    401: "Authentification requise",
    403: "Accès refusé",
    404: "Ressource introuvable",
    405: "Méthode non autorisée",
    409: "Conflit",
    422: "Données invalides",
    429: "Trop de requêtes",
    500: "Erreur interne",
    503: "Service indisponible",
}


class AppError(Exception):
    """Erreur applicative portant son statut HTTP et son titre."""

    status_code = 500
    title = "Erreur interne"
    detail = "Une erreur interne est survenue."

    def __init__(
        self,
        detail: str | None = None,
        *,
        title: str | None = None,
        status_code: int | None = None,
    ) -> None:
        if detail is not None:
            self.detail = detail
        if title is not None:
            self.title = title
        if status_code is not None:
            self.status_code = status_code
        super().__init__(self.detail)


class NotFoundError(AppError):
    status_code = 404
    title = "Ressource introuvable"
    detail = "La ressource demandée n'existe pas."


class UnauthorizedError(AppError):
    status_code = 401
    title = "Authentification requise"
    detail = "Une authentification valide est requise."


class ForbiddenError(AppError):
    status_code = 403
    title = "Accès refusé"
    detail = "Vous n'êtes pas autorisé à effectuer cette action."


class ServiceUnavailableError(AppError):
    status_code = 503
    title = "Service indisponible"
    detail = "Le service est temporairement indisponible."


def _request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", None)
    return str(value) if value else "-"


def problem_response(
    request: Request,
    *,
    status_code: int,
    title: str,
    detail: str,
    type_slug: str = "about:blank",
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    """Construit une réponse problème conforme au minimum RFC 7807."""
    payload: dict[str, Any] = {
        "type": "about:blank" if type_slug == "about:blank" else f"{PROBLEM_TYPE_BASE}/{type_slug}",
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": request.url.path,
        "request_id": _request_id(request),
    }
    if extra:
        payload.update(extra)

    response = JSONResponse(
        status_code=status_code, content=payload, media_type=PROBLEM_CONTENT_TYPE
    )
    request_id = payload["request_id"]
    if request_id != "-":
        response.headers["X-Request-ID"] = str(request_id)
    return response


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    error = exc if isinstance(exc, AppError) else AppError()
    if error.status_code >= 500:
        logger.error(
            "application_error",
            extra={"request_id": _request_id(request), "path": request.url.path},
            exc_info=(type(exc), exc, exc.__traceback__),
        )
    return problem_response(
        request,
        status_code=error.status_code,
        title=error.title,
        detail=error.detail,
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    errors: list[dict[str, Any]] = []
    if isinstance(exc, RequestValidationError):
        for item in exc.errors():
            errors.append(
                {
                    "loc": list(item.get("loc", [])),
                    "msg": str(item.get("msg", "")),
                    "type": str(item.get("type", "")),
                }
            )
    return problem_response(
        request,
        status_code=422,
        title="Données invalides",
        detail="La requête contient des données invalides.",
        type_slug="validation-error",
        extra={"errors": errors},
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    status_code = 500
    detail = "Une erreur est survenue."
    headers: dict[str, str] | None = None

    if isinstance(exc, StarletteHTTPException):
        status_code = exc.status_code
        if isinstance(exc.detail, str) and exc.status_code < 500:
            detail = exc.detail
        if exc.headers:
            headers = dict(exc.headers)

    response = problem_response(
        request,
        status_code=status_code,
        title=_TITLES.get(status_code, "Erreur HTTP"),
        detail=detail,
        type_slug=f"http-{status_code}",
    )
    if headers:
        response.headers.update(headers)
    return response


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled_exception",
        extra={"request_id": _request_id(request), "path": request.url.path},
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return problem_response(
        request,
        status_code=500,
        title="Erreur interne",
        detail="Une erreur interne est survenue.",
        type_slug="internal-error",
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Branche tous les gestionnaires d'erreurs sur l'application."""
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
