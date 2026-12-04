"""Tests d'isolation : aucun réseau, aucun fournisseur, aucune dépendance externe."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

APP_DIR = Path(__file__).resolve().parents[1] / "app"
REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"

FORBIDDEN_ENDPOINTS = (
    "onrender.com",
    "clever-cloud.com",
    "cleverapps.io",
    "api.stripe.com",
    "infobip.com",
    "deepl.com",
    "anthropic.com",
    "generativelanguage.googleapis.com",
)

FORBIDDEN_PACKAGES = (
    "stripe",
    "anthropic",
    "google-generativeai",
    "boto3",
    "infobip",
)


def test_healthz_works_without_network(no_network: None, client: TestClient) -> None:
    assert client.get("/healthz").status_code == 200


def test_provider_endpoints_are_confined_to_adapter_layer() -> None:
    sources = sorted(
        path
        for path in APP_DIR.rglob("*.py")
        if "providers" not in path.relative_to(APP_DIR).parts
    )
    assert sources, "aucun fichier source trouvé"

    combined = "\n".join(path.read_text(encoding="utf-8") for path in sources)
    for token in FORBIDDEN_ENDPOINTS:
        assert token not in combined, f"référence fournisseur inattendue : {token}"


def test_runtime_requirements_have_no_provider_sdk() -> None:
    declared = REQUIREMENTS.read_text(encoding="utf-8").lower()
    for package in FORBIDDEN_PACKAGES:
        assert package not in declared, f"dépendance fournisseur inattendue : {package}"


def test_app_starts_without_any_provider_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "RENDER_API_KEY",
        "STRIPE_SECRET_KEY",
        "CLEVER_CLOUD_TOKEN",
        "INFOBIP_API_KEY",
        "DEEPL_API_KEY",
        "SESSION_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)

    application = create_app(Settings(app_env="test"))
    with TestClient(application) as isolated_client:
        assert isolated_client.get("/healthz").status_code == 200
