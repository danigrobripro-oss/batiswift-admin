"""Migration 0007 : table provider_catalog pour historique des changements de fournisseurs.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Historique des activations/désactivations de fournisseurs.
    # Enregistré par l'administrateur via la CLI ou l'interface (jamais automatiquement).
    op.create_table(
        "provider_change_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("provider_id", sa.String(60), nullable=False),
        sa.Column("provider_name", sa.String(120), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),  # activated|deactivated|tested|replaced
        sa.Column("previous_provider_id", sa.String(60), nullable=True),
        sa.Column("admin_user_id", sa.Uuid(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_provider_change_provider", "provider_change_log", ["provider_id"])
    op.create_index("idx_provider_change_recorded", "provider_change_log", ["recorded_at"])


def downgrade() -> None:
    op.drop_index("idx_provider_change_recorded", table_name="provider_change_log")
    op.drop_index("idx_provider_change_provider", table_name="provider_change_log")
    op.drop_table("provider_change_log")
