"""Moteur de décision de l'agent (sans IA)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SEVERITY_ORDER = {"information": 0, "warning": 1, "important": 2, "critical": 3}


@dataclass
class Decision:
    should_analyze: bool
    reason: str
    severity: str


class DecisionEngine:
    def __init__(self, max_analyses_per_period: int = 10, max_context_chars: int = 4000) -> None:
        self.max_analyses = max_analyses_per_period
        self.max_context_chars = max_context_chars
        self.analyzed_keys: set[str] = set()
        self.analysis_count = 0

    def classify(self, event: dict[str, Any]) -> str:
        sev = (event.get("severity") or "information").lower()
        if sev not in SEVERITY_ORDER:
            sev = "information"
        return sev

    def should_analyze(self, event: dict[str, Any], provider_available: bool) -> Decision:
        severity = self.classify(event)
        if severity in ("information", "warning"):
            return Decision(False, "severity_below_threshold", severity)
        if not provider_available:
            return Decision(False, "no_provider", severity)
        if self.analysis_count >= self.max_analyses:
            return Decision(False, "limit_reached", severity)
        key = f"{event.get('kind')}:{event.get('message')}"
        if key in self.analyzed_keys:
            return Decision(False, "already_analyzed", severity)
        self.analyzed_keys.add(key)
        self.analysis_count += 1
        return Decision(True, "eligible", severity)

    def prepare_context(self, data: dict[str, Any]) -> dict[str, Any]:
        # limit keys and truncate
        ctx: dict[str, Any] = {}
        for k, v in data.items():
            if isinstance(v, str) and len(v) > self.max_context_chars:
                v = v[: self.max_context_chars]
            ctx[k] = v
        return ctx

    def resolve_event(self, key: str) -> None:
        self.analyzed_keys.discard(key)
