"""Sonde de vie du BFF.

``/healthz`` ne vérifie que le fonctionnement de l'application : aucune base de
données, aucun fournisseur, aucun appel réseau. Les futures sondes de
disponibilité (PostgreSQL, Keycloak, Render, Clever Cloud) seront ajoutées dans
des lots dédiés, avec leur propre route.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(tags=["système"])


class HealthResponse(BaseModel):
    """Réponse stable de la sonde de vie."""

    status: Literal["ok"] = "ok"
    service: str
    version: str
    environment: str
    timestamp: datetime


@router.get(
    "/healthz",
    response_model=HealthResponse,
    summary="Sonde de vie du BFF",
    description=(
        "Indique uniquement que le processus applicatif répond. "
        "Ne vérifie ni PostgreSQL, ni Keycloak, ni aucun service externe."
    ),
    responses={200: {"description": "Le BFF répond."}},
)
async def healthz(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    return HealthResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp=datetime.now(UTC),
    )
