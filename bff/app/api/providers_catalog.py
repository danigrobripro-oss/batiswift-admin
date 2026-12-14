"""Routes du catalogue de prestataires et changement de fournisseur.

Ces routes exposent :
- GET  /api/catalog/providers          → liste enrichie de tous les prestataires
- GET  /api/catalog/providers/{id}     → fiche d'un prestataire
- GET  /api/catalog/providers/{id}/test → tente une connexion live (sans secret)
- GET  /api/catalog/active             → fournisseurs actuellement actifs par service
- GET  /api/catalog/switching-guide/{from_id}/{to_id} → procédure de remplacement

Aucune route ici ne modifie la configuration : les changements de fournisseur
impliquent toujours une action humaine (modification des variables d'environnement
dans Render, puis redéploiement).  Les routes expliquent ce qui est requis.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.providers.registry import (
    PROVIDER_CATALOG,
    assess_status,
    build_catalog_response,
    get_provider,
)
from app.security import current_session, require_session

router = APIRouter(prefix="/api/catalog", tags=["catalog"])

# ---------------------------------------------------------------------------
# Guides de migration : procédures entre paires de fournisseurs
# ---------------------------------------------------------------------------

_SWITCHING_GUIDES: dict[tuple[str, str], dict] = {
    # Render → Clever Cloud (BFF)
    ("render_bff", "clever_cloud"): {
        "steps": [
            "1. Créer une application Python sur Clever Cloud (runtime Python 3.12).",
            "2. Copier l'intégralité des variables d'environnement Render vers Clever Cloud.",
            "3. Mettre à jour ALLOWED_HOSTS et ALLOWED_ORIGINS avec le nouveau domaine.",
            "4. Mettre à jour WEBAUTHN_RP_ID et WEBAUTHN_ORIGIN avec le nouveau domaine.",
            "5. Mettre à jour OIDC_REDIRECT_URI avec la nouvelle URL de callback.",
            "6. Redéployer sur Clever Cloud (git push ou lien GitHub).",
            "7. Vérifier le health check : GET /api/health.",
            "8. Tester la connexion OIDC et WebAuthn.",
            "9. Mettre à jour les DNS si un domaine personnalisé est utilisé.",
            "10. Désactiver le service Render une fois validé.",
        ],
        "data_migration": "Aucune — la base de données reste inchangée.",
        "downtime": "Minimal si le DNS est mis à jour après validation.",
        "risks": [
            "WEBAUTHN_RP_ID doit correspondre exactement au nouveau domaine.",
            "Les cookies __Host- sont liés au domaine : les sessions actives seront perdues.",
            "OIDC_REDIRECT_URI doit être déclaré dans le fournisseur OIDC.",
        ],
        "rollback": "Remettre les DNS vers Render ou réactiver le service Render.",
    },
    # Clever Cloud → Render (BFF)
    ("clever_cloud", "render_bff"): {
        "steps": [
            "1. Créer un Web Service Python sur Render.",
            "2. Copier l'intégralité des variables d'environnement Clever Cloud vers Render.",
            "3. Mettre à jour ALLOWED_HOSTS et WEBAUTHN_RP_ID avec le domaine Render.",
            "4. Mettre à jour OIDC_REDIRECT_URI avec la nouvelle URL de callback.",
            "5. Redéployer sur Render.",
            "6. Vérifier le health check et la connexion.",
            "7. Désactiver l'application Clever Cloud une fois validé.",
        ],
        "data_migration": "Aucune — la base de données reste inchangée.",
        "downtime": "Minimal.",
        "risks": [
            "Mêmes contraintes WebAuthn et OIDC que pour Clever Cloud → Render.",
        ],
        "rollback": "Réactiver l'application Clever Cloud.",
    },
    # Clever Cloud → Neon (PostgreSQL)
    ("postgresql_clevercloud", "postgresql_neon"): {
        "steps": [
            "1. Créer un projet PostgreSQL sur Neon.tech.",
            "2. Exporter la base depuis Clever Cloud : pg_dump $OLD_DATABASE_URL > backup.sql",
            "3. Importer dans Neon : psql $NEW_DATABASE_URL < backup.sql",
            "4. Vérifier l'intégrité : tables, triggers, extensions.",
            "5. Vérifier la présence des triggers trg_admin_audit_immutable et trg_admin_audit_no_truncate.",
            "6. Mettre à jour DATABASE_URL dans Render/Clever Cloud.",
            "7. Redémarrer le BFF.",
            "8. Vérifier le démarrage (trg_admin_audit_immutable et trg_admin_audit_no_truncate vérifiés au boot).",
        ],
        "data_migration": "Migration complète requise. Prévoir une fenêtre de maintenance.",
        "downtime": "Selon la taille de la base (quelques minutes à quelques heures).",
        "risks": [
            "Le type INET PostgreSQL doit être supporté par Neon (c'est le cas).",
            "Les triggers PL/pgSQL doivent être re-créés (inclus dans pg_dump).",
            "Vérifier la compatibilité de la version PostgreSQL (≥ 14 recommandé).",
        ],
        "rollback": "Remettre l'ancienne DATABASE_URL et redémarrer le BFF.",
    },
    # Clever Cloud → Supabase (PostgreSQL)
    ("postgresql_clevercloud", "postgresql_supabase"): {
        "steps": [
            "1. Créer un projet sur Supabase.",
            "2. Exporter depuis Clever Cloud : pg_dump --no-owner $OLD_DATABASE_URL > backup.sql",
            "3. Importer dans Supabase via l'interface ou psql.",
            "4. Vérifier l'intégrité et les triggers.",
            "5. Mettre à jour DATABASE_URL.",
            "6. Redémarrer le BFF et vérifier le démarrage.",
        ],
        "data_migration": "Migration complète requise.",
        "downtime": "Quelques minutes à quelques heures selon la taille.",
        "risks": [
            "Supabase utilise PgBouncer : vérifier la compatibilité avec SQLAlchemy asyncpg.",
            "Utiliser l'URL de connexion directe (port 5432), pas celle de PgBouncer.",
            "Les triggers PL/pgSQL sont supportés.",
        ],
        "rollback": "Remettre l'ancienne DATABASE_URL.",
    },
    # Mistral → OpenAI-compatible (IA)
    ("mistral", "openai"): {
        "steps": [
            "1. Obtenir une clé API OpenAI.",
            "2. Mettre à jour les variables d'environnement :",
            "   AI_PROVIDER=openai",
            "   AI_MODEL=gpt-4o (ou autre modèle).",
            "   AI_BASE_URL=https://api.openai.com/v1",
            "   AI_API_KEY=<clé_openai>",
            "3. Supprimer ou conserver MISTRAL_API_KEY pour la supervision financière.",
            "4. Redéployer le BFF.",
            "5. Tester l'Agent IA dans l'interface.",
        ],
        "data_migration": "Aucune — l'historique financier Mistral est conservé en base.",
        "downtime": "Aucun.",
        "risks": [
            "Les prompts optimisés pour Mistral peuvent nécessiter un ajustement.",
            "Les coûts par token sont différents entre fournisseurs.",
            "La supervision financière Mistral reste disponible si MISTRAL_API_KEY est conservée.",
        ],
        "rollback": "Remettre AI_PROVIDER=mistral et les variables Mistral.",
    },
    # Stripe → (générique)
    ("stripe", "mollie"): {
        "steps": [
            "1. Créer un compte Mollie.",
            "2. Exporter les données clients et abonnements Stripe avant migration.",
            "3. Reconfigurer l'intégration paiement dans l'application BâtiSwift.",
            "4. Mettre à jour les webhooks.",
            "5. Tester les paiements en mode test.",
            "6. Basculer en production.",
        ],
        "data_migration": "Les données Stripe restent en base pour l'historique. "
        "Les nouvelles transactions seront enregistrées sous le fournisseur Mollie.",
        "downtime": "Selon l'implémentation côté Agent BTP.",
        "risks": [
            "Les abonnements actifs Stripe ne peuvent pas être migrés automatiquement.",
            "Les clients devront re-renseigner leur moyen de paiement.",
            "Nécessite une modification du code de l'Agent BTP.",
        ],
        "rollback": "Réactiver Stripe dans l'Agent BTP.",
    },
}


def _get_guide(from_id: str, to_id: str) -> dict | None:
    return _SWITCHING_GUIDES.get((from_id, to_id))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/providers")
async def catalog_providers(request: Request) -> list[dict]:
    """Retourne le catalogue complet des prestataires avec leur statut de configuration."""
    await current_session(request)
    require_session(request)
    settings = request.app.state.settings
    return build_catalog_response(settings)


@router.get("/providers/{provider_id}")
async def catalog_provider_detail(provider_id: str, request: Request) -> dict:
    """Retourne la fiche détaillée d'un prestataire."""
    await current_session(request)
    require_session(request)
    provider = get_provider(provider_id)
    if provider is None:
        return JSONResponse(
            status_code=404,
            content={"detail": f"Fournisseur inconnu : {provider_id}"},
        )
    settings = request.app.state.settings
    catalog = build_catalog_response(settings)
    # Retrouver l'entrée enrichie avec le statut
    for entry in catalog:
        if entry["id"] == provider_id:
            # Ajouter les guides de switching disponibles
            guides_available = []
            for from_id, to_id in _SWITCHING_GUIDES:
                if from_id == provider_id:
                    alt = get_provider(to_id)
                    if alt:
                        guides_available.append(
                            {
                                "to_id": to_id,
                                "to_name": alt.name,
                                "url": f"/api/catalog/switching-guide/{from_id}/{to_id}",
                            }
                        )
            entry["switching_guides"] = guides_available
            return entry
    # Ne devrait jamais arriver si le catalogue est cohérent
    return JSONResponse(status_code=500, content={"detail": "Erreur interne catalogue"})


