import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from backend.core.config import get_settings
from backend.core.exceptions import AuthenticationError

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def create_access_token(
    *,
    user_id: UUID,
    email: str,
    expires_minutes: int | None = None,
) -> str:
    """Create a signed JWT access token for a user."""
    settings = get_settings()
    ttl = expires_minutes or settings.jwt_access_token_expire_minutes
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid or expired access token") from exc
    if payload.get("type") != "access" or not payload.get("sub"):
        raise AuthenticationError("Invalid token payload")
    return payload


def generate_api_key(prefix: str = "ctx_live") -> tuple[str, str, str]:
    """Generate a new API key returning (plaintext_key, key_prefix, hmac_hash)."""
    secret_part = secrets.token_urlsafe(32)
    plaintext = f"{prefix}_{secret_part}"
    key_prefix = plaintext[:16]
    key_hash = hash_api_key(plaintext)
    return plaintext, key_prefix, key_hash


def hash_api_key(plaintext_key: str) -> str:
    """Compute a deterministic HMAC-SHA256 digest of an API key."""
    settings = get_settings()
    digest = hmac.new(
        settings.api_key_hmac_secret.encode("utf-8"),
        plaintext_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest
