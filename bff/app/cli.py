"""CLI d'administration : bootstrap du premier administrateur.

Aucune route HTTP n'expose cette opération. L'accès direct à la base est requis.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
import uuid

from app.audit import AuditEntry, AuditService
from app.config import Settings
from app.db.models import ROLE_CODES
from app.db.session import build_engine, build_session_factory
from app.repositories import AdminRepository, SqlAuditStore

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create-admin", help="Crée le premier administrateur")
    create.add_argument("--sub", required=True, help="Identifiant Keycloak (UUID)")
    create.add_argument("--email", required=True)
    create.add_argument("--role", default="admin", choices=list(ROLE_CODES))
    create.add_argument("--display-name", default=None)
    create.add_argument("--confirm-production", action="store_true")
    return parser


def validate_args(args: argparse.Namespace) -> str | None:
    try:
        uuid.UUID(args.sub)
    except (ValueError, TypeError):
        return "L'identifiant --sub doit être un UUID."
    if not _EMAIL_RE.match(args.email or ""):
        return "Adresse e-mail invalide."
    if args.role not in ROLE_CODES:
        return "Rôle inconnu."
    return None


async def create_admin(settings: Settings, args: argparse.Namespace) -> int:
    engine = build_engine(settings)
    if engine is None:
        print("Configuration base incomplète.", file=sys.stderr)
        return 2
    assert settings.audit_hmac_key is not None
    factory = build_session_factory(engine)
    admins = AdminRepository(factory)
    audit = AuditService(SqlAuditStore(factory), settings.audit_hmac_key.get_secret_value())
    try:
        existing = await admins.get_by_sub(args.sub)
        if existing is not None:
            print("Un administrateur avec ce sub existe déjà.", file=sys.stderr)
            return 3
        user_id = await admins.create(
            sub=args.sub,
            email=args.email,
            role=args.role,
            display_name=args.display_name,
        )
        await audit.record(
            AuditEntry(
                admin_user_id=None,
                action="admin.bootstrap",
                result="success",
                target_type="admin_user",
                target_id=str(user_id),
                request_id=f"cli:{uuid.uuid4().hex}",
            )
        )
        print(f"Administrateur créé : {user_id}")
        return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = Settings()

    problem = validate_args(args)
    if problem:
        print(problem, file=sys.stderr)
        return 2

    if settings.is_production:
        if not (settings.bootstrap_allow_prod and args.confirm_production):
            print(
                "Refus : en production, exige BOOTSTRAP_ALLOW_PROD=1 et --confirm-production.",
                file=sys.stderr,
            )
            return 2

    if args.command == "create-admin":
        return asyncio.run(create_admin(settings, args))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
