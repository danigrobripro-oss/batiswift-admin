"""CLI d'administration : bootstrap, enrôlement et récupération administrative d'urgence.

Aucune route HTTP n'expose ces opérations sensibles. L'accès direct à la base est requis.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import re
import secrets
import sys
import uuid
from datetime import UTC, datetime, timedelta

from app.audit import AuditEntry, AuditService
from app.config import Settings
from app.db.models import ROLE_CODES
from app.db.session import build_engine, build_session_factory
from app.repositories import (
    AdminRepository,
    PasskeyRepository,
    RecoveryCodeRepository,
    SqlAuditStore,
    SqlEnrollmentTokenStore,
    SqlWebauthnChallengeStore,
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create-admin", help="Crée un compte administrateur")
    create.add_argument("--sub", default=None, help="Identifiant Keycloak optionnel (UUID)")
    create.add_argument("--email", required=True)
    create.add_argument("--role", default="admin", choices=list(ROLE_CODES))
    create.add_argument("--display-name", default=None)
    create.add_argument("--confirm-production", action="store_true")

    token = sub.add_parser(
        "create-enrollment-token",
        help="Génère un jeton à usage unique pour l'enrôlement initial d'une Passkey",
    )
    token.add_argument("--email", required=True, help="E-mail de l'administrateur")
    token.add_argument(
        "--expires-hours",
        type=int,
        default=24,
        help="Durée de validité du jeton en heures (défaut: 24)",
    )
    token.add_argument("--confirm-production", action="store_true")

    rec_init = sub.add_parser(
        "initiate-recovery",
        help="Initie la procédure de récupération administrative (perte de tous les appareils)",
    )
    rec_init.add_argument("--email", required=True, help="E-mail de l'administrateur")

    rec_conf = sub.add_parser(
        "confirm-recovery",
        help="Confirme la récupération administrative après vérification d'identité stricte",
    )
    rec_conf.add_argument("--email", required=True, help="E-mail de l'administrateur")
    rec_conf.add_argument(
        "--ticket", required=True, help="Ticket de récupération généré lors de l'initiation"
    )
    rec_conf.add_argument(
        "--verified-by",
        required=True,
        help="Identifiant ou e-mail de l'opérateur ayant procédé au contrôle physique d'identité",
    )
    rec_conf.add_argument(
        "--verification-method",
        required=True,
        choices=[
            "in_person_id_document",
            "secure_video_call_id",
            "hardware_token_inspection",
            "notarized_attestation",
        ],
        help="Méthode de vérification d'identité hors-ligne formellement documentée",
    )
    rec_conf.add_argument(
        "--attest-identity-verified",
        action="store_true",
        required=True,
        help="Attestation formelle confirmant la vérification stricte d'identité hors-ligne",
    )
    rec_conf.add_argument("--confirm-production", action="store_true")

    return parser


def validate_args(args: argparse.Namespace) -> str | None:
    if getattr(args, "sub", None):
        try:
            uuid.UUID(args.sub)
        except (ValueError, TypeError):
            return "L'identifiant --sub doit être un UUID valide."
    if not _EMAIL_RE.match(getattr(args, "email", "") or ""):
        return "Adresse e-mail invalide."
    if hasattr(args, "role") and args.role not in ROLE_CODES:
        return "Rôle inconnu."
    if getattr(args, "command", None) == "confirm-recovery":
        if not getattr(args, "verified_by", "").strip():
            return "L'identifiant de l'opérateur vérificateur (--verified-by) est obligatoire."
        if not getattr(args, "attest_identity_verified", False):
            return "L'attestation formelle (--attest-identity-verified) est obligatoire."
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
        existing = await admins.get_by_email(args.email)
        if existing is not None:
            print("Un administrateur avec cette adresse e-mail existe déjà.", file=sys.stderr)
            return 3
        if args.sub:
            existing_sub = await admins.get_by_sub(args.sub)
            if existing_sub is not None:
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


async def create_enrollment_token(settings: Settings, args: argparse.Namespace) -> int:
    engine = build_engine(settings)
    if engine is None:
        print("Configuration base incomplète.", file=sys.stderr)
        return 2
    assert settings.audit_hmac_key is not None
    factory = build_session_factory(engine)
    admins = AdminRepository(factory)
    tokens = SqlEnrollmentTokenStore(factory)
    audit = AuditService(SqlAuditStore(factory), settings.audit_hmac_key.get_secret_value())

    try:
        admin = await admins.get_by_email(args.email)
        if admin is None:
            print(f"Aucun administrateur trouvé avec l'e-mail : {args.email}", file=sys.stderr)
            return 3
        if admin["status"] != "active":
            print(f"Le compte {args.email} est inactif ou suspendu.", file=sys.stderr)
            return 4

        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expires_at = datetime.now(UTC) + timedelta(hours=args.expires_hours)

        await tokens.create(
            token_hash=token_hash,
            admin_user_id=admin["id"],
            expires_at=expires_at,
        )
        await audit.record(
            AuditEntry(
                admin_user_id=None,
                action="admin.enrollment.create",
                result="success",
                target_type="admin_user",
                target_id=str(admin["id"]),
                request_id=f"cli:{uuid.uuid4().hex}",
            )
        )

        origin = settings.webauthn_origin.rstrip("/")
        enroll_url = f"{origin}/auth/enroll?token={raw_token}"
        print("\n=== Jeton d'enrôlement WebAuthn généré avec succès ===")
        print(f"Administrateur : {admin['email']} ({admin['id']})")
        print(f"Jeton secret   : {raw_token}")
        print(f"Expire le      : {expires_at.isoformat()}")
        print(f"Lien d'enrôlement : {enroll_url}")
        print("========================================================\n")
        return 0
    finally:
        await engine.dispose()


async def initiate_recovery(settings: Settings, args: argparse.Namespace) -> int:
    engine = build_engine(settings)
    if engine is None:
        print("Configuration base incomplète.", file=sys.stderr)
        return 2
    assert settings.audit_hmac_key is not None
    factory = build_session_factory(engine)
    admins = AdminRepository(factory)
    challenges = SqlWebauthnChallengeStore(factory)
    audit = AuditService(SqlAuditStore(factory), settings.audit_hmac_key.get_secret_value())

    try:
        admin = await admins.get_by_email(args.email)
        if not admin or admin["status"] != "active":
            print(f"Compte administrateur introuvable ou inactif : {args.email}", file=sys.stderr)
            return 3

        ticket_secret = secrets.token_urlsafe(32)
        ticket_hash = hashlib.sha256(ticket_secret.encode("utf-8")).hexdigest()
        expires_at = datetime.now(UTC) + timedelta(hours=2)

        await challenges.save_challenge(
            challenge_hash=ticket_hash,
            purpose="admin_recovery_ticket",
            admin_user_id=admin["id"],
            expires_at=expires_at,
        )

        await audit.record(
            AuditEntry(
                admin_user_id=admin["id"],
                action="admin.recovery.initiated",
                result="success",
                target_type="admin_user",
                target_id=str(admin["id"]),
                request_id=f"cli:{uuid.uuid4().hex}",
            )
        )

        print("\n========================================================")
        print("  PROCÉDURE DE RÉCUPÉRATION ADMINISTRATIVE INITIALISÉE")
        print("========================================================")
        print(f"Administrateur : {admin['email']} ({admin['id']})")
        print(f"Ticket secret  : {ticket_secret}")
        print(f"Expire dans    : 2 heures ({expires_at.isoformat()})")
        print("\nCONSIGNES DE SÉCURITÉ OBLIGATOIRES :")
        print("1. Vérifier l'identité de l'administrateur par un canal hors-ligne vérifié.")
        print("2. Ne jamais accepter un simple message électronique ou chat comme preuve.")
        print("3. Pour confirmer et révoquer l'ensemble des anciens accès, exécuter :")
        print(
            f"   python -m app.cli confirm-recovery --email {args.email} --ticket <TICKET> "
            f"--verified-by <OPERATEUR> --verification-method in_person_id_document "
            f"--attest-identity-verified"
        )
        print("========================================================\n")
        return 0
    finally:
        await engine.dispose()


async def confirm_recovery(settings: Settings, args: argparse.Namespace) -> int:
    engine = build_engine(settings)
    if engine is None:
        print("Configuration base incomplète.", file=sys.stderr)
        return 2
    assert settings.audit_hmac_key is not None
    factory = build_session_factory(engine)
    admins = AdminRepository(factory)
    challenges = SqlWebauthnChallengeStore(factory)
    passkeys = PasskeyRepository(factory)
    recovery_codes = RecoveryCodeRepository(factory)
    tokens = SqlEnrollmentTokenStore(factory)
    audit = AuditService(SqlAuditStore(factory), settings.audit_hmac_key.get_secret_value())

    try:
        admin = await admins.get_by_email(args.email)
        if not admin or admin["status"] != "active":
            print(f"Compte administrateur introuvable ou inactif : {args.email}", file=sys.stderr)
            return 3

        now = datetime.now(UTC)
        ticket_hash = hashlib.sha256(args.ticket.strip().encode("utf-8")).hexdigest()

        consumed_ticket = await challenges.consume_challenge(
            ticket_hash, now, purpose="admin_recovery_ticket"
        )
        if not consumed_ticket or consumed_ticket.admin_user_id != admin["id"]:
            print("Ticket de récupération invalide, expiré ou déjà utilisé.", file=sys.stderr)
            return 4

        # 1. Révocation de toutes les sessions actives de l'administrateur
        await admins.revoke_all_sessions(admin["id"], now)

        # 2. Révocation de toutes les passkeys existantes
        revoked_keys = await passkeys.revoke_all_for_user(admin["id"], now)

        # 3. Invalidation de tous les anciens codes de récupération
        invalidated_codes = await recovery_codes.invalidate_all(admin["id"], now)

        # 4. Génération d'un nouveau jeton d'enrôlement unique 24h
        raw_token = secrets.token_urlsafe(32)
        enroll_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expires_at = now + timedelta(hours=24)
        await tokens.create(
            token_hash=enroll_hash,
            admin_user_id=admin["id"],
            expires_at=expires_at,
        )

        audit_request_id = f"cli:recovery:op={args.verified_by}:method={args.verification_method}"
        await audit.record(
            AuditEntry(
                admin_user_id=admin["id"],
                action="admin.recovery.confirmed",
                result="success",
                target_type="admin_user",
                target_id=str(admin["id"]),
                request_id=audit_request_id,
            )
        )

        origin = settings.webauthn_origin.rstrip("/")
        enroll_url = f"{origin}/auth/enroll?token={raw_token}"

        print("\n========================================================")
        print("  RÉCUPÉRATION ADMINISTRATIVE CONFIRMÉE AVEC SUCCÈS")
        print("========================================================")
        print(f"Administrateur          : {admin['email']} ({admin['id']})")
        print(f"Vérifié hors-ligne par  : {args.verified_by}")
        print(f"Méthode de vérification : {args.verification_method}")
        print("Sessions révoquées      : Toutes")
        print(f"Passkeys révoquées      : {revoked_keys}")
        print(f"Codes invalidés         : {invalidated_codes}")
        print(f"Nouveau jeton d'enrôlement : {raw_token}")
        print(f"Lien d'enrôlement          : {enroll_url}")
        print("========================================================\n")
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
        if not (settings.bootstrap_allow_prod and getattr(args, "confirm_production", False)):
            print(
                "Refus : en production, exige BOOTSTRAP_ALLOW_PROD=1 et --confirm-production.",
                file=sys.stderr,
            )
            return 2

    if args.command == "create-admin":
        return asyncio.run(create_admin(settings, args))
    if args.command == "create-enrollment-token":
        return asyncio.run(create_enrollment_token(settings, args))
    if args.command == "initiate-recovery":
        return asyncio.run(initiate_recovery(settings, args))
    if args.command == "confirm-recovery":
        return asyncio.run(confirm_recovery(settings, args))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
