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


RECOVERY_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def generate_recovery_code() -> str:
    """Génère un code de récupération de 8 caractères au format XXXX-XXXX (haute entropie)."""
    p1 = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(4))
    p2 = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(4))
    return f"{p1}-{p2}"


def hash_recovery_code(key: str, code: str) -> str:
    """Calcule le condensat HMAC-SHA256 sécurisé d'un code de récupération."""
    normalized = code.replace("-", "").replace(" ", "").upper().strip()
    return hmac.new(key.encode("utf-8"), normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_reauth_token(key: str, user_id: str) -> str:
    """Émet un jeton éphémère de réauthentification (durée 300s)."""
    import time

    timestamp = str(int(time.time()))
    nonce = secrets.token_urlsafe(16)
    msg = f"reauth:{user_id}:{timestamp}:{nonce}"
    sig = hmac.new(key.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{timestamp}.{nonce}.{sig}"


def verify_reauth_token(key: str, user_id: str, token: str, max_age_seconds: int = 300) -> bool:
    """Vérifie un jeton de réauthentification éphémère."""
    import time

    if not token or token.count(".") != 2:
        return False
    ts_str, nonce, sig = token.split(".")
    try:
        ts = int(ts_str)
    except ValueError:
        return False
    now = int(time.time())
    if now - ts > max_age_seconds or ts > now + 30:
        return False
    msg = f"reauth:{user_id}:{ts_str}:{nonce}"
    expected = hmac.new(key.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)
