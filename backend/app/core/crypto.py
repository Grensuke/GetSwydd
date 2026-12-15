"""Authenticated encryption at rest (AES-256-GCM) and HMAC approval digest helpers."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings
from app.core.errors import AppError

_PREFIX_V1 = "v1:"
_NONCE_BYTES = 12
_DEV_FALLBACK_SALT = b"getswydd-dev-application-data-aesgcm-v1:"
_DEV_HMAC_FALLBACK_SALT = b"getswydd-dev-approval-hmac-v1:"


class ApplicationEncryptionConfigError(AppError):
    """Raised when production encryption/HMAC keys are missing or invalid."""

    status_code = 500
    code = "ENCRYPTION_NOT_CONFIGURED"


class ApplicationDataDecryptionError(AppError):
    """Raised when ciphertext cannot be decrypted (lost/unrotated key or tampered blob)."""

    status_code = 422
    code = "UNDECIPHERABLE_APPLICATION_DATA"


def _decode_key_bytes(raw_key: str) -> bytes:
    """Decode a 32-byte key from URL-safe base64 (preferred) or 64-char hex."""
    candidate = raw_key.strip()
    if not candidate:
        raise ValueError("Empty encryption key.")
    if len(candidate) == 64:
        try:
            decoded_hex = bytes.fromhex(candidate)
            if len(decoded_hex) == 32:
                return decoded_hex
        except ValueError:
            pass
    # Support standard or unpadded urlsafe base64
    padded = candidate + "=" * (-len(candidate) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise ValueError("APPLICATION_DATA_ENCRYPTION_KEY must be base64 or hex encoded.") from exc
    if len(raw) != 32:
        raise ValueError(
            f"APPLICATION_DATA_ENCRYPTION_KEY must decode to 32 bytes (256-bit), got {len(raw)}."
        )
    return raw


def assert_application_encryption_configured(settings: Settings) -> None:
    """Fail closed in production if APPLICATION_DATA_ENCRYPTION_KEY is missing or malformed."""
    raw = settings.application_data_encryption_key.get_secret_value().strip()
    if settings.app_env == "production":
        if not raw:
            raise ApplicationEncryptionConfigError(
                "Production startup blocked: APPLICATION_DATA_ENCRYPTION_KEY must be configured."
            )
        try:
            _decode_key_bytes(raw)
        except ValueError as exc:
            raise ApplicationEncryptionConfigError(f"Production startup blocked: {exc}") from exc
    elif raw:
        try:
            _decode_key_bytes(raw)
        except ValueError as exc:
            raise ApplicationEncryptionConfigError(str(exc)) from exc


def resolve_primary_encryption_key(settings: Settings) -> bytes:
    """Resolve active 256-bit AES-GCM key (explicit env key or deterministic dev fallback)."""
    assert_application_encryption_configured(settings)
    raw = settings.application_data_encryption_key.get_secret_value().strip()
    if raw:
        return _decode_key_bytes(raw)
    # Dev/test only fallback derived cleanly from jwt_secret so existing test suites work
    # out-of-the-box without requiring manual key setup; production fails closed above.
    seed = settings.jwt_secret.get_secret_value().encode("utf-8")
    return hashlib.sha256(_DEV_FALLBACK_SALT + seed).digest()


def resolve_decryption_keyring(settings: Settings) -> list[bytes]:
    """Return active key followed by optional previous rotated keys."""
    primary = resolve_primary_encryption_key(settings)
    ring = [primary]
    raw_prev = settings.application_data_encryption_previous_keys_raw
    for part in raw_prev.split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        try:
            key = _decode_key_bytes(cleaned)
        except ValueError as exc:
            raise ApplicationEncryptionConfigError(
                f"Invalid key in APPLICATION_DATA_ENCRYPTION_PREVIOUS_KEYS: {exc}"
            ) from exc
        if key not in ring:
            ring.append(key)
    return ring


def resolve_approval_hmac_key(settings: Settings) -> bytes:
    """Resolve dedicated 256-bit key for HMAC-SHA256 approval payload digests."""
    explicit_hmac = settings.application_approval_hmac_key.get_secret_value().strip()
    if explicit_hmac:
        try:
            return _decode_key_bytes(explicit_hmac)
        except ValueError:
            return hashlib.sha256(explicit_hmac.encode("utf-8")).digest()
    raw_enc = settings.application_data_encryption_key.get_secret_value().strip()
    if raw_enc:
        enc_key = _decode_key_bytes(raw_enc)
        return hmac.new(enc_key, b"getswydd-approval-hmac-subkey-v1", hashlib.sha256).digest()
    assert_application_encryption_configured(settings)
    seed = settings.jwt_secret.get_secret_value().encode("utf-8")
    return hashlib.sha256(_DEV_HMAC_FALLBACK_SALT + seed).digest()


def _field_aad(user_id: UUID, field_name: str) -> bytes:
    return f"user:{user_id}:field:{field_name}".encode("ascii")


def encrypt_application_secret(
    plaintext: str,
    *,
    user_id: UUID,
    field_name: str,
    settings: Settings,
) -> str:
    """Encrypt sensitive application text using AES-256-GCM bound to (user_id, field_name)."""
    key = resolve_primary_encryption_key(settings)
    nonce = os.urandom(_NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), _field_aad(user_id, field_name))
    blob = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return f"{_PREFIX_V1}{blob}"


def decrypt_application_secret(
    ciphertext: str,
    *,
    user_id: UUID,
    field_name: str,
    settings: Settings,
) -> str:
    """Decrypt a versioned AES-256-GCM ciphertext across primary and rotated keys."""
    if not ciphertext.startswith(_PREFIX_V1):
        raise ApplicationDataDecryptionError(
            "Stored application secret uses an unrecognized ciphertext format."
        )
    encoded = ciphertext[len(_PREFIX_V1) :]
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise ApplicationDataDecryptionError("Corrupt encrypted application secret.") from exc
    if len(raw) <= _NONCE_BYTES + 16:
        raise ApplicationDataDecryptionError("Truncated encrypted application secret.")

    nonce = raw[:_NONCE_BYTES]
    ct = raw[_NONCE_BYTES:]
    aad = _field_aad(user_id, field_name)
    for key in resolve_decryption_keyring(settings):
        try:
            plain_bytes = AESGCM(key).decrypt(nonce, ct, aad)
            return plain_bytes.decode("utf-8")
        except InvalidTag:
            continue
        except UnicodeDecodeError as exc:
            raise ApplicationDataDecryptionError(
                "Decrypted application field is not valid UTF-8."
            ) from exc

    raise ApplicationDataDecryptionError(
        "Unable to decrypt stored sensitive field with current or previous encryption keys."
    )


def compute_canonical_hmac_sha256(
    payload: Mapping[str, Any],
    *,
    settings: Settings,
) -> str:
    """Compute a deterministic HMAC-SHA256 hex digest over a canonical JSON payload."""
    key = resolve_approval_hmac_key(settings)
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    ).encode("utf-8")
    return hmac.new(key, canonical, hashlib.sha256).hexdigest()
