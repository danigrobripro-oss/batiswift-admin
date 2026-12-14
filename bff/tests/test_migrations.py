"""Tests d'intégration des migrations sur PostgreSQL réel.

Nécessite TEST_DATABASE_URL ; ignoré explicitement sinon.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import subprocess
import sys
from urllib.parse import urlsplit

import asyncpg
import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL absent : test PostgreSQL ignoré"
)


def _dsn() -> str:
    return TEST_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")


def _assert_test_url_is_local() -> None:
    parsed = urlsplit(_dsn())
    if (
        parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or parsed.port != 5432
        or parsed.path.lstrip("/") != "batiswift_admin_test"
        or parsed.username != "postgres"
    ):
        raise RuntimeError(
            "Tests de migration refusés : TEST_DATABASE_URL doit viser "
            "postgres@localhost:5432/batiswift_admin_test."
        )


async def _reset_schema() -> None:
    _assert_test_url_is_local()
    connection = await asyncpg.connect(_dsn())
    try:
        identity = await connection.fetchrow(
            "SELECT current_database() AS database, "
            "host(inet_server_addr()) AS address, current_user AS username"
        )
        address = ipaddress.ip_address(identity["address"])
        if (
            identity["database"] != "batiswift_admin_test"
            or not address.is_loopback
            or identity["username"] != "postgres"
        ):
            raise RuntimeError(
                "Tests de migration refusés : le serveur connecté ne correspond pas "
                "à la base locale jetable attendue."
            )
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
        rows = await connection.fetch("select tablename from pg_tables where schemaname='public'")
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

    async def scenario() -> tuple[bool, bool, bool, int]:
        connection = await asyncpg.connect(_dsn())
        try:
            await connection.execute(
                "insert into admin_audit_log(action,result,entry_hmac) "
                "values ('test','success','abc')"
            )
            update_blocked = False
            delete_blocked = False
            truncate_blocked = False
            try:
                await connection.execute("update admin_audit_log set result='x'")
            except asyncpg.PostgresError:
                update_blocked = True
            try:
                await connection.execute("delete from admin_audit_log")
            except asyncpg.PostgresError:
                delete_blocked = True
            try:
                await connection.execute("truncate admin_audit_log")
            except asyncpg.PostgresError:
                truncate_blocked = True
            remaining = await connection.fetchval("select count(*) from admin_audit_log")
            return update_blocked, delete_blocked, truncate_blocked, remaining
        finally:
            await connection.close()

    assert asyncio.run(scenario()) == (True, True, True, 1)
