"""Socle cryptographique WebAuthn / Passkeys pour BâtiSwift Admin.

Conforme aux spécifications W3C Web Authentication Level 2/3 et FIDO2.
Gère les cérémonies d'enregistrement (attestation) et de connexion (assertion),
la validation d'origine stricte, la protection anti-rejeu et le contrôle des compteurs.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import timedelta
from typing import Any

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.exceptions import (
    InvalidAuthenticationResponse,
    InvalidRegistrationResponse,
    SignatureVerificationException,
    WebAuthnException,
)
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.config import Settings
from app.errors import AppError

logger = logging.getLogger("batiswift.auth.webauthn")

# Durée de validité maximale d'un challenge WebAuthn (anti-rejeu) : 120 secondes
WEBAUTHN_CHALLENGE_TTL = timedelta(seconds=120)


class WebauthnError(AppError):
    """Erreur générique WebAuthn."""

    status_code: int = 400
    title: str = "Erreur WebAuthn"
    detail: str = "L'opération WebAuthn n'a pas pu être validée."

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail=detail, title=self.title, status_code=self.status_code)


class ChallengeExpiredError(WebauthnError):
    status_code = 400
    title = "Défi expiré"
    detail = "Le défi de sécurité WebAuthn a expiré (validité maximale : 120 s)."


class ChallengeReusedError(WebauthnError):
    status_code = 400
    title = "Défi déjà utilisé"
    detail = "Ce défi de sécurité a déjà été consommé. Rejeu interdit."


class InvalidOriginError(WebauthnError):
    status_code = 403
    title = "Origine invalide"
    detail = "L'origine de la requête ne correspond pas à l'origine attendue."


class InvalidRpIdError(WebauthnError):
    status_code = 403
    title = "RP ID invalide"
    detail = "L'identifiant du Relying Party (RP ID) ne correspond pas."


class InvalidSignatureError(WebauthnError):
    status_code = 401
    title = "Signature invalide"
    detail = "La signature cryptographique de la passkey est invalide."


class UnknownPasskeyError(WebauthnError):
    status_code = 404
    title = "Passkey inconnue"
    detail = "La passkey utilisée n'est pas enregistrée sur ce compte."


def generate_challenge() -> bytes:
    """Génère 32 octets cryptographiquement aléatoires pour le challenge."""
    return secrets.token_bytes(32)


class WebauthnService:
    """Service d'orchestration des opérations WebAuthn / Passkeys."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def rp_id(self) -> str:
        return self._settings.webauthn_rp_id

    @property
    def rp_name(self) -> str:
        return self._settings.webauthn_rp_name

    @property
    def origins(self) -> list[str]:
        return self._settings.webauthn_origins_list

    def create_registration_options(
        self,
        *,
        user_id: bytes,
        user_name: str,
        user_display_name: str | None = None,
        challenge: bytes,
        existing_credential_ids: list[bytes] | None = None,
    ) -> dict[str, Any]:
        """Génère les options JSON de création de passkey (navigator.credentials.create)."""
        exclude_descriptors = [
            PublicKeyCredentialDescriptor(id=cid) for cid in (existing_credential_ids or [])
        ]
        options = generate_registration_options(
            rp_id=self.rp_id,
            rp_name=self.rp_name,
            user_id=user_id,
            user_name=user_name,
            user_display_name=user_display_name or user_name,
            challenge=challenge,
            attestation=AttestationConveyancePreference.NONE,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED,
                user_verification=UserVerificationRequirement.PREFERRED,
            ),
            exclude_credentials=exclude_descriptors if exclude_descriptors else None,
            supported_pub_key_algs=[
                COSEAlgorithmIdentifier.ECDSA_SHA_256,
                COSEAlgorithmIdentifier.EDDSA,
                COSEAlgorithmIdentifier.RSASSA_PSS_SHA_256,
                COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
            ],
            timeout=int(WEBAUTHN_CHALLENGE_TTL.total_seconds() * 1000),
        )
        return json.loads(options_to_json(options))

    def verify_registration(
        self,
        *,
        credential_data: dict[str, Any],
        expected_challenge: bytes,
    ) -> tuple[bytes, bytes, int, str | None, bool]:
        """Vérifie l'attestation renvoyée par le navigateur après création de passkey.

        Retourne un tuple :
        (credential_id, credential_public_key, sign_count, aaguid, backed_up)
        """
        try:
            verified = verify_registration_response(
                credential=credential_data,
                expected_challenge=expected_challenge,
                expected_rp_id=self.rp_id,
                expected_origin=self.origins,
                require_user_verification=False,
            )
        except InvalidRegistrationResponse as exc:
            msg = str(exc).lower()
            logger.warning("webauthn_registration_rejected", extra={"reason": str(exc)})
            if "origin" in msg:
                raise InvalidOriginError(detail=f"Origine non autorisée : {exc}") from exc
            if "rp" in msg or "rpid" in msg:
                raise InvalidRpIdError(detail=f"RP ID non autorisé : {exc}") from exc
            raise InvalidSignatureError(detail="Données d'enregistrement invalides.") from exc
        except (SignatureVerificationException, WebAuthnException) as exc:
            logger.warning("webauthn_registration_invalid", extra={"error": type(exc).__name__})
            raise InvalidSignatureError(detail="Données d'enregistrement invalides.") from exc
        except Exception as exc:
            logger.error("webauthn_registration_error", exc_info=True)
            raise WebauthnError(detail=f"Échec de l'enregistrement : {type(exc).__name__}") from exc

        aaguid_str = str(verified.aaguid) if verified.aaguid else None
        # Drapeau backed_up (passkey synchronisée iCloud / Google Password Manager)
        backed_up = bool(
            verified.credential_device_type
            and "multi_device" in str(verified.credential_device_type).lower()
        )

        return (
            verified.credential_id,
            verified.credential_public_key,
            verified.sign_count,
            aaguid_str,
            backed_up,
        )

    def create_authentication_options(
        self,
        *,
        challenge: bytes,
        allowed_credential_ids: list[bytes] | None = None,
    ) -> dict[str, Any]:
        """Génère les options JSON de connexion par passkey (navigator.credentials.get)."""
        allow_descriptors = [
            PublicKeyCredentialDescriptor(id=cid) for cid in (allowed_credential_ids or [])
        ]
        options = generate_authentication_options(
            rp_id=self.rp_id,
            challenge=challenge,
            allow_credentials=allow_descriptors if allow_descriptors else None,
            user_verification=UserVerificationRequirement.PREFERRED,
            timeout=int(WEBAUTHN_CHALLENGE_TTL.total_seconds() * 1000),
        )
        return json.loads(options_to_json(options))

    def verify_authentication(
        self,
        *,
        credential_data: dict[str, Any],
        expected_challenge: bytes,
        credential_public_key: bytes,
        current_sign_count: int,
        backed_up: bool = False,
    ) -> int:
        """Vérifie l'assertion de connexion WebAuthn et contrôle le compteur.

        Conformément aux directives FIDO2 / WebAuthn :
        - Si current_sign_count == 0 et new_sign_count == 0 (cas fréquent pour les passkeys
          synchronisées multi-device comme iCloud Keychain ou Google Password Manager),
          l'assertion est acceptée normalement sans fausse alerte de clonage.
        - Si current_sign_count > 0 et new_sign_count <= current_sign_count :
          * Si la clé est déclarée sauvegardée/synchronisée, on trace un avertissement d'audit
            sans bloquer l'administrateur.
          * Si la clé est un authentificateur matériel dédié, on lève une alerte de sécurité.
        """
        try:
            verified = verify_authentication_response(
                credential=credential_data,
                expected_challenge=expected_challenge,
                expected_rp_id=self.rp_id,
                expected_origin=self.origins,
                credential_public_key=credential_public_key,
                credential_current_sign_count=current_sign_count,
                require_user_verification=False,
            )
            return verified.new_sign_count
        except InvalidAuthenticationResponse as exc:
            msg = str(exc).lower()
            # Gestion nuancée du compteur stagnant/non incrémenté pour les passkeys synchronisées
            if "sign_count" in msg:
                if backed_up or current_sign_count == 0:
                    logger.info(
                        "webauthn_sign_count_stagnant_accepted",
                        extra={"current": current_sign_count, "backed_up": backed_up},
                    )
                    return current_sign_count
                logger.warning(
                    "webauthn_sign_count_regression_detected",
                    extra={"current": current_sign_count},
                )
                raise WebauthnError(
                    detail="Anomalie de compteur d'authentificateur (possible duplication de clé)."
                ) from exc
            if "origin" in msg:
                raise InvalidOriginError(detail=f"Origine non autorisée : {exc}") from exc
            if "rp" in msg or "rpid" in msg:
                raise InvalidRpIdError(detail=f"RP ID non autorisé : {exc}") from exc
            raise InvalidSignatureError(detail="Signature de passkey invalide.") from exc
        except (SignatureVerificationException, WebAuthnException) as exc:
            logger.warning("webauthn_auth_invalid_signature", extra={"error": type(exc).__name__})
            raise InvalidSignatureError(detail="Signature de passkey invalide.") from exc
        except Exception as exc:
            logger.error("webauthn_auth_error", exc_info=True)
            raise WebauthnError(
                detail=f"Échec de l'authentification : {type(exc).__name__}"
            ) from exc
