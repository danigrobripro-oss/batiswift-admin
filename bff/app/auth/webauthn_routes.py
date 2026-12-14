"""Routes WebAuthn / Passkeys, gestion multi-appareils, codes de secours et réauthentification."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from webauthn.helpers import base64url_to_bytes

from app.audit import AuditEntry
from app.auth.tokens import (
    generate_recovery_code,
    hash_recovery_code,
    issue_reauth_token,
    verify_reauth_token,
)
from app.auth.webauthn import (
    ChallengeExpiredError,
    UnknownPasskeyError,
)
from app.errors import ForbiddenError, NotFoundError, ServiceUnavailableError, UnauthorizedError
from app.security import (
    client_ip,
    current_session,
    require_csrf,
    require_session,
    set_session_cookies,
)

logger = logging.getLogger("batiswift.auth.webauthn_routes")

router = APIRouter(prefix="/auth", tags=["webauthn"])
_INVALID_RECOVERY_LOGIN_DETAIL = "Identifiants ou code de secours invalides."


def _require_services(request: Request):
    services = request.app.state.services
    if services is None:
        raise ServiceUnavailableError(detail="Authentification non configurée sur cette instance.")
    return services


def _extract_challenge_from_credential(credential: dict[str, Any]) -> tuple[bytes, str]:
    """Extrait le challenge en octets et son hash SHA-256 depuis le clientDataJSON."""
    try:
        response_data = credential.get("response", {})
        client_data_b64 = response_data.get("clientDataJSON")
        if not client_data_b64:
            raise ValueError("clientDataJSON absent")

        padded = client_data_b64 + "=" * (-len(client_data_b64) % 4)
        client_data_bytes = base64.urlsafe_b64decode(padded)
        client_data = json.loads(client_data_bytes.decode("utf-8"))

        challenge_b64 = client_data.get("challenge")
        if not challenge_b64:
            raise ValueError("challenge absent dans clientDataJSON")

        challenge_bytes = base64url_to_bytes(challenge_b64)
        challenge_hash = hashlib.sha256(challenge_bytes).hexdigest()
        return challenge_bytes, challenge_hash
    except Exception as exc:
        raise UnauthorizedError(detail="Format de réponse WebAuthn invalide.") from exc


def _check_reauth(request: Request, user_id: uuid.UUID) -> None:
    """Vérifie la présence d'un ticket de réauthentification récent (durée 300s)."""
    settings = request.app.state.settings
    token = request.headers.get("X-Reauth-Token")
    if not token or settings.csrf_key is None:
        raise ForbiddenError(
            detail="Réauthentification requise : confirmez votre identité avec votre passkey."
        )
    if not verify_reauth_token(settings.csrf_key.get_secret_value(), str(user_id), token):
        raise ForbiddenError(detail="Session de réauthentification expirée ou invalide.")


class LoginOptionsPayload(BaseModel):
    email: str | None = None


class LoginVerifyPayload(BaseModel):
    credential: dict[str, Any]


class RegisterOptionsPayload(BaseModel):
    enrollment_token: str | None = None


class RegisterVerifyPayload(BaseModel):
    credential: dict[str, Any]
    device_label: str = Field(default="Passkey", max_length=100)
    enrollment_token: str | None = None


class RenameDevicePayload(BaseModel):
    device_label: str = Field(min_length=1, max_length=100)


class LoginRecoveryPayload(BaseModel):
    email: str = Field(min_length=3, max_length=150)
    code: str = Field(min_length=8, max_length=20)


class ReauthVerifyPayload(BaseModel):
    credential: dict[str, Any]


# =====================================================================
# 1. AUTHENTIFICATION WEBAUTHN NORMALE
# =====================================================================


