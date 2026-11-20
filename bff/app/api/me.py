"""Endpoint protégé /api/me."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.errors import UnauthorizedError
from app.security import current_session, require_session

router = APIRouter(tags=["identité"])


class MeResponse(BaseModel):
    id: str
    email: str
    display_name: str | None
    roles: list[str]


@router.get("/api/me", response_model=MeResponse)
async def me(request: Request) -> MeResponse:
    await current_session(request)
    context = require_session(request)
    services = request.app.state.services
    user = await services.admins.get_by_id(context.session.admin_user_id)
    if user is None or user["status"] != "active":
        raise UnauthorizedError(detail="Compte administrateur introuvable ou désactivé.")
    return MeResponse(
        id=str(user["id"]),
        email=user["email"],
        display_name=user["display_name"],
        roles=user["roles"],
    )
