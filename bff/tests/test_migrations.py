"""Tests d'intégration des migrations sur PostgreSQL réel.

Nécessite TEST_DATABASE_URL ; ignoré explicitement sinon.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import asyncpg
import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL absent : test PostgreSQL ignoré"
)


def _dsn() -> str:
    return TEST_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")


async def _reset_schema() -> None:
    connection = await asyncpg.connect(_dsn())
    try:
        await connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    finally:
        await connection.close()


def _alembic(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DATABASE_URL"] = TEST_DATABASE_URL
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


async def _tables() -> set[str]:
    connection = await asyncpg.connect(_dsn())
    try:
        rows = await connection.fetch(
            "select tablename from pg_tables where schemaname='public'"
        )
        return {row["tablename"] for row in rows}
    finally:
        await connection.close()


def test_migrations_apply_and_revert() -> None:
    asyncio.run(_reset_schema())

    upgrade = _alembic("upgrade", "head")
    assert upgrade.returncode == 0, upgrade.stderr

    tables = asyncio.run(_tables())
    assert {
        "admin_user",
        "admin_role",
        "admin_user_role",
        "admin_session",
        "oidc_login_attempt",
        "admin_audit_log",
    }.issubset(tables)

    downgrade = _alembic("downgrade", "base")
    assert downgrade.returncode == 0, downgrade.stderr
    remaining = asyncio.run(_tables())
    assert "admin_session" not in remaining


def test_audit_table_rejects_mutation() -> None:
    asyncio.run(_reset_schema())
    assert _alembic("upgrade", "head").returncode == 0

    async def scenario() -> tuple[bool, bool]:
        connection = await asyncpg.connect(_dsn())
        try:
            await connection.execute(
                "insert into admin_audit_log(action,result,entry_hmac) "
                "values ('test','success','abc')"
            )
            update_blocked = False
            delete_blocked = False
            try:
                await connection.execute("update admin_audit_log set result='x'")
            except asyncpg.PostgresError:
                update_blocked = True
            try:
                await connection.execute("delete from admin_audit_log")
            except asyncpg.PostgresError:
                delete_blocked = True
            return update_blocked, delete_blocked
        finally:
            await connection.close()

    assert asyncio.run(scenario()) == (True, True)
