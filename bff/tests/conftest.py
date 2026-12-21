"""Fixtures partagées des tests du BFF."""

from __future__ import annotations

import socket
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isole chaque test des variables d'environnement de la machine."""
    for name in (
        "APP_ENV",
        "APP_VERSION",
        "APP_NAME",
        "DEBUG",
        "LOG_LEVEL",
        "SESSION_SECRET",
        "ALLOWED_HOSTS",
        "DATABASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    # Les tests ne doivent JAMAIS lire le .env local de la machine : il peut
    # contenir d'anciennes informations de connexion sans rapport avec les tests.
    monkeypatch.setitem(Settings.model_config, "env_file", None)


@pytest.fixture()
def settings() -> Settings:
    return Settings(app_env="test", log_level="WARNING")


@pytest.fixture()
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def app_with_validation(app: FastAPI) -> FastAPI:
    """Ajoute une route de test pour exercer la validation FastAPI."""

    @app.get("/_test/validate", include_in_schema=False)
    async def _validate(limit: int = 1) -> dict[str, int]:
        return {"limit": limit}

    return app


@pytest.fixture()
def app_with_failure(app: FastAPI) -> FastAPI:
    """Ajoute une route de test qui échoue volontairement."""

    @app.get("/_test/failure", include_in_schema=False)
    async def _failure() -> None:
        raise RuntimeError("détail interne à ne pas exposer")

    return app


_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _is_loopback(address: object) -> bool:
    """La boucle locale est autorisée : asyncio l'utilise pour son auto-pipe."""
    return isinstance(address, tuple) and bool(address) and str(address[0]) in _LOOPBACK


@pytest.fixture()
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Interdit toute connexion réseau sortante pendant le test."""
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_create_connection = socket.create_connection

    def _blocked() -> None:
        raise AssertionError("Un appel réseau a été tenté pendant un test isolé.")

    def _connect(self: socket.socket, address: object, *args: object, **kwargs: object) -> object:
        if _is_loopback(address):
            return original_connect(self, address, *args, **kwargs)  # type: ignore[arg-type]
        _blocked()

    def _connect_ex(
        self: socket.socket, address: object, *args: object, **kwargs: object
    ) -> object:
        if _is_loopback(address):
            return original_connect_ex(self, address, *args, **kwargs)  # type: ignore[arg-type]
        _blocked()

    def _create_connection(address: object, *args: object, **kwargs: object) -> object:
        if _is_loopback(address):
            return original_create_connection(address, *args, **kwargs)  # type: ignore[arg-type]
        _blocked()

    monkeypatch.setattr(socket.socket, "connect", _connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _connect_ex)
    monkeypatch.setattr(socket, "create_connection", _create_connection)
