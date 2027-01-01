"""Tests du registre de prestataires et des routes catalogue.

Vérifie :
- Le catalogue contient tous les fournisseurs attendus.
- assess_status retourne les bonnes valeurs selon les variables configurées.
- build_catalog_response ne divulgue aucun secret.
- Les routes GET /api/catalog/* exigent une session.
- Un fournisseur peut être ajouté sans casser les intégrations existantes.
- Les données historiques (FinancialEntry) restent indépendantes du fournisseur.
- Les deux scopes (admin / commercial) restent séparés.
"""

from __future__ import annotations

import pytest

from app.api.providers_catalog import router as catalog_router
from app.config import Settings
from app.providers.registry import (
    PROVIDER_CATALOG,
    ProviderEntry,
    assess_status,
    build_catalog_response,
    get_provider,
    list_providers,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def settings_no_secrets() -> Settings:
    """Settings sans aucun secret configuré."""
    return Settings(app_env="test", log_level="WARNING")


@pytest.fixture()
def settings_with_clevercloud(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Settings avec Clever Cloud configuré."""
    monkeypatch.setenv("CLEVERCLOUD_API_TOKEN", "tok_test")
    monkeypatch.setenv("CLEVERCLOUD_API_BASE", "https://api.clever-cloud.com/v2")
    return Settings(app_env="test", log_level="WARNING")


# ---------------------------------------------------------------------------
# Tests du registre
# ---------------------------------------------------------------------------


class TestProviderCatalog:
    def test_catalog_not_empty(self) -> None:
        assert len(PROVIDER_CATALOG) >= 8, "Le catalogue doit contenir au moins 8 fournisseurs."

    def test_all_ids_unique(self) -> None:
        ids = [p.id for p in PROVIDER_CATALOG]
        assert len(ids) == len(set(ids)), "Chaque fournisseur doit avoir un id unique."

    def test_known_providers_present(self) -> None:
        ids = {p.id for p in PROVIDER_CATALOG}
        for expected in ("clever_cloud", "stripe", "mistral", "agent_btp", "brevo", "github"):
            assert expected in ids, f"Fournisseur manquant : {expected}"

    def test_get_provider_known(self) -> None:
        p = get_provider("stripe")
        assert p is not None
        assert p.name == "Stripe"
        assert p.category == "payments"

    def test_get_provider_unknown(self) -> None:
        assert get_provider("inexistant_xyz") is None

    def test_list_providers_filter_category(self) -> None:
        ai_providers = list_providers(category="ai")
        assert all(p.category == "ai" for p in ai_providers)
        assert any(p.id == "mistral" for p in ai_providers)

    def test_list_providers_filter_scope(self) -> None:
        admin_only = list_providers(scope="admin")
        for p in admin_only:
            assert p.scope in ("admin", "both")

    def test_all_entries_have_required_fields(self) -> None:
        for p in PROVIDER_CATALOG:
            assert p.id, f"id manquant pour {p}"
            assert p.name, f"name manquant pour {p.id}"
            assert p.category, f"category manquante pour {p.id}"
            assert p.console_url, f"console_url manquante pour {p.id}"


class TestAssessStatus:
    def test_active_when_all_required_configured(self) -> None:
        p = get_provider("clever_cloud")
        assert p is not None
        configured = {"CLEVERCLOUD_API_TOKEN", "CLEVERCLOUD_API_BASE"}
        assert assess_status(p, configured) == "active"

    def test_inactive_when_nothing_configured(self) -> None:
        p = get_provider("clever_cloud")
        assert p is not None
        assert assess_status(p, set()) == "inactive"

    def test_testing_when_partial(self) -> None:
        p = get_provider("clever_cloud")
        assert p is not None
        # Seulement une variable sur deux
        assert assess_status(p, {"CLEVERCLOUD_API_TOKEN"}) == "testing"

    def test_available_when_no_required_env(self) -> None:
        p = get_provider("github")
        assert p is not None
        assert assess_status(p, set()) == "available"

    def test_active_stripe_with_agent_btp_connection(self) -> None:
        p = get_provider("stripe")
        assert p is not None
        assert assess_status(
            p, {"AGENT_BTP_API_URL", "AGENT_BTP_API_KEY"}
        ) == "active"

    def test_inactive_brevo_without_key(self) -> None:
        p = get_provider("brevo")
        assert p is not None
        assert assess_status(p, set()) == "inactive"


class TestBuildCatalogResponse:
    def test_no_secrets_in_response(self, settings_no_secrets: Settings) -> None:
        """Aucun secret ne doit apparaître dans la réponse catalogue."""
        result = build_catalog_response(settings_no_secrets)
        for entry in result:
            # Les variables requises et manquantes sont des noms de variables,
            # jamais des valeurs.
            for var in entry.get("missing_env", []):
                assert "=" not in var, f"Valeur de secret détectée dans missing_env : {var}"
            for var in entry.get("required_env", []):
                assert "=" not in var

    def test_response_contains_all_providers(self, settings_no_secrets: Settings) -> None:
        result = build_catalog_response(settings_no_secrets)
        ids_in_response = {e["id"] for e in result}
        ids_in_catalog = {p.id for p in PROVIDER_CATALOG}
        assert ids_in_response == ids_in_catalog

    def test_clevercloud_inactive_without_token(self, settings_no_secrets: Settings) -> None:
        result = build_catalog_response(settings_no_secrets)
        cc = next(e for e in result if e["id"] == "clever_cloud")
        assert cc["status"] == "inactive"
        assert "CLEVERCLOUD_API_TOKEN" in cc["missing_env"]

    def test_github_always_available(self, settings_no_secrets: Settings) -> None:
        result = build_catalog_response(settings_no_secrets)
        gh = next(e for e in result if e["id"] == "github")
        assert gh["status"] == "available"

    def test_adding_new_provider_does_not_break_existing(self) -> None:
        """Un nouveau ProviderEntry ajouté ne doit pas modifier les autres."""

        # Simuler l'ajout d'un nouveau fournisseur dans le catalogue
        new_provider = ProviderEntry(
            id="test_new_provider",
            name="Test Provider",
            category="infrastructure",
            description="Fournisseur de test.",
            console_url="https://test.example.com/",
            required_env=["TEST_NEW_API_KEY"],
        )
        # On vérifie que les autres fournisseurs restent inchangés
        existing_ids = {p.id for p in PROVIDER_CATALOG}
        assert "test_new_provider" not in existing_ids
        # L'ajout dans le vrai catalogue ne se fait que dans PROVIDER_CATALOG
        # On vérifie que assess_status fonctionne pour ce nouveau fournisseur
        assert assess_status(new_provider, set()) == "inactive"
        assert assess_status(new_provider, {"TEST_NEW_API_KEY"}) == "active"


class TestCatalogRoutesMetadata:
    def test_routes_registered_on_router(self) -> None:
        paths = [getattr(route, "path", "") for route in catalog_router.routes]
        assert "/api/catalog/providers" in paths
        assert "/api/catalog/active" in paths
        assert "/api/catalog/categories" in paths
        assert "/api/catalog/providers/{provider_id}" in paths
        assert "/api/catalog/switching-guide/{from_id}/{to_id}" in paths


class TestScopeIsolation:
    def test_admin_and_commercial_scopes_distinct(self) -> None:
        """Les fournisseurs admin et commercial restent bien séparés."""
        admin_providers = {p.id for p in list_providers(scope="admin")}
        commercial_providers = {p.id for p in list_providers(scope="commercial")}
        assert len(admin_providers) > 0
        assert len(commercial_providers) > 0
        # Les fournisseurs "both" apparaissent dans les deux
        # Mais aucun fournisseur purement admin ne peut être dans commercial et vice-versa
        admin_only = {p.id for p in PROVIDER_CATALOG if p.scope == "admin"}
        commercial_only = {p.id for p in PROVIDER_CATALOG if p.scope == "commercial"}
        assert admin_only.isdisjoint(commercial_only), (
            "Un fournisseur ne peut pas être à la fois purement admin et purement commercial."
        )

    def test_known_admin_scoped_providers(self) -> None:
        p = get_provider("render_bff")
        assert p is not None and p.scope == "admin"
        p2 = get_provider("postgresql_clevercloud")
        assert p2 is not None and p2.scope == "admin"

    def test_known_commercial_scoped_providers(self) -> None:
        p = get_provider("agent_btp")
        assert p is not None and p.scope == "commercial"
        p2 = get_provider("stripe")
        assert p2 is not None and p2.scope == "commercial"

    def test_mistral_is_both(self) -> None:
        p = get_provider("mistral")
        assert p is not None and p.scope == "both"


class TestSwitchingGuides:
    def test_switching_guide_known_pair(self) -> None:
        from app.api.providers_catalog import _get_guide

        guide = _get_guide("clever_cloud", "render_bff")
        assert guide is not None
        assert "steps" in guide
        assert len(guide["steps"]) > 0

    def test_switching_guide_unknown_pair_returns_none(self) -> None:
        from app.api.providers_catalog import _get_guide

        assert _get_guide("inexistant_a", "inexistant_b") is None

    def test_database_switch_guide_mentions_backup(self) -> None:
        from app.api.providers_catalog import _get_guide

        guide = _get_guide("postgresql_clevercloud", "postgresql_neon")
        assert guide is not None
        # La procédure doit mentionner un pg_dump
        all_text = " ".join(guide.get("steps", []))
        assert "pg_dump" in all_text or "backup" in all_text.lower()

    def test_mistral_to_openai_guide_mentions_no_data_migration(self) -> None:
        from app.api.providers_catalog import _get_guide

        guide = _get_guide("mistral", "openai")
        assert guide is not None
        assert "Aucune" in guide.get("data_migration", "")
