"""Primitives cryptographiques du BFF (aucun secret en dur)."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

TOKEN_BYTES = 32
CSRF_RANDOM_BYTES = 16


def new_token() -> str:
    """Jeton opaque url-safe de 256 bits."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left, right)


class TokenCipher:
    """AES-256-GCM avec AAD, clé dérivée du secret dédié."""

    VERSION = b"v1"

    def __init__(self, key: str) -> None:
        if len(key) < 32:
            raise ValueError("TOKEN_ENC_KEY trop court")
        self._aead = AESGCM(hashlib.sha256(key.encode("utf-8")).digest())

    def encrypt(self, plaintext: bytes, *, aad: bytes) -> bytes:
        nonce = os.urandom(12)
        return self.VERSION + nonce + self._aead.encrypt(nonce, plaintext, aad)

    def decrypt(self, payload: bytes, *, aad: bytes) -> bytes:
        if not payload.startswith(self.VERSION):
            raise ValueError("format de chiffrement inconnu")
        nonce = payload[2:14]
        return self._aead.decrypt(nonce, payload[14:], aad)


def issue_csrf(key: str, session_id: str) -> str:
    random_part = secrets.token_urlsafe(CSRF_RANDOM_BYTES)
    mac = hmac.new(
        key.encode("utf-8"), f"{session_id}:{random_part}".encode(), hashlib.sha256
    ).hexdigest()
    return f"{random_part}.{mac}"


def verify_csrf(key: str, session_id: str, token: str) -> bool:
    if not token or "." not in token:
        return False
    random_part, _, mac = token.partition(".")
    expected = hmac.new(
        key.encode("utf-8"), f"{session_id}:{random_part}".encode(), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, mac)
