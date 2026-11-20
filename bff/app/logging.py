"""Journalisation structurée (JSON) du BFF.

Chaque ligne de journal est un objet JSON exploitable par un agrégateur.
Aucun secret ni donnée personnelle ne doit être transmis via ``extra``.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from app.config import Settings

_EXTRA_FIELDS = ("event", "method", "path", "status", "duration_ms")

_HANDLER_MARKER = "_batiswift_json_handler"


class JsonFormatter(logging.Formatter):
    """Formate un enregistrement de journal en une ligne JSON."""

    def __init__(self, *, environment: str) -> None:
        super().__init__()
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "environment": self._environment,
        }

        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id

        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    """Installe le formateur JSON une seule fois par processus."""
    root = logging.getLogger()
    root.setLevel(settings.log_level)

    for handler in root.handlers:
        if getattr(handler, _HANDLER_MARKER, False):
            return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(environment=settings.app_env))
    setattr(handler, _HANDLER_MARKER, True)
    root.addHandler(handler)

    # Uvicorn journalise via son propre formateur : on le branche sur le nôtre.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
