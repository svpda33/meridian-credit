"""Argon2id password hashing, JWT access tokens, and revocable refresh-token helpers."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings, get_settings
from app.core.database import utc_now

_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


def hash_password(plain_password: str) -> str:
    """Hash a password using Argon2id."""
    if not plain_password or len(plain_password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify plaintext password against stored Argon2id hash in constant time."""
    if not plain_password or not password_hash:
        return False
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_password_rehash(password_hash: str) -> bool:
    try:
        return _password_hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


def generate_refresh_token() -> str:
    """Generate a high-entropy opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Hash refresh token with SHA-256 before persistence so raw secrets never rest in DB."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: int,
    institution_id: int,
    role_key: str,
    session_id: str,
    settings: Settings | None = None,
) -> tuple[str, int]:
    """Create a short-lived signed JWT access token bound to a DB user and session_id."""
    cfg = settings or get_settings()
    secret = cfg.require_jwt_secret()
    now = utc_now()
    ttl_seconds = int(cfg.access_token_expire_minutes) * 60
    exp = now + timedelta(seconds=ttl_seconds)

    payload: dict[str, Any] = {
        "typ": "access",
        "sub": str(user_id),
        "inst": institution_id,
        "role": role_key,
        "sid": session_id,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=cfg.jwt_algorithm)
    return token, ttl_seconds


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    """Decode and strictly verify signature, expiration, and token type."""
    cfg = settings or get_settings()
    secret = cfg.require_jwt_secret()
    payload = jwt.decode(
        token,
        secret,
        algorithms=[cfg.jwt_algorithm],
        options={"require": ["sub", "exp", "iat", "sid", "typ"]},
    )
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("Invalid token type")
    return payload
