"""Préparation de contexte pour l'agent (lecture seule)."""

from __future__ import annotations

from typing import Any


def build_context(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    ctx: dict[str, Any] = {"kind": kind}
    for key in ("finance", "commercial", "infrastructure", "providers"):
        if key in data:
            ctx[key] = data[key]
    # mark missing
    ctx["missing"] = [k for k in ("finance", "commercial") if k not in ctx]
    return ctx
