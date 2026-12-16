"""Tests de la normalisation du DSN PostgreSQL vers asyncpg.

Uniquement des valeurs fictives : jamais d'URL ni de secret de production.
"""

from __future__ import annotations

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings


def _dsn(url: str) -> str | None:
    return Settings(database_url=url).database_dsn


def test_postgres_scheme_is_converted() -> None:
    assert (
        _dsn("postgres://user:secret@db.example:5432/admin")
        == "postgresql+asyncpg://user:secret@db.example:5432/admin"
    )


def test_postgresql_scheme_is_converted() -> None:
    assert (
        _dsn("postgresql://user:secret@db.example:5432/admin")
        == "postgresql+asyncpg://user:secret@db.example:5432/admin"
    )


def test_existing_asyncpg_scheme_is_preserved() -> None:
    dsn = "postgresql+asyncpg://user:secret@db.example:5432/admin"
    assert _dsn(dsn) == dsn


def test_no_query_url_is_unchanged_apart_from_scheme() -> None:
    dsn = _dsn("postgresql://user:secret@db.internal:5432/admin")
    assert dsn == "postgresql+asyncpg://user:secret@db.internal:5432/admin"
    assert "?" not in (dsn or "")


def test_sslmode_require_is_translated() -> None:
    dsn = _dsn(
        "postgresql://user:secret@db.example:5432/admin?sslmode=require"
    )
    assert dsn == (
        "postgresql+asyncpg://user:secret@db.example:5432/admin?ssl=require"
    )


@pytest.mark.parametrize(
    "mode", ["require", "verify-ca", "verify-full", "prefer", "disable", "allow"]
)
def test_all_usual_sslmodes_are_translated(mode: str) -> None:
    dsn = _dsn(f"postgresql://u:p@db.example:5432/db?sslmode={mode}")
    assert dsn == f"postgresql+asyncpg://u:p@db.example:5432/db?ssl={mode}"


def test_other_query_params_are_preserved_verbatim() -> None:
    dsn = _dsn(
        "postgresql://user:p%40ss@db.example:5432/admin"
        "?sslmode=require&application_name=batiswift-admin&connect_timeout=10"
    )
    assert dsn == (
        "postgresql+asyncpg://user:p%40ss@db.example:5432/admin"
        "?sslmode=require&application_name=batiswift-admin&connect_timeout=10"
    ).replace("sslmode=require", "ssl=require")


def test_existing_ssl_param_is_kept_and_sslmode_dropped() -> None:
    dsn = _dsn(
        "postgresql://u:p@db.example:5432/db?ssl=require&sslmode=verify-full"
    )
    assert dsn == "postgresql+asyncpg://u:p@db.example:5432/db?ssl=require"
    assert dsn.count("ssl=") == 1


def test_duplicate_ssl_params_are_deduplicated() -> None:
    dsn = _dsn("postgresql://u:p@db.example:5432/db?ssl=require&ssl=prefer")
    assert dsn == "postgresql+asyncpg://u:p@db.example:5432/db?ssl=require"


def test_unknown_sslmode_value_is_rejected() -> None:
    with pytest.raises(ValueError, match="sslmode"):
        _dsn("postgresql://u:p@db.example:5432/db?sslmode=bogus")


def test_empty_sslmode_value_is_rejected() -> None:
    with pytest.raises(ValueError, match="sslmode"):
        _dsn("postgresql://u:p@db.example:5432/db?sslmode=")


def test_credentials_host_port_and_database_are_preserved() -> None:
    dsn = _dsn(
        "postgres://batiswift:plx%2F%2Bsecret@pg.example.eu:5432/admin_db"
        "?sslmode=verify-full"
    )
    parsed = make_url(dsn or "")
    assert parsed.drivername == "postgresql+asyncpg"
    assert parsed.username == "batiswift"
    assert parsed.password == "plx/+secret"
    assert parsed.host == "pg.example.eu"
    assert parsed.port == 5432
    assert parsed.database == "admin_db"
    assert parsed.query["ssl"] == "verify-full"


def test_missing_database_url_returns_none() -> None:
    assert Settings().database_dsn is None
    assert Settings().database_configured is False


def test_dsn_is_accepted_by_sqlalchemy_asyncpg_dialect() -> None:
    """Le DSN normalisé doit produire des connect_args valides pour asyncpg."""
    dsn = _dsn(
        "postgres://u:p@db.example:5432/db?sslmode=require&application_name=bff"
    )
    engine = create_async_engine(make_url(dsn or ""))
    dialect = engine.dialect
    args, kwargs = dialect.create_connect_args(make_url(dsn or ""))
    assert args == []
    assert kwargs["host"] == "db.example"
    assert kwargs["port"] == 5432
    assert kwargs["user"] == "u"
    assert kwargs["password"] == "p"
    assert kwargs["database"] == "db"
    assert kwargs["ssl"] == "require"
    assert "sslmode" not in kwargs
    assert kwargs["application_name"] == "bff"


def test_sslmode_value_is_asyncpg_compatible() -> None:
    from asyncpg.connect_utils import SSLMode

    for mode in (
        "disable",
        "allow",
        "prefer",
        "require",
        "verify-ca",
        "verify-full",
    ):
        assert SSLMode.parse(mode) is not None
