"""Configuration centralisée du BFF BâtiSwift Admin.

Toutes les valeurs proviennent de l'environnement ou d'un fichier ``.env`` local.
Aucun secret n'est codé en dur et aucun secret de production n'est généré
automatiquement : l'application refuse de démarrer en production sans clés
distinctes et valides.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]

PRODUCTION_SECRET_MIN_LENGTH = 32

_LOG_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}

_COOKIE_PREFIX = "__Host-"


class Settings(BaseSettings):
    """Paramètres du BFF, validés au démarrage."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "BatiSwift Admin BFF"
    app_version: str = "0.2.0"
    app_env: Environment = "development"
    debug: bool = False
    log_level: str = "INFO"

    # Signature du cookie d'essai OIDC (itsdangerous). Usage exclusif.
    session_secret: SecretStr | None = None
    # HMAC des jetons CSRF. Usage exclusif.
    csrf_key: SecretStr | None = None
    # AES-GCM pour id_token et code_verifier. Usage exclusif.
    token_enc_key: SecretStr | None = None
    # Chaîne d'intégrité du journal d'audit. Usage exclusif.
    audit_hmac_key: SecretStr | None = None

    database_url: SecretStr | None = None

    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_redirect_uri: str | None = None
    oidc_scopes: str = "openid profile email"
    oidc_expected_acr: str | None = None
    frontend_url: str | None = None
    bff_url: str | None = None

    cookie_secure: bool = False
    session_ttl_hours: int = 12
    session_idle_minutes: int = 30
    session_rotation_minutes: int = 30
    session_grace_seconds: int = 60
    bootstrap_allow_prod: bool = False

    allowed_hosts: str = ""
    allowed_origins: str = ""

    webauthn_rp_id: str = "localhost"
    webauthn_rp_name: str = "BatiSwift Admin"
    webauthn_origin: str = "http://localhost:8001"

    clevercloud_api_token: SecretStr | None = None
    clevercloud_api_base: str | None = None
    stripe_secret_key: SecretStr | None = None
    mistral_api_key: SecretStr | None = None
    mistral_admin_api_key: SecretStr | None = None
    agent_btp_api_url: str | None = None
    agent_btp_api_key: SecretStr | None = None

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in _LOG_LEVELS:
            raise ValueError(
                f"LOG_LEVEL invalide : {value!r}. Valeurs acceptées : {sorted(_LOG_LEVELS)}."
            )
        return level

    @model_validator(mode="after")
    def _enforce_production_requirements(self) -> Settings:
        if self.app_env != "production":
            return self

        problems: list[str] = []

        for name in ("session_secret", "csrf_key", "token_enc_key", "audit_hmac_key"):
            secret = getattr(self, name)
            value = secret.get_secret_value() if secret else ""
            if not value:
                problems.append(f"{name.upper()} est obligatoire en production")
            elif len(value) < PRODUCTION_SECRET_MIN_LENGTH:
                problems.append(
                    f"{name.upper()} doit contenir au moins "
                    f"{PRODUCTION_SECRET_MIN_LENGTH} caractères"
                )

        if not self.database_url:
            problems.append("DATABASE_URL est obligatoire en production")

        for name in (
            "oidc_issuer",
            "oidc_client_id",
            "oidc_redirect_uri",
            "oidc_expected_acr",
        ):
            if not getattr(self, name):
                problems.append(f"{name.upper()} est obligatoire en production")
        if not self.oidc_client_secret:
            problems.append("OIDC_CLIENT_SECRET est obligatoire en production")

        try:
            issuer = urlsplit(self.oidc_issuer or "")
            _ = issuer.port
            valid_issuer = (
                issuer.scheme == "https"
                and bool(issuer.hostname)
                and not issuer.username
                and not issuer.password
                and not issuer.query
                and not issuer.fragment
            )
        except ValueError:
            valid_issuer = False
        if not valid_issuer:
            problems.append("OIDC_ISSUER doit être une URL HTTPS valide sans identifiants")

        if not self.cookie_secure:
            problems.append("COOKIE_SECURE doit être activé en production")
        if self.debug:
            problems.append("DEBUG doit être désactivé en production")
        if not self.allowed_hosts_list:
            problems.append("ALLOWED_HOSTS doit être configuré en production")

        try:
            frontend = urlsplit(self.frontend_url or "")
            frontend_host = frontend.hostname
            _ = frontend.port
        except ValueError:
            frontend = urlsplit("")
            frontend_host = None
        frontend_origin = (
            f"{frontend.scheme}://{frontend.netloc}"
            if frontend.scheme and frontend.netloc
            else ""
        )
        if (
            frontend.scheme != "https"
            or not frontend_host
            or frontend.path not in ("", "/")
            or frontend.query
            or frontend.fragment
            or frontend.username
            or frontend.password
        ):
            problems.append("FRONTEND_URL doit être une origine HTTPS sans chemin")
        elif frontend_origin not in self.allowed_origins_list:
            problems.append("ALLOWED_ORIGINS doit contenir exactement l'origine FRONTEND_URL")

        try:
            bff = urlsplit(self.bff_url or "")
            bff_host = bff.hostname
            _ = bff.port
        except ValueError:
            bff = urlsplit("")
            bff_host = None
        bff_origin = f"{bff.scheme}://{bff.netloc}" if bff.scheme and bff.netloc else ""
        if (
            bff.scheme != "https"
            or not bff_host
            or bff.path not in ("", "/")
            or bff.query
            or bff.fragment
            or bff.username
            or bff.password
        ):
            problems.append("BFF_URL doit être une origine HTTPS sans chemin")
        elif self.oidc_redirect_uri != f"{bff_origin}/auth/callback":
            problems.append("OIDC_REDIRECT_URI doit viser BFF_URL/auth/callback")
        elif bff_host not in self.allowed_hosts_list:
            problems.append("ALLOWED_HOSTS doit contenir l'hôte de BFF_URL")

        for origin in self.allowed_origins_list:
            try:
                parsed_origin = urlsplit(origin)
                _ = parsed_origin.port
                valid_origin = (
                    parsed_origin.scheme == "https"
                    and bool(parsed_origin.hostname)
                    and parsed_origin.path in ("", "/")
                    and not parsed_origin.query
                    and not parsed_origin.fragment
                    and not parsed_origin.username
                    and not parsed_origin.password
                )
            except ValueError:
                valid_origin = False
            if not valid_origin:
                problems.append("ALLOWED_ORIGINS ne doit contenir que des origines HTTPS exactes")
                break

        production_keys = [
            getattr(self, name).get_secret_value()
            for name in ("session_secret", "csrf_key", "token_enc_key", "audit_hmac_key")
            if getattr(self, name) is not None
        ]
        if len(production_keys) == 4 and len(set(production_keys)) != 4:
            problems.append(
                "SESSION_SECRET, CSRF_KEY, TOKEN_ENC_KEY et AUDIT_HMAC_KEY doivent être distinctes"
            )

        rp_id = self.webauthn_rp_id.strip().lower().rstrip(".")
        if not rp_id or rp_id == "localhost" or "." not in rp_id:
            problems.append("WEBAUTHN_RP_ID doit correspondre au domaine de production")
        if not self.webauthn_origins_list:
            problems.append("WEBAUTHN_ORIGIN doit être configuré en production")
        for origin in self.webauthn_origins_list:
            parsed_origin = urlsplit(origin)
            host = (parsed_origin.hostname or "").lower().rstrip(".")
            if (
                parsed_origin.scheme != "https"
                or not host
                or parsed_origin.path not in ("", "/")
                or parsed_origin.query
                or parsed_origin.fragment
                or not rp_id
                or (host != rp_id and not host.endswith("." + rp_id))
            ):
                problems.append(
                    "WEBAUTHN_ORIGIN doit être HTTPS et appartenir au domaine WEBAUTHN_RP_ID"
                )
                break
        if frontend_host and rp_id != frontend_host.lower().rstrip("."):
            problems.append("WEBAUTHN_RP_ID doit correspondre à l'hôte FRONTEND_URL")
        if frontend_origin and frontend_origin not in self.webauthn_origins_list:
            problems.append("WEBAUTHN_ORIGIN doit contenir FRONTEND_URL")

        if problems:
            raise ValueError("Configuration de production invalide : " + " ; ".join(problems))
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def is_test(self) -> bool:
        return self.app_env == "test"

    @property
    def docs_enabled(self) -> bool:
        return not self.is_production

    @property
    def allowed_hosts_list(self) -> list[str]:
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]

    @property
    def allowed_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def webauthn_origins_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.webauthn_origin.split(",") if origin.strip()]
        return origins if origins else [self.webauthn_origin.strip()]

    @property
    def session_cookie_name(self) -> str:
        return f"{_COOKIE_PREFIX}bsadmin_session" if self.cookie_secure else "bsadmin_session"

    @property
    def oidc_cookie_name(self) -> str:
        return f"{_COOKIE_PREFIX}bsadmin_oidc" if self.cookie_secure else "bsadmin_oidc"

    @property
    def csrf_cookie_name(self) -> str:
        return f"{_COOKIE_PREFIX}bsadmin_csrf" if self.cookie_secure else "bsadmin_csrf"

    @property
    def database_dsn(self) -> str | None:
        if not self.database_url:
            return None
        dsn = self.database_url.get_secret_value()
        if dsn.startswith("postgresql+asyncpg://"):
            return dsn
        if dsn.startswith("postgresql://"):
            return "postgresql+asyncpg://" + dsn[len("postgresql://") :]
        return dsn

    @property
    def database_configured(self) -> bool:
        return bool(self.database_dsn)

    @property
    def oidc_configured(self) -> bool:
        return all(
            (
                self.oidc_issuer,
                self.oidc_client_id,
                self.oidc_client_secret,
                self.oidc_redirect_uri,
                self.oidc_expected_acr,
            )
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Charge la configuration une seule fois par processus."""
    return Settings()
