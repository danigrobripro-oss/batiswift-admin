"""Schéma initial : 5 tables Admin.

Revision ID: 0001
Revises:
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_user",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("keycloak_sub", sa.String(128), nullable=False, unique=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by"], ["admin_user.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint("status IN ('active','disabled')", name="ck_admin_user_status"),
    )
    op.create_index(
        "idx_admin_user_email_lower", "admin_user", [sa.text("lower(email)")]
    )

    op.create_table(
        "admin_role",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("label", sa.String(120), nullable=False),
    )

    op.create_table(
        "admin_user_role",
        sa.Column(
            "admin_user_id",
            sa.Uuid(),
            sa.ForeignKey("admin_user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "role_code",
            sa.String(40),
            sa.ForeignKey("admin_role.code"),
            primary_key=True,
        ),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("granted_by", sa.Uuid(), nullable=True),
    )

    op.create_table(
        "admin_session",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "admin_user_id",
            sa.Uuid(),
            sa.ForeignKey("admin_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("previous_token_hash", sa.String(64), nullable=True),
        sa.Column("previous_valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "rotated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("oidc_sid", sa.String(255), nullable=True),
        sa.Column("id_token_enc", sa.LargeBinary(), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_admin_session_token_hash"),
    )
    op.create_index("idx_admin_session_expires", "admin_session", ["expires_at"])
    op.create_index("idx_admin_session_user", "admin_session", ["admin_user_id"])
    op.create_index(
        "idx_admin_session_previous", "admin_session", ["previous_token_hash"]
    )

    op.create_table(
        "oidc_login_attempt",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("attempt_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("state_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("nonce_hash", sa.String(64), nullable=False),
        sa.Column("code_verifier_enc", sa.LargeBinary(), nullable=False),
        sa.Column("return_to", sa.String(500), nullable=False, server_default="/"),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )

    roles = sa.table(
        "admin_role",
        sa.column("code", sa.String),
        sa.column("label", sa.String),
    )
    op.bulk_insert(
        roles,
        [
            {"code": "admin", "label": "Administrateur"},
            {"code": "admin_read", "label": "Lecture seule"},
            {"code": "admin_finance", "label": "Finance"},
            {"code": "admin_pii", "label": "Données personnelles"},
        ],
    )


def downgrade() -> None:
    op.drop_table("oidc_login_attempt")
    op.drop_index("idx_admin_session_previous", table_name="admin_session")
    op.drop_index("idx_admin_session_user", table_name="admin_session")
    op.drop_index("idx_admin_session_expires", table_name="admin_session")
    op.drop_table("admin_session")
    op.drop_table("admin_user_role")
    op.drop_table("admin_role")
    op.drop_index("idx_admin_user_email_lower", table_name="admin_user")
    op.drop_table("admin_user")
