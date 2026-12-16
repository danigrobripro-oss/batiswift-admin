"""Helpers for PostgreSQL integration tests isolated from shared schemas."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.config import Settings

_SCHEMA_PREFIX = "batiswift_admin_test_"
_SCHEMA_NAME = re.compile(r"^batiswift_admin_test_[0-9a-f]{32}$")


@dataclass(frozen=True)
class TemporarySchema:
    name: str
    oid: int
    owner_oid: int

    def __post_init__(self) -> None:
        quote_schema(self.name)
        if self.oid <= 0 or self.owner_oid <= 0:
            raise ValueError("Temporary schema identity is invalid.")


def quote_schema(name: str) -> str:
    """Accept only generated test schema names; reject public and arbitrary names."""
    if not _SCHEMA_NAME.fullmatch(name) or name == "public":
        raise ValueError("Refusing a schema name outside the temporary test namespace.")
    return f'"{name}"'


def schema_connect_args(schema: TemporarySchema) -> dict[str, dict[str, str]]:
    """Pin asyncpg sessions to the one generated test schema."""
    quote_schema(schema.name)
    return {"server_settings": {"search_path": schema.name}}


def may_drop_schema(
    schema: TemporarySchema,
    found_oid: int | None,
    found_owner_oid: int | None,
    current_owner_oid: int,
) -> bool:
    """Authorize cleanup only for the exact schema this fixture created."""
    quote_schema(schema.name)
    if found_oid is None:
        return False
    if (
        found_oid != schema.oid
        or found_owner_oid != schema.owner_oid
        or found_owner_oid != current_owner_oid
    ):
        raise RuntimeError("Refusing to drop a schema not owned by this test run.")
    return True


def create_schema_engine(database_url: str, schema: TemporarySchema) -> AsyncEngine:
    dsn = Settings(database_url=database_url).database_dsn
    if not dsn:
        raise RuntimeError("TEST_DATABASE_URL is required for PostgreSQL tests.")
    return create_async_engine(
        dsn,
        pool_pre_ping=True,
        connect_args=schema_connect_args(schema),
    )


async def assert_schema(connection: AsyncConnection, schema: TemporarySchema) -> None:
    current = (await connection.execute(text("SELECT current_schema()"))).scalar_one()
    if current != schema.name:
        raise RuntimeError("PostgreSQL connection escaped its temporary test schema.")


async def create_temporary_schema(database_url: str) -> TemporarySchema:
    """Create a fresh, owned schema; never adopt or clean up a pre-existing name."""
    name = f"{_SCHEMA_PREFIX}{uuid.uuid4().hex}"
    quoted = quote_schema(name)
    dsn = Settings(database_url=database_url).database_dsn
    if not dsn:
        raise RuntimeError("TEST_DATABASE_URL is required for PostgreSQL tests.")

    engine = create_async_engine(dsn, pool_pre_ping=True)
    try:
        async with engine.begin() as connection:
            existing = (
                await connection.execute(
                    text("SELECT oid FROM pg_namespace WHERE nspname = :name"),
                    {"name": name},
                )
            ).scalar_one_or_none()
            if existing is not None:
                raise RuntimeError("Generated test schema name already exists; refusing reuse.")

            owner_oid = (
                await connection.execute(
                    text("SELECT oid FROM pg_roles WHERE rolname = current_user")
                )
            ).scalar_one()
            await connection.exec_driver_sql(
                f"CREATE SCHEMA {quoted} AUTHORIZATION CURRENT_USER"
            )
            row = (
                await connection.execute(
                    text("SELECT oid, nspowner FROM pg_namespace WHERE nspname = :name"),
                    {"name": name},
                )
            ).one()
            schema = TemporarySchema(name, int(row.oid), int(row.nspowner))
            if schema.owner_oid != int(owner_oid):
                raise RuntimeError("Temporary test schema is not owned by the test role.")
            return schema
    finally:
        await engine.dispose()


async def drop_temporary_schema(database_url: str, schema: TemporarySchema) -> None:
    """Drop only the exact schema created by this run, after OID/owner checks."""
    quoted = quote_schema(schema.name)
    dsn = Settings(database_url=database_url).database_dsn
    if not dsn:
        raise RuntimeError("TEST_DATABASE_URL is required for PostgreSQL tests.")

    engine = create_async_engine(dsn, pool_pre_ping=True)
    try:
        async with engine.begin() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT oid, nspowner FROM pg_namespace "
                        "WHERE nspname = :name"
                    ),
                    {"name": schema.name},
                )
            ).one_or_none()
            if row is None:
                return
            current_owner_oid = (
                await connection.execute(
                    text("SELECT oid FROM pg_roles WHERE rolname = current_user")
                )
            ).scalar_one()
            if not may_drop_schema(
                schema, int(row.oid), int(row.nspowner), int(current_owner_oid)
            ):
                return
            # Deliberately omit CASCADE: cleanup must not remove dependencies
            # or objects outside the schema owned by this test run.
            await connection.exec_driver_sql(f"DROP SCHEMA {quoted}")
    finally:
        await engine.dispose()
