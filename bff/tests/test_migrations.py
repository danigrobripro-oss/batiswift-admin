"""PostgreSQL migration checks confined to a unique temporary schema."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from _postgres_isolation import (
    TemporarySchema,
    assert_schema,
    create_schema_engine,
    create_temporary_schema,
    drop_temporary_schema,
    quote_schema,
)

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
ALEMBIC_CONFIG = Path(__file__).resolve().parents[1] / "alembic.ini"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL absent : test PostgreSQL ignoré"
)


@pytest.fixture()
def isolated_schema():
    schema = asyncio.run(create_temporary_schema(TEST_DATABASE_URL))
    try:
        yield schema
    finally:
        _cleanup_migration_schema(schema)


def _cleanup_migration_schema(schema: TemporarySchema) -> None:
    async def current_revision() -> str | None:
        engine = create_schema_engine(TEST_DATABASE_URL, schema)
        try:
            async with engine.connect() as connection:
                await assert_schema(connection, schema)
                exists = (
                    await connection.execute(text("SELECT to_regclass('alembic_version')"))
                ).scalar_one_or_none()
                if exists is None:
                    return None
                return (
                    await connection.execute(
                        text("SELECT version_num FROM alembic_version LIMIT 1")
                    )
                ).scalar_one_or_none()
        finally:
            await engine.dispose()

    revision = asyncio.run(current_revision())
    if revision:
        _alembic(schema, "downgrade", "base")

    remaining = asyncio.run(_tables(schema))
    if remaining == {"alembic_version"}:
        async def remove_empty_version_table() -> None:
            engine = create_schema_engine(TEST_DATABASE_URL, schema)
            try:
                async with engine.begin() as connection:
                    await assert_schema(connection, schema)
                    await connection.exec_driver_sql(
                        f"DROP TABLE {quote_schema(schema.name)}.alembic_version"
                    )
            finally:
                await engine.dispose()

        asyncio.run(remove_empty_version_table())
        remaining = asyncio.run(_tables(schema))
    if remaining:
        raise RuntimeError(
            "Temporary schema still contains unrecognized tables; refusing to drop it."
        )
    asyncio.run(drop_temporary_schema(TEST_DATABASE_URL, schema))


def _alembic(schema: TemporarySchema, *args: str) -> None:
    async def run() -> None:
        engine = create_schema_engine(TEST_DATABASE_URL, schema)
        try:
            async with engine.begin() as connection:
                await assert_schema(connection, schema)

                def invoke(sync_connection) -> None:
                    config = Config(str(ALEMBIC_CONFIG))
                    config.attributes["connection"] = sync_connection
                    action, *action_args = args
                    getattr(command, action)(config, *action_args)

                await connection.run_sync(invoke)
        finally:
            await engine.dispose()

    asyncio.run(run())


async def _tables(schema: TemporarySchema) -> set[str]:
    engine = create_schema_engine(TEST_DATABASE_URL, schema)
    try:
        async with engine.connect() as connection:
            await assert_schema(connection, schema)
            rows = await connection.execute(
                text(
                    "select tablename from pg_tables "
                    "where schemaname = current_schema()"
                )
            )
            return set(rows.scalars().all())
    finally:
        await engine.dispose()


async def _audit_triggers(schema: TemporarySchema) -> set[str]:
    engine = create_schema_engine(TEST_DATABASE_URL, schema)
    try:
        async with engine.connect() as connection:
            await assert_schema(connection, schema)
            rows = await connection.execute(
                text(
                    "select t.tgname from pg_trigger t "
                    "join pg_class c on c.oid = t.tgrelid "
                    "join pg_namespace n on n.oid = c.relnamespace "
                    "where n.nspname = current_schema() "
                    "and c.relname = 'admin_audit_log' "
                    "and t.tgname in ("
                    "'trg_admin_audit_immutable', 'trg_admin_audit_no_truncate') "
                    "and t.tgenabled = 'O' and not t.tgisinternal"
                )
            )
            return set(rows.scalars().all())
    finally:
        await engine.dispose()


async def _audit_table_privileges(schema: TemporarySchema) -> set[str]:
    engine = create_schema_engine(TEST_DATABASE_URL, schema)
    try:
        async with engine.connect() as connection:
            await assert_schema(connection, schema)
            rows = await connection.execute(
                text(
                    "select privilege "
                    "from unnest(array['INSERT','UPDATE','DELETE','TRUNCATE']) "
                    "as p(privilege) "
                    "where has_table_privilege(current_user, "
                    "to_regclass('admin_audit_log'), privilege)"
                )
            )
            return set(rows.scalars().all())
    finally:
        await engine.dispose()


async def _audit_mutation_blocked(schema: TemporarySchema, sql: str) -> bool:
    engine = create_schema_engine(TEST_DATABASE_URL, schema)
    try:
        async with engine.connect() as connection:
            await assert_schema(connection, schema)
            try:
                await connection.execute(text(sql))
                await connection.commit()
                return False
            except DBAPIError:
                await connection.rollback()
                return True
    finally:
        await engine.dispose()


def test_migrations_apply_and_revert(isolated_schema: TemporarySchema) -> None:
    _alembic(isolated_schema, "upgrade", "head")

    tables = asyncio.run(_tables(isolated_schema))
    assert {
        "admin_user",
        "admin_role",
        "admin_user_role",
        "admin_session",
        "oidc_login_attempt",
        "admin_audit_log",
    }.issubset(tables)

    _alembic(isolated_schema, "downgrade", "base")
    remaining = asyncio.run(_tables(isolated_schema))
    assert "admin_session" not in remaining


def test_audit_table_rejects_update_delete_and_truncate(
    isolated_schema: TemporarySchema,
) -> None:
    _alembic(isolated_schema, "upgrade", "head")

    assert asyncio.run(_audit_triggers(isolated_schema)) == {
        "trg_admin_audit_immutable",
        "trg_admin_audit_no_truncate",
    }
    assert asyncio.run(_audit_table_privileges(isolated_schema)) == {
        "INSERT",
        "UPDATE",
        "DELETE",
        "TRUNCATE",
    }

    async def insert_audit_row() -> None:
        engine = create_schema_engine(TEST_DATABASE_URL, isolated_schema)
        try:
            async with engine.begin() as connection:
                await assert_schema(connection, isolated_schema)
                await connection.execute(
                    text(
                        "insert into admin_audit_log(action,result,entry_hmac) "
                        "values ('test','success','abc')"
                    )
                )
        finally:
            await engine.dispose()

    asyncio.run(insert_audit_row())
    for sql in (
        "update admin_audit_log set result='x'",
        "delete from admin_audit_log",
        "truncate table admin_audit_log",
    ):
        assert asyncio.run(_audit_mutation_blocked(isolated_schema, sql)), sql

    async def remaining_audit_rows() -> int:
        engine = create_schema_engine(TEST_DATABASE_URL, isolated_schema)
        try:
            async with engine.connect() as connection:
                await assert_schema(connection, isolated_schema)
                return (
                    await connection.execute(
                        text("select count(*) from admin_audit_log")
                    )
                ).scalar_one()
        finally:
            await engine.dispose()

    assert asyncio.run(remaining_audit_rows()) == 1
