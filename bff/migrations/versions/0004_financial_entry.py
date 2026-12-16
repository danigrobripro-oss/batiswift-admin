"""Registre financier central."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "financial_entry",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("currency", sa.String(10), nullable=False),
        sa.Column("period", sa.String(20), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_ref", sa.String(120), nullable=True, unique=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("source", sa.String(120), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("idx_financial_entry_provider", "financial_entry", ["provider"])


def downgrade() -> None:
    op.drop_index("idx_financial_entry_provider", table_name="financial_entry")
    op.drop_table("financial_entry")
