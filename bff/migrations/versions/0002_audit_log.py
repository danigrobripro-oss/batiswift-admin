"""Journal d'audit append-only et protections.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_IMMUTABLE_FUNCTION = """
CREATE OR REPLACE FUNCTION admin_audit_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'admin_audit_log is append-only (operation % refusee)', TG_OP;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    op.create_table(
        "admin_audit_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "admin_user_id",
            sa.Uuid(),
            sa.ForeignKey("admin_user.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_type", sa.String(60), nullable=True),
        sa.Column("target_id", sa.String(120), nullable=True),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("prev_hmac", sa.String(64), nullable=True),
        sa.Column("entry_hmac", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("idx_admin_audit_created", "admin_audit_log", ["created_at"])
    op.create_index("idx_admin_audit_user", "admin_audit_log", ["admin_user_id"])

    op.execute(_IMMUTABLE_FUNCTION)
    op.execute(
        "CREATE TRIGGER trg_admin_audit_immutable "
        "BEFORE UPDATE OR DELETE ON admin_audit_log "
        "FOR EACH ROW EXECUTE FUNCTION admin_audit_immutable();"
    )
    op.execute(
        "CREATE TRIGGER trg_admin_audit_no_truncate "
        "BEFORE TRUNCATE ON admin_audit_log "
        "FOR EACH STATEMENT EXECUTE FUNCTION admin_audit_immutable();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_admin_audit_no_truncate ON admin_audit_log;")
    op.execute("DROP TRIGGER IF EXISTS trg_admin_audit_immutable ON admin_audit_log;")
    op.execute("DROP FUNCTION IF EXISTS admin_audit_immutable();")
    op.drop_index("idx_admin_audit_user", table_name="admin_audit_log")
    op.drop_index("idx_admin_audit_created", table_name="admin_audit_log")
    op.drop_table("admin_audit_log")
