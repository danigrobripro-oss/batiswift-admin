"""Interface commune des fournisseurs IA."""

from __future__ import annotations

from typing import Any, Protocol


class AIProvider(Protocol):
    name: str
    model: str

    async def complete(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        """Return dict with keys: text, tokens_in, tokens_out, cost (or None), error."""
        ...
