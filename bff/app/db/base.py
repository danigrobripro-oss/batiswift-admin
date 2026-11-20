"""Base déclarative SQLAlchemy du BFF."""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base commune des modèles Admin."""