@router.get("/active")
async def catalog_active(request: Request) -> dict:
    """Retourne la liste des fournisseurs actifs par service (catégorie)."""
    await current_session(request)
    require_session(request)
    settings = request.app.state.settings

    # Reconstruction de l'ensemble des vars configurées (identique à build_catalog_response)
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
    ]
    for var, value in _check:
        if value is not None:
            configured.add(var)

    by_category: dict[str, list[dict]] = {}
    for provider in PROVIDER_CATALOG:
        status = assess_status(provider, configured)
        entry = {
            "id": provider.id,
            "name": provider.name,
            "status": status,
            "scope": provider.scope,
            "features_provided": provider.features_provided,
        }
        cat = provider.category
        by_category.setdefault(cat, []).append(entry)

    return {
        "by_category": by_category,
        "summary": {
            cat: {
                "active": sum(1 for p in providers if p["status"] == "active"),
                "available": sum(1 for p in providers if p["status"] == "available"),
                "testing": sum(1 for p in providers if p["status"] == "testing"),
                "inactive": sum(1 for p in providers if p["status"] == "inactive"),
            }
            for cat, providers in by_category.items()
        },
    }


@router.get("/switching-guide/{from_id}/{to_id}")
async def switching_guide(from_id: str, to_id: str, request: Request) -> dict:
    """Retourne la procédure de remplacement entre deux fournisseurs."""
    await current_session(request)
    require_session(request)

    from_provider = get_provider(from_id)
    to_provider = get_provider(to_id)

    if from_provider is None:
        return JSONResponse(
            status_code=404, content={"detail": f"Fournisseur source inconnu : {from_id}"}
        )
    if to_provider is None:
        return JSONResponse(
            status_code=404, content={"detail": f"Fournisseur cible inconnu : {to_id}"}
        )
    if from_provider.category != to_provider.category:
        return JSONResponse(
            status_code=422,
            content={
                "detail": (
                    f"Les fournisseurs '{from_id}' ({from_provider.category}) et "
                    f"'{to_id}' ({to_provider.category}) ne sont pas dans la même catégorie."
                )
            },
        )

    guide = _get_guide(from_id, to_id)
    return {
        "from": {
            "id": from_provider.id,
            "name": from_provider.name,
            "category": from_provider.category,
        },
        "to": {"id": to_provider.id, "name": to_provider.name, "category": to_provider.category},
        "guide_available": guide is not None,
        "steps": guide.get("steps", []) if guide else [],
        "data_migration": guide.get("data_migration", "Non documenté.")
        if guide
        else "Non documenté.",
        "downtime": guide.get("downtime", "Non documenté.") if guide else "Non documenté.",
        "risks": guide.get("risks", []) if guide else [],
        "rollback": guide.get("rollback", "Non documenté.") if guide else "Non documenté.",
        "new_env_required": to_provider.required_env,
        "note": (
            "Ce guide est indicatif. Toute migration nécessite une validation humaine "
            "et une sauvegarde préalable des données."
        )
        if not guide
        else None,
    }


@router.get("/categories")
async def catalog_categories(request: Request) -> list[dict]:
    """Retourne les catégories disponibles et leurs fournisseurs."""
    await current_session(request)
    require_session(request)
    categories: dict[str, list[str]] = {}
    for provider in PROVIDER_CATALOG:
        categories.setdefault(provider.category, []).append(provider.id)
    return [{"category": cat, "provider_ids": ids} for cat, ids in categories.items()]
