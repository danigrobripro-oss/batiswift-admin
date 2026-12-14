"""Client OIDC : découverte, PKCE, échange de code, validation stricte."""

from __future__ import annotations

import hashlib
import ipaddress
import time
from urllib.parse import urlencode, urlsplit

import httpx
import jwt

from app.auth.tokens import constant_time_equals, sha256_hex
from app.config import Settings


class OidcError(Exception):
    status_code = 401
    title = "Authentification échouée"
    detail = "La connexion n'a pas pu être validée."

    def __init__(self, detail: str | None = None) -> None:
        if detail is not None:
            self.detail = detail
        super().__init__(self.detail)


class MfaRequiredError(OidcError):
    status_code = 403
    title = "Authentification multifacteur requise"
    detail = "Le niveau d'authentification requis n'est pas démontré."


class OidcClient:
    def __init__(self, settings: Settings, *, http: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._http = http or httpx.AsyncClient(timeout=10.0)
        self._metadata: dict | None = None
        self._jwks: dict | None = None
        self._jwks_fetched_at = 0.0

    async def metadata(self) -> dict:
        if self._metadata is None:
            assert self._settings.oidc_issuer
            url = self._settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
            try:
                response = await self._http.get(url)
                response.raise_for_status()
                metadata = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise OidcError(detail="Découverte du fournisseur OIDC impossible.") from exc

            if not isinstance(metadata, dict) or metadata.get("issuer") != self._settings.oidc_issuer:
                raise OidcError(detail="L'émetteur de la découverte OIDC ne correspond pas.")

            for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                endpoint = metadata.get(name)
                try:
                    parsed = urlsplit(endpoint) if isinstance(endpoint, str) else urlsplit("")
                    hostname = parsed.hostname
                    _ = parsed.port
                    loopback_http = (
                        not self._settings.is_production
                        and parsed.scheme == "http"
                        and hostname is not None
                        and (
                            hostname.lower() == "localhost"
                            or ipaddress.ip_address(hostname).is_loopback
                        )
                    )
                    valid_endpoint = (
                        (parsed.scheme == "https" or loopback_http)
                        and bool(hostname)
                        and not parsed.username
                        and not parsed.password
                        and not parsed.fragment
                    )
                except ValueError:
                    valid_endpoint = False
                if not valid_endpoint:
                    raise OidcError(detail=f"Point de terminaison OIDC invalide : {name}.")

            self._metadata = metadata
        return self._metadata

    async def jwks(self) -> dict:
        if self._jwks is None or time.time() - self._jwks_fetched_at > 600:
            metadata = await self.metadata()
            response = await self._http.get(metadata["jwks_uri"])
            response.raise_for_status()
            self._jwks = response.json()
            self._jwks_fetched_at = time.time()
        return self._jwks

    def authorize_url(self, *, state: str, nonce: str, code_challenge: str) -> str:
        assert self._settings.oidc_issuer and self._settings.oidc_client_id
        metadata = self._metadata or {}
        endpoint = metadata.get("authorization_endpoint")
        if not endpoint:
            raise OidcError(detail="Fournisseur OIDC non découvert.")
        params = {
            "response_type": "code",
            "client_id": self._settings.oidc_client_id,
            "redirect_uri": self._settings.oidc_redirect_uri,
            "scope": self._settings.oidc_scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "acr_values": self._settings.oidc_expected_acr,
        }
        return f"{endpoint}?{urlencode(params)}"

    async def exchange_code(self, code: str, code_verifier: str) -> dict:
        metadata = await self.metadata()
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._settings.oidc_redirect_uri,
            "client_id": self._settings.oidc_client_id,
            "code_verifier": code_verifier,
        }
        if self._settings.oidc_client_secret:
            data["client_secret"] = self._settings.oidc_client_secret.get_secret_value()
        response = await self._http.post(metadata["token_endpoint"], data=data)
        if response.status_code != 200:
            raise OidcError(detail="Échange de code refusé par le fournisseur.")
        payload = response.json()
        if "id_token" not in payload:
            raise OidcError(detail="Réponse du fournisseur incomplète.")
        return payload

    async def validate_id_token(self, id_token: str, *, nonce_hash: str) -> dict:
        assert self._settings.oidc_client_id and self._settings.oidc_issuer
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError as exc:
            raise OidcError() from exc

        jwks = await self.jwks()
        key_data = next(
            (key for key in jwks.get("keys", []) if key.get("kid") == header.get("kid")), None
        )
        if key_data is None:
            raise OidcError(detail="Clé de signature inconnue.")

        try:
            claims = jwt.decode(
                id_token,
                jwt.algorithms.RSAAlgorithm.from_jwk(key_data),
                algorithms=["RS256", "PS256"],
                audience=self._settings.oidc_client_id,
                issuer=self._settings.oidc_issuer,
                options={"require": ["exp", "iat", "aud", "iss", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise OidcError() from exc

        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise OidcError(detail="Sujet OIDC invalide.")
        authorized_party = claims.get("azp")
        if authorized_party is not None and authorized_party != self._settings.oidc_client_id:
            raise OidcError(detail="Destinataire autorisé OIDC invalide.")
        audience = claims.get("aud")
        if isinstance(audience, list) and len(audience) > 1:
            if authorized_party != self._settings.oidc_client_id:
                raise OidcError(detail="Destinataire autorisé OIDC absent ou invalide.")

        nonce = claims.get("nonce")
        if not isinstance(nonce, str) or not constant_time_equals(sha256_hex(nonce), nonce_hash):
            raise OidcError(detail="Nonce invalide.")

        expected_acr = self._settings.oidc_expected_acr
        if not expected_acr or claims.get("acr") != expected_acr:
            raise MfaRequiredError()
        return claims


def pkce_challenge(verifier: str) -> str:
    """Utilitaire de test : challenge S256 d'un verifier."""
    import base64

    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
