"""Registre de fournisseurs IA (configuration par environnement)."""

from __future__ import annotations

import os

from app.ai.interface import AIProvider
from app.ai.openai_compat import OpenAICompatibleProvider


def get_provider() -> AIProvider | None:
    provider = os.getenv("AI_PROVIDER")
    model = os.getenv("AI_MODEL")
    base_url = os.getenv("AI_BASE_URL")
    api_key = os.getenv("AI_API_KEY")
    if not (provider and model and base_url and api_key):
        return None
    if provider.lower() in ("openai", "mistral", "deepseek", "groq", "openai-compatible"):
        return OpenAICompatibleProvider(provider, model, base_url, api_key)
    return None
