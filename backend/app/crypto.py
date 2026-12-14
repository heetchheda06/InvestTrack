from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
from typing import Any, Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger("investtrack.crypto")

_ENC_PREFIX = "enc:"
_warned_missing_enc_key = False


def _derive_32_byte_key(raw: str) -> bytes:
    raw = raw.strip()
    # 64-char hex
    if len(raw) == 64:
        try:
            return bytes.fromhex(raw)
        except ValueError:
            pass
    # Base64-encoded 32-byte key
    try:
        decoded = base64.b64decode(raw, validate=True)
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _get_active_key_and_version() -> tuple[str, bytes]:
    global _warned_missing_enc_key
    version = os.getenv("ENCRYPTION_KEY_VERSION", "v1").strip() or "v1"
    raw = os.getenv("ENCRYPTION_KEY")
    if raw and raw.strip():
        return version, _derive_32_byte_key(raw)
    fallback = os.getenv("INVESTTRACK_SECRET_KEY") or os.getenv("SECRET_KEY") or "investtrack-dev-encryption-key"
    if not _warned_missing_enc_key:
        logger.warning(
            "ENCRYPTION_KEY not set; deriving field encryption key from SECRET_KEY. Set ENCRYPTION_KEY in production."
        )
        _warned_missing_enc_key = True
    return version, hashlib.sha256(f"enc::{fallback}".encode("utf-8")).digest()


def _get_key_for_version(version: str) -> Optional[bytes]:
    active_ver, active_key = _get_active_key_and_version()
    if version == active_ver:
        return active_key
    legacy_raw = os.getenv("ENCRYPTION_LEGACY_KEYS_JSON")
    if legacy_raw:
        try:
            mapping = json.loads(legacy_raw)
            if isinstance(mapping, dict) and version in mapping:
                return _derive_32_byte_key(str(mapping[version]))
        except Exception:
            pass
    return None


def encrypt_field(value: Optional[str]) -> Optional[str]:
    """Encrypt a sensitive string field with AES-256-GCM and a key-version prefix."""
    if value is None or value == "":
        return value
    if isinstance(value, str) and value.startswith(_ENC_PREFIX):
        # Already encrypted
        return value
    version, key = _get_active_key_and_version()
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, str(value).encode("utf-8"), None)
    blob = base64.b64encode(nonce + ciphertext).decode("ascii")
    return f"{_ENC_PREFIX}{version}:{blob}"


def decrypt_field(value: Optional[str]) -> Optional[str]:
    """Decrypt an AES-256-GCM field; returns plaintext as-is if not encrypted."""
    if value is None or not isinstance(value, str):
        return value
    if not value.startswith(_ENC_PREFIX):
        return value
    rest = value[len(_ENC_PREFIX) :]
    if ":" not in rest:
        return value
    version, blob = rest.split(":", 1)
    key = _get_key_for_version(version)
    if key is None:
        logger.error("Missing decryption key for version '%s'", version)
        return "[encrypted]"
    try:
        raw = base64.b64decode(blob)
        nonce, ciphertext = raw[:12], raw[12:]
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
        return plaintext.decode("utf-8")
    except Exception:
        logger.error("Failed to decrypt field with key version '%s'", version)
        return "[encrypted]"


def validate_no_nosql_operators(obj: Any, path: str = "") -> None:
    """Reject keys starting with '$' or containing '.' to prevent NoSQL operator injection."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if ks.startswith("$") or "." in ks:
                raise ValueError(f"Invalid key '{ks}' in request payload.")
            validate_no_nosql_operators(v, f"{path}.{ks}" if path else ks)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            validate_no_nosql_operators(item, f"{path}[{idx}]")


def sanitize_user_text(value: Optional[str]) -> Optional[str]:
    """Strip NUL and unsafe control characters from user-supplied text."""
    if value is None:
        return None
    return "".join(ch for ch in value if ch in ("\n", "\r", "\t") or ord(ch) >= 32)
