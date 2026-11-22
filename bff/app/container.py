"""Assemblage des services du BFF (injection explicite pour les tests)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from app.audit import AuditService
from app.auth.oidc import OidcClient
from app.auth.session import SessionService
from app.auth.state import LoginAttemptService
from app.auth.webauthn import WebauthnService
from app.config import Settings
from app.db.session import build_engine, build_session_factory
from app.repositories import (
    AdminRepository,
    PasskeyRepository,
    RecoveryAttemptRepository,
    RecoveryCodeRepository,
    SqlAttemptStore,
    SqlAuditStore,
    SqlEnrollmentTokenStore,
    SqlSessionStore,
    SqlWebauthnChallengeStore,
)


@dataclass
class Services:
    sessions: SessionService
    attempts: LoginAttemptService
    admins: AdminRepository
    audit: AuditService
    oidc: OidcClient
    engine: AsyncEngine
    webauthn: WebauthnService
    passkeys: PasskeyRepository
    challenges: SqlWebauthnChallengeStore
    enrollment_tokens: SqlEnrollmentTokenStore
    recovery_codes: RecoveryCodeRepository
    recovery_attempts: RecoveryAttemptRepository


def build_services(settings: Settings) -> Services | None:
    """Construit les services si la configuration requise est complète."""
    if not (
        settings.database_configured
        and settings.oidc_configured
        and settings.token_enc_key
        and settings.audit_hmac_key
        and settings.csrf_key
    ):
        return None
    engine = build_engine(settings)
    assert engine is not None
    factory = build_session_factory(engine)
    return Services(
        sessions=SessionService(SqlSessionStore(factory), settings),
        attempts=LoginAttemptService(SqlAttemptStore(factory), settings),
        admins=AdminRepository(factory),
        audit=AuditService(SqlAuditStore(factory), settings.audit_hmac_key.get_secret_value()),
        oidc=OidcClient(settings),
        engine=engine,
        webauthn=WebauthnService(settings),
        passkeys=PasskeyRepository(factory),
        challenges=SqlWebauthnChallengeStore(factory),
        enrollment_tokens=SqlEnrollmentTokenStore(factory),
        recovery_codes=RecoveryCodeRepository(factory),
        recovery_attempts=RecoveryAttemptRepository(factory),
    )
