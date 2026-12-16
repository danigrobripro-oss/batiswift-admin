from __future__ import annotations

import uuid

import pytest

from _postgres_isolation import (
    TemporarySchema,
    may_drop_schema,
    quote_schema,
    schema_connect_args,
)


def _schema(owner_oid: int = 17) -> TemporarySchema:
    return TemporarySchema(
        name=f"batiswift_admin_test_{uuid.uuid4().hex}",
        oid=101,
        owner_oid=owner_oid,
    )


def test_generated_schema_name_is_quoted_and_not_public() -> None:
    schema = _schema()

    assert quote_schema(schema.name) == f'"{schema.name}"'
    assert schema.name != "public"


@pytest.mark.parametrize(
    "name", ["public", "postgres", "other_test_schema", "x; DROP SCHEMA public"]
)
def test_arbitrary_and_shared_schema_names_are_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        quote_schema(name)


def test_temporary_schema_identity_cannot_be_forged() -> None:
    with pytest.raises(ValueError):
        TemporarySchema("public", oid=101, owner_oid=17)
    with pytest.raises(ValueError):
        TemporarySchema(f"batiswift_admin_test_{uuid.uuid4().hex}", oid=0, owner_oid=17)


def test_asyncpg_search_path_is_exactly_the_owned_schema() -> None:
    schema = _schema()

    assert schema_connect_args(schema) == {
        "server_settings": {"search_path": schema.name}
    }


def test_cleanup_requires_matching_name_oid_and_owner() -> None:
    schema = _schema()

    assert may_drop_schema(schema, schema.oid, schema.owner_oid, schema.owner_oid)
    assert not may_drop_schema(schema, None, None, schema.owner_oid)
    with pytest.raises(RuntimeError):
        may_drop_schema(schema, schema.oid + 1, schema.owner_oid, schema.owner_oid)
    with pytest.raises(RuntimeError):
        may_drop_schema(schema, schema.oid, schema.owner_oid + 1, schema.owner_oid)
    with pytest.raises(RuntimeError):
        may_drop_schema(schema, schema.oid, schema.owner_oid, schema.owner_oid + 1)
