"""Configuration centralisée du BFF BâtiSwift Admin.

Toutes les valeurs proviennent de l'environnement ou d'un fichier ``.env`` local.
Aucun secret n'est codé en dur et aucun secret de production n'est généré
automatiquement : l'application refuse de démarrer en production sans clés
distinctes et valides.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Valeurs sslmode PostgreSQL usuelles, toutes acceptées telles quelles par
# asyncpg (asyncpg.connect(ssl=...) les convertit en SSLMode / SSLContext).
_ASYNCPG_SSL_MODES = frozenset(
    {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
)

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
    laz_api_url: str | None = None
    laz_admin_api_key: SecretStr | None = None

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

        if not self.cookie_secure:
            problems.append("COOKIE_SECURE doit être activé en production")
        if self.debug:
            problems.append("DEBUG doit être désactivé en production")
        if not self.allowed_hosts_list:
            problems.append("ALLOWED_HOSTS doit être configuré en production")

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

    @staticmethod
    def _normalise_asyncpg_query(query: str) -> str:
        """Réécrit ``sslmode=...`` en ``ssl=...`` sans réencoder les autres paires.

        SQLAlchemy asyncpg transmet chaque paramètre de requête comme argument
        nommé à ``asyncpg.connect()``, qui n'accepte pas ``sslmode``. La valeur
        est préservée telle quelle (elle est identique en PostgreSQL et
        asyncpg), les autres paramètres restent octet pour octet identiques et
        aucun doublon ``ssl`` n'est produit.
        """
        if not query:
            return query
        rewritten: list[str] = []
        seen_ssl = False
        for pair in query.split("&"):
            key, sep, value = pair.partition("=")
            if key.lower() == "sslmode":
                if not sep:
                    raise ValueError(
                        "sslmode doit avoir une valeur (ex. sslmode=require)."
                    )
                mode = value.strip().lower()
                if mode not in _ASYNCPG_SSL_MODES:
                    raise ValueError(
                        f"sslmode={value!r} non supporté par asyncpg. "
                        f"Valeurs acceptées : {sorted(_ASYNCPG_SSL_MODES)}."
                    )
                if seen_ssl:
                    continue  # un paramètre ssl explicite est déjà présent
                seen_ssl = True
                rewritten.append(f"ssl={mode}")
                continue
            if key.lower() == "ssl":
                if seen_ssl:
                    continue  # déduplication : premier ssl conservé
                seen_ssl = True
            rewritten.append(pair)
        return "&".join(rewritten)

    @classmethod
    def _normalise_asyncpg_dsn(cls, dsn: str) -> str:
        """Convertit une URL PostgreSQL en DSN asyncpg équivalent.

        Accepte ``postgres://``, ``postgresql://`` et ``postgresql+asyncpg://``,
        convertit ``sslmode`` en ``ssl`` et préserve identifiants, hôte, port,
        nom de base et paramètres supplémentaires.
        """
        parts = urlsplit(dsn)
        scheme = parts.scheme.lower()
        if scheme in {"postgres", "postgresql", "postgresql+asyncpg"}:
            scheme = "postgresql+asyncpg"
        else:
            return dsn
        query = cls._normalise_asyncpg_query(parts.query)
        return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))

    @property
    def database_dsn(self) -> str | None:
        if not self.database_url:
            return None
        dsn = self.database_url.get_secret_value()
        if not dsn:
            return None
        return self._normalise_asyncpg_dsn(dsn)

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