@router.post("/webauthn/login-options")
async def login_options(request: Request, payload: LoginOptionsPayload | None = None) -> Response:
    services = _require_services(request)
    from app.auth.webauthn import WEBAUTHN_CHALLENGE_TTL, generate_challenge

    challenge = generate_challenge()
    challenge_hash = hashlib.sha256(challenge).hexdigest()
    now = datetime.now(UTC)
    expires_at = now + WEBAUTHN_CHALLENGE_TTL

    allowed_credential_ids: list[bytes] | None = None
    email = payload.email.strip().lower() if (payload and payload.email) else None

    if email:
        admin = await services.admins.get_by_email(email)
        if admin and admin["status"] == "active":
            passkeys = await services.passkeys.list_by_user_id(admin["id"])
            if passkeys:
                allowed_credential_ids = [p.credential_id for p in passkeys]
        else:
            allowed_credential_ids = [secrets.token_bytes(32)]

    await services.challenges.save_challenge(
        challenge_hash=challenge_hash,
        purpose="authentication",
        expires_at=expires_at,
    )

    options = services.webauthn.create_authentication_options(
        challenge=challenge,
        allowed_credential_ids=allowed_credential_ids,
    )
    return JSONResponse(content=options)


@router.post("/webauthn/login-verify")
async def login_verify(request: Request, payload: LoginVerifyPayload) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings
    now = datetime.now(UTC)

    challenge_bytes, challenge_hash = _extract_challenge_from_credential(payload.credential)

    consumed = await services.challenges.consume_challenge(
        challenge_hash, now, purpose="authentication"
    )
    if not consumed:
        await services.audit.record(
            AuditEntry(
                admin_user_id=None,
                action="auth.passkey.login",
                result="denied_challenge_expired_or_reused",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise ChallengeExpiredError("Défi WebAuthn expiré, déjà consommé ou non concordant.")

    raw_id = payload.credential.get("rawId") or payload.credential.get("id")
    if not raw_id:
        raise UnauthorizedError(detail="Identifiant de passkey manquant.")

    try:
        credential_id = base64url_to_bytes(raw_id)
    except Exception as exc:
        raise UnauthorizedError(detail="Identifiant de passkey invalide.") from exc

    passkey = await services.passkeys.get_by_credential_id(credential_id)
    if not passkey:
        await services.audit.record(
            AuditEntry(
                admin_user_id=None,
                action="auth.passkey.login",
                result="denied_unknown_credential",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise UnknownPasskeyError()

    admin = await services.admins.get_by_id(passkey.admin_user_id)
    if not admin or admin["status"] != "active":
        await services.audit.record(
            AuditEntry(
                admin_user_id=passkey.admin_user_id,
                action="auth.passkey.login",
                result="denied_inactive_account",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise ForbiddenError(detail="Compte administrateur inactif ou non autorisé.")

    response_data = payload.credential.get("response", {})
    user_handle_b64 = response_data.get("userHandle")
    if user_handle_b64:
        try:
            user_handle_bytes = base64url_to_bytes(user_handle_b64)
            expected_handle = admin.get("webauthn_user_handle") or admin["id"].bytes
            if user_handle_bytes != expected_handle:
                await services.audit.record(
                    AuditEntry(
                        admin_user_id=admin["id"],
                        action="auth.passkey.login",
                        result="denied_user_handle_mismatch",
                        request_id=getattr(request.state, "request_id", None),
                        ip=client_ip(request),
                    )
                )
                raise ForbiddenError(detail="Incohérence d'identité de l'authentificateur.")
        except Exception:
            raise ForbiddenError(detail="Format de userHandle invalide.") from None

    new_sign_count = services.webauthn.verify_authentication(
        credential_data=payload.credential,
        expected_challenge=challenge_bytes,
        credential_public_key=passkey.public_key,
        current_sign_count=passkey.sign_count,
        backed_up=passkey.backed_up,
    )

    await services.passkeys.update_sign_count(passkey.id, new_sign_count, now)

    raw_token, session_record = await services.sessions.create(
        admin["id"],
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    await services.admins.mark_login(admin["id"], session_record.created_at)

    await services.audit.record(
        AuditEntry(
            admin_user_id=admin["id"],
            action="auth.passkey.login",
            result="success",
            target_type="admin_passkey",
            target_id=str(passkey.id),
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )

    response = JSONResponse(content={"status": "authenticated", "return_to": "/"})
    set_session_cookies(response, settings, raw_token, str(session_record.id))
    return response


# =====================================================================
# 2. ENRÔLEMENT WEBAUTHN (SESSION ACTIVE OU JETON INITIAL)
# =====================================================================


@router.post("/webauthn/register-options")
async def register_options(
    request: Request, payload: RegisterOptionsPayload | None = None
) -> Response:
    services = _require_services(request)
    from app.auth.webauthn import WEBAUTHN_CHALLENGE_TTL, generate_challenge

    now = datetime.now(UTC)
    admin_user_id: uuid.UUID | None = None

    session_ctx = await current_session(request)
    if session_ctx:
        require_csrf(request, session_ctx)
        admin_user_id = session_ctx.session.admin_user_id
    elif payload and payload.enrollment_token:
        token_hash = hashlib.sha256(payload.enrollment_token.strip().encode("utf-8")).hexdigest()
        admin_user_id = await services.enrollment_tokens.get_valid(token_hash, now)
        if not admin_user_id:
            raise UnauthorizedError(detail="Jeton d'enrôlement invalide ou expiré.")
    else:
        raise UnauthorizedError(
            detail="Enrôlement non autorisé : session active ou jeton d'enrôlement requis."
        )

    admin = await services.admins.get_by_id(admin_user_id)
    if not admin or admin["status"] != "active":
        raise ForbiddenError(detail="Compte administrateur introuvable ou inactif.")

    existing_passkeys = await services.passkeys.list_by_user_id(admin_user_id)
    existing_cids = [p.credential_id for p in existing_passkeys]

    user_handle = admin.get("webauthn_user_handle")
    if not user_handle:
        user_handle = admin["id"].bytes

    challenge = generate_challenge()
    challenge_hash = hashlib.sha256(challenge).hexdigest()
    expires_at = now + WEBAUTHN_CHALLENGE_TTL

    await services.challenges.save_challenge(
        challenge_hash=challenge_hash,
        purpose="registration",
        admin_user_id=admin_user_id,
        expires_at=expires_at,
    )

    options = services.webauthn.create_registration_options(
        user_id=user_handle,
        user_name=admin["email"],
        user_display_name=admin.get("display_name") or admin["email"],
        challenge=challenge,
        existing_credential_ids=existing_cids,
    )
    return JSONResponse(content=options)


@router.post("/webauthn/register-verify")
async def register_verify(request: Request, payload: RegisterVerifyPayload) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings
    now = datetime.now(UTC)

    challenge_bytes, challenge_hash = _extract_challenge_from_credential(payload.credential)

    challenge_record = await services.challenges.consume_challenge(
        challenge_hash, now, purpose="registration"
    )
    if not challenge_record:
        raise ChallengeExpiredError("Défi d'enregistrement expiré ou non concordant.")

    admin_user_id: uuid.UUID | None = None
    used_enrollment = False

    session_ctx = await current_session(request)
    if session_ctx:
        require_csrf(request, session_ctx)
        admin_user_id = session_ctx.session.admin_user_id
        if challenge_record.admin_user_id and challenge_record.admin_user_id != admin_user_id:
            raise ForbiddenError(detail="Défi non destiné à cet administrateur.")
    elif payload.enrollment_token:
        token_hash = hashlib.sha256(payload.enrollment_token.strip().encode("utf-8")).hexdigest()
        consumed_admin_id = await services.enrollment_tokens.consume(token_hash, now)
        if not consumed_admin_id:
            raise UnauthorizedError(detail="Jeton d'enrôlement invalide ou déjà consommé.")
        if challenge_record.admin_user_id and challenge_record.admin_user_id != consumed_admin_id:
            raise ForbiddenError(detail="Incohérence entre jeton et défi d'enrôlement.")
        admin_user_id = consumed_admin_id
        used_enrollment = True
    else:
        raise UnauthorizedError(detail="Session requise ou jeton d'enrôlement manquant.")

    admin = await services.admins.get_by_id(admin_user_id)
    if not admin or admin["status"] != "active":
        raise ForbiddenError(detail="Compte administrateur inactif ou introuvable.")

    (
        credential_id,
        public_key,
        sign_count,
        aaguid_str,
        backed_up,
    ) = services.webauthn.verify_registration(
        credential_data=payload.credential,
        expected_challenge=challenge_bytes,
    )

    aaguid_uuid = None
    if aaguid_str:
        try:
            aaguid_uuid = uuid.UUID(aaguid_str)
        except (ValueError, TypeError):
            aaguid_uuid = None

    passkey = await services.passkeys.create(
        admin_user_id=admin_user_id,
        credential_id=credential_id,
        public_key=public_key,
        sign_count=sign_count,
        aaguid=aaguid_uuid,
        device_label=payload.device_label,
        backed_up=backed_up,
    )

    if not admin.get("webauthn_user_handle"):
        await services.admins.set_user_handle(admin_user_id, admin_user_id.bytes)

    await services.audit.record(
        AuditEntry(
            admin_user_id=admin_user_id,
            action="admin.webauthn.register",
            result="success",
            target_type="admin_passkey",
            target_id=str(passkey.id),
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )

    response = JSONResponse(
        content={
            "status": "registered",
            "passkey_id": str(passkey.id),
            "return_to": "/",
        }
    )

    if used_enrollment:
        raw_token, session_record = await services.sessions.create(
            admin_user_id,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
        await services.admins.mark_login(admin_user_id, session_record.created_at)
        set_session_cookies(response, settings, raw_token, str(session_record.id))

    return response


# =====================================================================
# 3. GESTION MULTI-PASSKEYS (LISTER, RENOMMER, RÉVOQUER)
# =====================================================================


@router.get("/webauthn/devices")
async def list_devices(request: Request) -> Response:
    services = _require_services(request)
    await current_session(request)
    ctx = require_session(request)

    passkeys = await services.passkeys.list_by_user_id(ctx.session.admin_user_id)
    devices = [
        {
            "id": str(p.id),
            "device_label": p.device_label,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "last_used_at": p.last_used_at.isoformat() if p.last_used_at else None,
            "backed_up": p.backed_up,
        }
        for p in passkeys
    ]
    return JSONResponse(content={"devices": devices, "total": len(devices)})


@router.patch("/webauthn/devices/{device_id}")
async def rename_device(
    request: Request, device_id: uuid.UUID, payload: RenameDevicePayload
) -> Response:
    services = _require_services(request)
    await current_session(request)
    ctx = require_session(request)
    require_csrf(request, ctx)

    clean_label = payload.device_label.strip()
    updated = await services.passkeys.rename(device_id, ctx.session.admin_user_id, clean_label)
    if not updated:
        raise NotFoundError(detail="Appareil introuvable ou déjà révoqué.")

    await services.audit.record(
        AuditEntry(
            admin_user_id=ctx.session.admin_user_id,
            action="admin.device.rename",
            result="success",
            target_type="admin_passkey",
            target_id=str(device_id),
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )
    return JSONResponse(content={"status": "updated", "device_label": clean_label})


@router.delete("/webauthn/devices/{device_id}")
async def revoke_device(request: Request, device_id: uuid.UUID) -> Response:
    services = _require_services(request)
    await current_session(request)
    ctx = require_session(request)
    require_csrf(request, ctx)
    _check_reauth(request, ctx.session.admin_user_id)

    # CONTRÔLE CRUCIAL : Empêcher la révocation de la dernière méthode d'accès
    active_passkeys = await services.passkeys.count_active(ctx.session.admin_user_id)
    active_codes = await services.recovery_codes.count_active(ctx.session.admin_user_id)

    if active_passkeys <= 1 and active_codes == 0:
        raise ForbiddenError(
            detail=(
                "Impossible de révoquer votre unique passkey active sans disposer "
                "d'une autre méthode d'accès ou de codes de secours actifs."
            )
        )

    now = datetime.now(UTC)
    revoked = await services.passkeys.revoke(device_id, ctx.session.admin_user_id, now)
    if not revoked:
        raise NotFoundError(detail="Appareil introuvable ou déjà révoqué.")

    await services.audit.record(
        AuditEntry(
            admin_user_id=ctx.session.admin_user_id,
            action="admin.device.revoke",
            result="success",
            target_type="admin_passkey",
            target_id=str(device_id),
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )
    return JSONResponse(content={"status": "revoked", "device_id": str(device_id)})


# =====================================================================
# 4. RÉAUTHENTIFICATION WEBAUTHN (STEP-UP AUTHENTICATION)
# =====================================================================


@router.post("/webauthn/reauth-options")
async def reauth_options(request: Request) -> Response:
    services = _require_services(request)
    await current_session(request)
    ctx = require_session(request)
    require_csrf(request, ctx)

    from app.auth.webauthn import WEBAUTHN_CHALLENGE_TTL, generate_challenge

    challenge = generate_challenge()
    challenge_hash = hashlib.sha256(challenge).hexdigest()
    now = datetime.now(UTC)
    expires_at = now + WEBAUTHN_CHALLENGE_TTL

    passkeys = await services.passkeys.list_by_user_id(ctx.session.admin_user_id)
    if not passkeys:
        raise ForbiddenError(detail="Aucune passkey enregistrée pour cet administrateur.")

    allowed_credential_ids = [p.credential_id for p in passkeys]

    await services.challenges.save_challenge(
        challenge_hash=challenge_hash,
        purpose="reauthentication",
        admin_user_id=ctx.session.admin_user_id,
        expires_at=expires_at,
    )

    options = services.webauthn.create_authentication_options(
        challenge=challenge,
        allowed_credential_ids=allowed_credential_ids,
    )
    return JSONResponse(content=options)


@router.post("/webauthn/reauth-verify")
async def reauth_verify(request: Request, payload: ReauthVerifyPayload) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings
    await current_session(request)
    ctx = require_session(request)
    require_csrf(request, ctx)
    now = datetime.now(UTC)

    challenge_bytes, challenge_hash = _extract_challenge_from_credential(payload.credential)

    consumed = await services.challenges.consume_challenge(
        challenge_hash, now, purpose="reauthentication"
    )
    if not consumed:
        raise ChallengeExpiredError("Défi de réauthentification expiré ou non concordant.")

    raw_id = payload.credential.get("rawId") or payload.credential.get("id")
    if not raw_id:
        raise UnauthorizedError(detail="Identifiant de passkey manquant.")

    credential_id = base64url_to_bytes(raw_id)
    passkey = await services.passkeys.get_by_credential_id(credential_id)
    if not passkey or passkey.admin_user_id != ctx.session.admin_user_id:
        raise ForbiddenError(detail="La passkey utilisée n'appartient pas à ce compte.")

    new_sign_count = services.webauthn.verify_authentication(
        credential_data=payload.credential,
        expected_challenge=challenge_bytes,
        credential_public_key=passkey.public_key,
        current_sign_count=passkey.sign_count,
        backed_up=passkey.backed_up,
    )
    await services.passkeys.update_sign_count(passkey.id, new_sign_count, now)

    assert settings.csrf_key is not None
    reauth_token = issue_reauth_token(
        settings.csrf_key.get_secret_value(), str(ctx.session.admin_user_id)
    )

    await services.audit.record(
        AuditEntry(
            admin_user_id=ctx.session.admin_user_id,
            action="auth.reauth",
            result="success",
            target_type="admin_passkey",
            target_id=str(passkey.id),
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )
    return JSONResponse(
        content={
            "status": "reauthenticated",
            "reauth_token": reauth_token,
            "expires_in": 300,
        }
    )


# =====================================================================
# 5. CODES DE RÉCUPÉRATION (GÉNÉRATION, STATUT, CONNEXION D'URGENCE)
# =====================================================================


@router.post("/recovery/generate")
async def generate_codes(request: Request) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings
    await current_session(request)
    ctx = require_session(request)
    require_csrf(request, ctx)
    _check_reauth(request, ctx.session.admin_user_id)

    assert settings.session_secret is not None
    now = datetime.now(UTC)
    salt_key = settings.session_secret.get_secret_value()

    # Génération de 10 codes aléatoires à forte entropie
    raw_codes = [generate_recovery_code() for _ in range(10)]
    hashed_codes = [hash_recovery_code(salt_key, c) for c in raw_codes]

    await services.recovery_codes.generate_codes(ctx.session.admin_user_id, hashed_codes, now)

    await services.audit.record(
        AuditEntry(
            admin_user_id=ctx.session.admin_user_id,
            action="admin.recovery_codes.generate",
            result="success",
            target_type="admin_recovery_code",
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )

    # Les codes clairs ne sont retournés qu'une seule et unique fois
    return JSONResponse(
        content={
            "status": "generated",
            "codes": raw_codes,
            "count": len(raw_codes),
            "created_at": now.isoformat(),
            "warning": ("Conservez ces codes en lieu sûr. Ils ne seront plus jamais réaffichés."),
        }
    )


@router.get("/recovery/status")
async def recovery_status(request: Request) -> Response:
    services = _require_services(request)
    await current_session(request)
    ctx = require_session(request)

    active_count = await services.recovery_codes.count_active(ctx.session.admin_user_id)
    return JSONResponse(
        content={
            "active_codes_count": active_count,
            "has_backup": active_count > 0,
        }
    )


@router.post("/webauthn/login-recovery")
async def login_recovery(request: Request, payload: LoginRecoveryPayload) -> Response:
    services = _require_services(request)
    settings = request.app.state.settings
    now = datetime.now(UTC)
    clean_email = payload.email.strip().lower()

    admin = await services.admins.get_by_email(clean_email)
    if not admin or admin["status"] != "active":
        await services.audit.record(
            AuditEntry(
                admin_user_id=None,
                action="auth.recovery_code.login",
                result="denied_unknown_account",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise UnauthorizedError(detail=_INVALID_RECOVERY_LOGIN_DETAIL)

    # Protection contre la force brute : verrouillage 15 minutes après 5 échecs consécutifs
    is_locked = await services.recovery_attempts.is_locked(admin["id"])
    if is_locked:
        await services.audit.record(
            AuditEntry(
                admin_user_id=admin["id"],
                action="auth.recovery_code.login",
                result="denied_rate_limited",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise UnauthorizedError(detail=_INVALID_RECOVERY_LOGIN_DETAIL)

    assert settings.session_secret is not None
    code_hash = hash_recovery_code(settings.session_secret.get_secret_value(), payload.code)

    # Consommation atomique à usage unique du code
    consumed = await services.recovery_codes.consume_code(admin["id"], code_hash, now)
    if not consumed:
        await services.recovery_attempts.record(admin["id"], client_ip(request), success=False)
        await services.audit.record(
            AuditEntry(
                admin_user_id=admin["id"],
                action="auth.recovery_code.login",
                result="denied_invalid_or_consumed_code",
                request_id=getattr(request.state, "request_id", None),
                ip=client_ip(request),
            )
        )
        raise UnauthorizedError(detail=_INVALID_RECOVERY_LOGIN_DETAIL)

    # Succès de la consommation d'un code de secours
    await services.recovery_attempts.record(admin["id"], client_ip(request), success=True)
    raw_token, session_record = await services.sessions.create(
        admin["id"],
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    await services.admins.mark_login(admin["id"], session_record.created_at)

    await services.audit.record(
        AuditEntry(
            admin_user_id=admin["id"],
            action="auth.recovery_code.login",
            result="success",
            target_type="admin_recovery_code",
            request_id=getattr(request.state, "request_id", None),
            ip=client_ip(request),
        )
    )

    response = JSONResponse(
        content={
            "status": "authenticated",
            "return_to": "/",
            "warning": (
                "Connexion d'urgence réussie. Veuillez réenregistrer vos appareils "
                "et régénérer votre jeu de codes de secours."
            ),
        }
    )
    set_session_cookies(response, settings, raw_token, str(session_record.id))
    return response
