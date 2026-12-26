"""Socle de l'agent IA (sans modèle)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request

from app.ai.registry import get_provider
from app.security import current_session, require_csrf, require_session

router = APIRouter(tags=["agent"])


@dataclass
class AgentEvent:
    id: str
    kind: str
    severity: str
    message: str
    status: str = "detected"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None


class AgentCore:
    def __init__(self) -> None:
        self.mode = "observer"
        self.events: list[AgentEvent] = []
        self.analyses: list[dict[str, Any]] = []

    def record_event(self, kind: str, severity: str, message: str) -> AgentEvent:
        # dedup: same kind+message active
        for e in self.events:
            if e.kind == kind and e.message == message and e.status != "resolved":
                return e
        ev = AgentEvent(
            id=f"{kind}-{len(self.events)}",
            kind=kind,
            severity=severity,
            message=message,
        )
        self.events.append(ev)
        return ev

    def resolve(self, event_id: str) -> bool:
        for e in self.events:
            if e.id == event_id and e.status != "resolved":
                e.status = "resolved"
                e.resolved_at = datetime.now(UTC)
                return True
        return False

    def manual_analyze(self, context: dict[str, Any]) -> dict[str, Any]:
        provider = get_provider()
        if provider is None:
            result = {
                "status": "disabled",
                "reason": "Modèle IA non configuré.",
                "trigger": "manual",
                "created_at": datetime.now(UTC).isoformat(),
            }
            self.analyses.append(result)
            return result
        # provider available but not called automatically in this increment
        result = {
            "status": "ready",
            "provider": provider.name,
            "model": provider.model,
            "trigger": "manual",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self.analyses.append(result)
        return result


_core = AgentCore()


@router.get("/api/agent/status")
async def agent_status(request: Request) -> dict[str, Any]:
    await current_session(request)
    require_session(request)
    return {
        "mode": _core.mode,
        "events_count": len(_core.events),
        "analyses_count": len(_core.analyses),
        "model_integrated": False,
    }


@router.get("/api/agent/events")
async def agent_events(request: Request) -> dict[str, Any]:
    await current_session(request)
    require_session(request)
    return {
        "events": [
            {
                "id": e.id,
                "kind": e.kind,
                "severity": e.severity,
                "message": e.message,
                "status": e.status,
                "created_at": e.created_at.isoformat(),
            }
            for e in _core.events
        ]
    }


@router.post("/api/agent/analyze")
async def agent_analyze(request: Request) -> dict[str, Any]:
    await current_session(request)
    context = require_session(request)
    require_csrf(request, context)
    return _core.manual_analyze({})
