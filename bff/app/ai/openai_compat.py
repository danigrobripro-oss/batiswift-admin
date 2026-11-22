"""Adaptateur compatible OpenAI Chat Completions (lecture/analyse uniquement)."""

from __future__ import annotations

from typing import Any

import httpx


class OpenAICompatibleProvider:
    def __init__(self, name: str, model: str, base_url: str, api_key: str) -> None:
        self.name = name
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    async def complete(self, prompt: str, context: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions", json=payload, headers=headers
                )
                resp.raise_for_status()
                data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            text = (choice.get("message") or {}).get("content")
            usage = data.get("usage") or {}
            return {
                "text": text,
                "tokens_in": usage.get("prompt_tokens"),
                "tokens_out": usage.get("completion_tokens"),
                "cost": None,
                "error": None,
            }
        except Exception as exc:
            return {
                "text": None,
                "tokens_in": None,
                "tokens_out": None,
                "cost": None,
                "error": type(exc).__name__,
            }
