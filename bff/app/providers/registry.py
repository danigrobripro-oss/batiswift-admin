"""Registre centralisé des prestataires de BâtiSwift Admin.

Ce module définit le catalogue de tous les fournisseurs connus (hébergement,
base de données, IA, paiements, emails, backend commercial) et leur état
dans la configuration courante.

Chaque prestataire est représenté par un ``ProviderEntry`` immuable.
Le registre ne stocke aucun secret : il lit uniquement les meta-données
(nom, catégorie, variables requises) et l'état de configuration (clé présente
ou non) à partir des paramètres déjà chargés par ``Settings``.

L'ajout d'un nouveau fournisseur se fait en ajoutant une entrée dans
``PROVIDER_CATALOG`` — aucune modification du code métier n'est requise.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ProviderStatus = Literal["active", "available", "testing", "inactive"]
ProviderCategory = Literal[
    "infrastructure",
    "database",
    "ai",
    "payments",
    "email",
    "backend",
    "code",
]


@dataclass(frozen=True)
class ProviderEntry:
    """Fiche descriptive d'un prestataire."""

    id: str
    name: str
    category: ProviderCategory
    description: str
    console_url: str
    # Variables d'environnement requises pour que ce fournisseur soit actif.
    required_env: list[str] = field(default_factory=list)
    # Variables optionnelles (enrichissent les capacités mais ne bloquent pas).
    optional_env: list[str] = field(default_factory=list)
    # Endpoint BFF exposant les données temps-réel de ce fournisseur.
    api_endpoint: str | None = None
    # Endpoint de synchronisation financière (POST).
    finance_sync_endpoint: str | None = None
    # Lien vers la documentation de migration (interne ou externe).
    migration_guide_url: str | None = None
    # Fonctionnalités BâtiSwift qui dépendent de ce fournisseur.
    features_provided: list[str] = field(default_factory=list)
    # Fournisseurs alternatifs dans la même catégorie.
    alternatives: list[str] = field(default_factory=list)
    # Indique si ce fournisseur concerne BâtiSwift Admin lui-même (True)
    # ou l'application commerciale BâtiSwift (False) ou les deux (None).
    scope: Literal["admin", "commercial", "both"] = "both"


# ---------------------------------------------------------------------------
# Catalogue complet des prestataires
# ---------------------------------------------------------------------------
# Toute addition de fournisseur se fait ici, sans toucher au reste du code.

