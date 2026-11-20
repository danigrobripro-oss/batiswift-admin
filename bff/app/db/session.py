"""Connexion PostgreSQL Admin du BFF.

La base est indépendante de la marketplace : aucune table ni clé étrangère
inter-bases n'est créée ici.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings


def build_engine(settings: Settings) -> AsyncEngine | None:
    dsn = settings.database_dsn
    if not dsn:
        return None
    return create_async_engine(dsn, pool_pre_ping=True, pool_size=5, max_overflow=5)


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
