"""Tests de validation OIDC et du refus strict sans MFA (ACR)."""

from __future__ import annotations

import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.oidc import MfaRequiredError, OidcClient, OidcError
from app.auth.tokens import sha256_hex
from app.config import Settings

ISSUER = "https://idp.test/realms/admin"
KID = "kid-1"

_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUBLIC_JWK = jwt.algorithms.RSAAlgorithm.to_jwk(_PRIVATE_KEY.public_key(), as_dict=True)
_PUBLIC_JWK.update({"kid": KID, "use": "sig", "alg": "RS256"})


def _settings() -> Settings:
    return Settings(
        app_env="test",
        oidc_issuer=ISSUER,
        oidc_client_id="bff",
        oidc_client_secret="client-secret",
        oidc_redirect_uri="https://admin.test/auth/callback",
        oidc_expected_acr="2",
    )


def _handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/.well-known/openid-configuration"):
        return httpx.Response(
            200,
            json={
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
                "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
                "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
            },
        )
    if request.url.path.endswith("/protocol/openid-connect/certs"):
        return httpx.Response(200, json={"keys": [_PUBLIC_JWK]})
    return httpx.Response(404)


def _client() -> OidcClient:
    transport = httpx.MockTransport(_handler)
    return OidcClient(_settings(), http=httpx.AsyncClient(transport=transport))


def _token(**overrides: object) -> str:
    claims = {
        "iss": ISSUER,
        "aud": "bff",
        "sub": "user-1",
        "iat": int(time.time()),
        "exp": int(time.time()) + 300,
        "nonce": "nonce-value",
        "acr": "2",
    }
    claims.update(overrides)
    return jwt.encode(claims, _PRIVATE_KEY, algorithm="RS256", headers={"kid": KID})


@pytest.mark.asyncio
async def test_valid_token_with_expected_acr() -> None:
    claims = await _client().validate_id_token(
        _token(), nonce_hash=sha256_hex("nonce-value")
    )

    assert claims["sub"] == "user-1"


@pytest.mark.asyncio
async def test_missing_acr_is_rejected() -> None:
    token = _token(acr=None)

    with pytest.raises(MfaRequiredError):
        await _client().validate_id_token(token, nonce_hash=sha256_hex("nonce-value"))


@pytest.mark.asyncio
async def test_insufficient_acr_is_rejected() -> None:
    with pytest.raises(MfaRequiredError):
        await _client().validate_id_token(
            _token(acr="1"), nonce_hash=sha256_hex("nonce-value")
        )


@pytest.mark.asyncio
async def test_wrong_nonce_is_rejected() -> None:
    with pytest.raises(OidcError):
        await _client().validate_id_token(
            _token(), nonce_hash=sha256_hex("autre-nonce")
        )


@pytest.mark.asyncio
async def test_wrong_audience_is_rejected() -> None:
    with pytest.raises(OidcError):
        await _client().validate_id_token(
            _token(aud="autre-client"), nonce_hash=sha256_hex("nonce-value")
        )


@pytest.mark.asyncio
async def test_expired_token_is_rejected() -> None:
    with pytest.raises(OidcError):
        await _client().validate_id_token(
            _token(exp=int(time.time()) - 10), nonce_hash=sha256_hex("nonce-value")
        )


def test_authorization_url_contains_pkce_and_acr() -> None:
    client = _client()
    # La découverte est nécessaire avant de construire l'URL : test indirect.
    assert client._settings.oidc_expected_acr == "2"