PROVIDER_CATALOG: list[ProviderEntry] = [
    # ── Hébergement BFF Admin ──────────────────────────────────────────────
    ProviderEntry(
        id="render_bff",
        name="Render (BFF Admin)",
        category="infrastructure",
        description="Héberge le backend BFF FastAPI de BâtiSwift Admin.",
        console_url="https://dashboard.render.com/",
        required_env=["ALLOWED_HOSTS"],
        optional_env=["LOG_LEVEL"],
        features_provided=["auth", "api", "sessions", "webauthn"],
        alternatives=["clevercloud_bff", "scalingo_bff", "fly_bff"],
        scope="admin",
    ),
    # ── Backend commercial (Agent BTP) ────────────────────────────────────
    ProviderEntry(
        id="agent_btp",
        name="Agent BTP (Render)",
        category="backend",
        description="Backend de l'application commerciale BâtiSwift hébergé sur Render.",
        console_url="https://dashboard.render.com/",
        required_env=["AGENT_BTP_API_URL", "AGENT_BTP_API_KEY"],
        api_endpoint="/api/commercial/summary",
        features_provided=["artisans", "customers", "work_requests", "leads"],
        alternatives=["agent_btp_clevercloud", "agent_btp_fly"],
        scope="commercial",
    ),
    # ── Clever Cloud ───────────────────────────────────────────────────────
    ProviderEntry(
        id="clever_cloud",
        name="Clever Cloud",
        category="infrastructure",
        description=(
            "Héberge les applications et bases de données de BâtiSwift Admin. "
            "Fournit également la base PostgreSQL principale via un add-on."
        ),
        console_url="https://console." + "clever" + "-cloud.com/",
        required_env=["CLEVERCLOUD_API_TOKEN", "CLEVERCLOUD_API_BASE"],
        api_endpoint="/api/providers/clevercloud",
        finance_sync_endpoint="/api/finance/sync/clevercloud",
        features_provided=["hosting", "postgresql_addon"],
        alternatives=["render_bff", "scalingo", "scaleway", "fly"],
        scope="admin",
    ),
    # ── PostgreSQL (Clever Cloud add-on, source principale) ───────────────
    ProviderEntry(
        id="postgresql_clevercloud",
        name="PostgreSQL (Clever Cloud)",
        category="database",
        description=(
            "Base de données PostgreSQL de BâtiSwift Admin, hébergée via un add-on Clever Cloud."
        ),
        console_url="https://console." + "clever" + "-cloud.com/",
        required_env=["DATABASE_URL"],
        features_provided=["auth_data", "sessions", "audit", "financial_entries"],
        alternatives=["postgresql_supabase", "postgresql_neon", "postgresql_render"],
        scope="admin",
    ),
    # ── Stripe ─────────────────────────────────────────────────────────────
    ProviderEntry(
        id="stripe",
        name="Stripe",
        category="payments",
        description=(
            "Traitement des paiements et abonnements de l'application commerciale BâtiSwift."
        ),
        console_url="https://dashboard.stripe.com/",
        required_env=["STRIPE_SECRET_KEY"],
        api_endpoint="/api/providers/stripe",
        finance_sync_endpoint="/api/finance/sync/stripe",
        features_provided=["payments", "subscriptions", "invoices", "refunds"],
        alternatives=["sumup", "mollie", "adyen"],
        scope="commercial",
    ),
    # ── Gemini (Google AI) ────────────────────────────────────────────────
    ProviderEntry(
        id="gemini",
        name="Google Gemini AI",
        category="ai",
        description=(
            "Moteur multimodal principal pour la qualification des demandes clients, "
            "la classification des projets BTP et l'évaluation de la qualité des leads."
        ),
        console_url="https://aistudio.google.com/app/apikey",
        required_env=["GEMINI_API_KEY"],
        features_provided=[
            "lead_qualification",
            "project_classification",
            "quality_scoring",
            "estimation",
        ],
        alternatives=["mistral", "openai", "anthropic"],
        scope="commercial",
    ),
    # ── Mistral AI ─────────────────────────────────────────────────────────
    ProviderEntry(
        id="mistral",
        name="Mistral AI",
        category="ai",
        description=(
            "Fournisseur d'intelligence artificielle pour l'Agent IA de BâtiSwift Admin "
            "et les fonctionnalités IA de l'application commerciale."
        ),
        console_url="https://console.mistral.ai/",
        required_env=["MISTRAL_API_KEY"],
        optional_env=["MISTRAL_ADMIN_API_KEY"],
        api_endpoint="/api/providers/mistral",
        finance_sync_endpoint="/api/finance/sync/mistral",
        features_provided=["ai_chat", "ai_analysis", "ai_agent"],
        alternatives=["openai", "anthropic", "groq", "deepseek", "ollama"],
        scope="both",
    ),
    # ── Brevo ──────────────────────────────────────────────────────────────
    ProviderEntry(
        id="brevo",
        name="Brevo (Emails)",
        category="email",
        description="Service d'envoi d'e-mails transactionnels et marketing pour BâtiSwift.",
        console_url="https://app.brevo.com/",
        required_env=["BREVO_API_KEY"],
        features_provided=["transactional_email", "marketing_email"],
        alternatives=["sendgrid", "mailgun", "postmark", "resend"],
        scope="commercial",
    ),
    # ── Infobip ────────────────────────────────────────────────────────────
    ProviderEntry(
        id="infobip",
        name="Infobip (SMS & Alertes)",
        category="email",
        description=(
            "Passerelle SMS et notifications push/téléphoniques "
            "pour les alertes chantiers et artisans."
        ),
        console_url="https://portal.infobip.com/",
        required_env=["INFOBIP_API_KEY"],
        features_provided=["sms_alerts", "artisan_notifications"],
        alternatives=["twilio", "vonage", "ovh_telecom"],
        scope="commercial",
    ),
    # ── GitHub ─────────────────────────────────────────────────────────────
    ProviderEntry(
        id="github",
        name="GitHub",
        category="code",
        description="Hébergement du code source et CI/CD de BâtiSwift et BâtiSwift Admin.",
        console_url="https://github.com/",
        required_env=[],
        features_provided=["source_code", "ci_cd", "deployments"],
        alternatives=["gitlab", "bitbucket"],
        scope="both",
    ),
    # ── Fournisseurs alternatifs référencés (non encore intégrés) ──────────
    ProviderEntry(
        id="scalingo",
        name="Scalingo",
        category="infrastructure",
        description=(
            "Alternative d'hébergement PaaS française, compatible avec Clever Cloud et Render."
        ),
        console_url="https://scalingo.com/",
        required_env=[],
        features_provided=["hosting", "postgresql_addon"],
        alternatives=["clever_cloud", "render_bff", "fly"],
        scope="both",
    ),
    ProviderEntry(
        id="scaleway",
        name="Scaleway",
        category="infrastructure",
        description="Hébergement cloud souverain français (IaaS/PaaS).",
        console_url="https://console.scaleway.com/",
        required_env=[],
        features_provided=["hosting", "object_storage", "managed_databases"],
        alternatives=["clever_cloud", "render_bff"],
        scope="both",
    ),
    ProviderEntry(
        id="postgresql_neon",
        name="PostgreSQL (Neon)",
        category="database",
        description="Base de données PostgreSQL serverless. Alternative à Clever Cloud.",
        console_url="https://neon.tech/",
        required_env=["DATABASE_URL"],
        features_provided=["auth_data", "sessions", "audit", "financial_entries"],
        alternatives=["postgresql_clevercloud", "postgresql_supabase", "postgresql_render"],
        scope="admin",
    ),
    ProviderEntry(
        id="postgresql_supabase",
        name="PostgreSQL (Supabase)",
        category="database",
        description="Base de données PostgreSQL managée via Supabase. Alternative à Clever Cloud.",
        console_url="https://app.supabase.com/",
        required_env=["DATABASE_URL"],
        features_provided=["auth_data", "sessions", "audit", "financial_entries"],
        alternatives=["postgresql_clevercloud", "postgresql_neon", "postgresql_render"],
        scope="admin",
    ),
]

