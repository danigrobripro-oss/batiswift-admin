"""Ajout des codes de récupération et révocation multi-passkeys.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Révocation de passkey
    op.add_column(
        "admin_passkey",
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_admin_passkey_active",
        "admin_passkey",
        ["admin_user_id", "revoked_at"],
    )

    # 2. Table des codes de récupération (hachés, usage unique)
    op.create_table(
        "admin_recovery_code",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "admin_user_id",
            sa.Uuid(),
            sa.ForeignKey("admin_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_admin_recovery_user", "admin_recovery_code", ["admin_user_id"])
    op.create_index("idx_admin_recovery_hash", "admin_recovery_code", ["code_hash"])
    op.create_index(
        "idx_admin_recovery_active",
        "admin_recovery_code",
        ["admin_user_id", "consumed_at", "invalidated_at"],
    )

    # 3. Table de suivi des tentatives de connexion par code de secours (anti-bruteforce)
    op.create_table(
        "admin_recovery_attempt",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "admin_user_id",
            sa.Uuid(),
            sa.ForeignKey("admin_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ip", sa.dialects.postgresql.INET(), nullable=True),
        sa.Column(
            "attempted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("success", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_index(
        "idx_recovery_attempt_user",
        "admin_recovery_attempt",
        ["admin_user_id", "attempted_at"],
    )


def downgrade() -> None:
    op.drop_table("admin_recovery_attempt")
    op.drop_table("admin_recovery_code")
    op.drop_index("idx_admin_passkey_active", table_name="admin_passkey")
    op.drop_column("admin_passkey", "revoked_at")
