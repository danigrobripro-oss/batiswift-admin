"""Ajout du socle WebAuthn : passkeys, challenges et enrôlement.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Rendre keycloak_sub nullable pour permettre les comptes créés sans Keycloak
    op.alter_column(
        "admin_user",
        "keycloak_sub",
        existing_type=sa.String(128),
        nullable=True,
    )

    # 2. Ajouter l'identifiant opaque utilisateur WebAuthn
    op.add_column(
        "admin_user",
        sa.Column("webauthn_user_handle", sa.Uuid(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_admin_user_webauthn_handle",
        "admin_user",
        ["webauthn_user_handle"],
    )

    # 3. Table des passkeys enregistrées
    op.create_table(
        "admin_passkey",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "admin_user_id",
            sa.Uuid(),
            sa.ForeignKey("admin_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("credential_id", sa.LargeBinary(), nullable=False, unique=True),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("aaguid", sa.Uuid(), nullable=True),
        sa.Column("device_label", sa.String(120), nullable=False, server_default="Passkey"),
        sa.Column("transports", sa.String(255), nullable=True),
        sa.Column("backed_up", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_admin_passkey_user", "admin_passkey", ["admin_user_id"])
    op.create_index("idx_admin_passkey_cred", "admin_passkey", ["credential_id"])

    # 4. Table des challenges WebAuthn éphémères (anti-rejeu, TTL 120s)
    op.create_table(
        "webauthn_challenge",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("challenge_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("admin_user_id", sa.Uuid(), nullable=True),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_webauthn_challenge_hash", "webauthn_challenge", ["challenge_hash"])
    op.create_index("idx_webauthn_challenge_expires", "webauthn_challenge", ["expires_at"])

    # 5. Table des invitations d'enrôlement initial à usage unique
    op.create_table(
        "admin_enrollment_token",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "admin_user_id",
            sa.Uuid(),
            sa.ForeignKey("admin_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_admin_enrollment_token_hash", "admin_enrollment_token", ["token_hash"])


def downgrade() -> None:
    op.drop_table("admin_enrollment_token")
    op.drop_table("webauthn_challenge")
    op.drop_table("admin_passkey")
    op.drop_constraint("uq_admin_user_webauthn_handle", "admin_user", type_="unique")
    op.drop_column("admin_user", "webauthn_user_handle")
    op.alter_column(
        "admin_user",
        "keycloak_sub",
        existing_type=sa.String(128),
        nullable=False,
    )