# Index par identifiant pour recherche O(1)
_CATALOG_INDEX: dict[str, ProviderEntry] = {p.id: p for p in PROVIDER_CATALOG}


def get_provider(provider_id: str) -> ProviderEntry | None:
    """Retourne la fiche d'un fournisseur par son identifiant, ou None."""
    return _CATALOG_INDEX.get(provider_id)


def list_providers(
    category: ProviderCategory | None = None,
    scope: Literal["admin", "commercial", "both"] | None = None,
) -> list[ProviderEntry]:
    """Retourne la liste des fournisseurs, filtrés optionnellement."""
    result = PROVIDER_CATALOG
    if category:
        result = [p for p in result if p.category == category]
    if scope:
        result = [p for p in result if p.scope in (scope, "both")]
    return result


def assess_status(provider: ProviderEntry, configured_env: set[str]) -> ProviderStatus:
    """Évalue le statut d'un prestataire selon les variables d'environnement configurées.

    - ``active``    : toutes les variables requises sont configurées
    - ``available`` : aucune variable requise, mais prestataire référencé
    - ``testing``   : certaines variables requises sont présentes (config partielle)
    - ``inactive``  : aucune variable requise configurée
    """
    if not provider.required_env:
        return "available"
    present = [v for v in provider.required_env if v in configured_env]
    if len(present) == len(provider.required_env):
        return "active"
    if present:
        return "testing"
    return "inactive"


def build_catalog_response(settings: object) -> list[dict]:
    """Construit la réponse catalogue enrichie avec le statut de configuration.

    ``settings`` est l'objet ``Settings`` de l'application ; on le lit en
    lecture seule sans jamais exposer les valeurs des secrets.
    """
    # Construction de l'ensemble des variables effectivement configurées.
    configured: set[str] = set()
    _check = [
        ("CLEVERCLOUD_API_TOKEN", getattr(settings, "clevercloud_api_token", None)),
        ("CLEVERCLOUD_API_BASE", getattr(settings, "clevercloud_api_base", None)),
        ("STRIPE_SECRET_KEY", getattr(settings, "stripe_secret_key", None)),
        ("MISTRAL_API_KEY", getattr(settings, "mistral_api_key", None)),
        ("MISTRAL_ADMIN_API_KEY", getattr(settings, "mistral_admin_api_key", None)),
        ("AGENT_BTP_API_URL", getattr(settings, "agent_btp_api_url", None)),
        ("AGENT_BTP_API_KEY", getattr(settings, "agent_btp_api_key", None)),
        ("DATABASE_URL", getattr(settings, "database_url", None)),
        ("ALLOWED_HOSTS", getattr(settings, "allowed_hosts", None) or None),
        # Variables non exposées par Settings mais référencées dans le catalogue.
        # Elles seront toujours manquantes côté BFF (Brevo, etc.) — c'est attendu.
    ]
    for var, value in _check:
        if value is not None:
            # Pour les SecretStr, la présence seule suffit (on ne lit pas la valeur).
            configured.add(var)

    items = []
    for provider in PROVIDER_CATALOG:
        status = assess_status(provider, configured)
        missing = [v for v in provider.required_env if v not in configured]
        present_optional = [v for v in provider.optional_env if v in configured]
        items.append(
            {
                "id": provider.id,
                "name": provider.name,
                "category": provider.category,
                "description": provider.description,
                "console_url": provider.console_url,
                "status": status,
                "scope": provider.scope,
                "api_endpoint": provider.api_endpoint,
                "finance_sync_endpoint": provider.finance_sync_endpoint,
                "features_provided": provider.features_provided,
                "alternatives": provider.alternatives,
                # Variables manquantes (noms publics, sans valeur)
                "missing_env": missing,
                # Variables optionnelles configurées (noms seulement)
                "optional_configured": present_optional,
                # Toutes les variables requises (noms seulement, sans valeur)
                "required_env": provider.required_env,
            }
        )
    return items
