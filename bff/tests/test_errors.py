"""Tests de la gestion centralisée des erreurs (RFC 7807)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

PROBLEM_PREFIX = "application/problem+json"


def _assert_problem(response, expected_status: int) -> dict:
    assert response.status_code == expected_status
    assert response.headers["content-type"].startswith(PROBLEM_PREFIX)

    body = response.json()
    assert body["status"] == expected_status
    assert body["title"]
    assert body["detail"]
    assert body["instance"] == response.request.url.path
    assert body["request_id"] == response.headers["X-Request-ID"]
    return body


def test_unknown_route_returns_problem_json(client: TestClient) -> None:
    body = _assert_problem(client.get("/route-inconnue"), 404)
    assert body["title"] == "Ressource introuvable"


def test_method_not_allowed_returns_problem_json(client: TestClient) -> None:
    _assert_problem(client.post("/healthz"), 405)


def test_validation_error_does_not_echo_input(app_with_validation: FastAPI) -> None:
    with TestClient(app_with_validation) as validation_client:
        response = validation_client.get(
            "/_test/validate", params={"limit": "valeur-secrete-123"}
        )

    body = _assert_problem(response, 422)
    assert "valeur-secrete-123" not in response.text
    assert body["errors"][0]["loc"] == ["query", "limit"]


def test_internal_error_is_masked(app_with_failure: FastAPI) -> None:
    with TestClient(app_with_failure, raise_server_exceptions=False) as failing_client:
        response = failing_client.get("/_test/failure")

    body = _assert_problem(response, 500)
    assert body["title"] == "Erreur interne"
    assert "détail interne" not in response.text
    assert "RuntimeError" not in response.text
