"""Password hashing and session token helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException

from . import db

SESSION_DAYS = 30


def hash_password(password: str) -> str:
    """Hash with scrypt; store as salt$hashhex."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, AttributeError):
        return False
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(digest, expected)


def issue_token() -> str:
    return secrets.token_urlsafe(32)


def session_expiry() -> str:
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    return expires.replace(microsecond=0).isoformat()


def is_expired(expires_at: str) -> bool:
    try:
        # Support both +00:00 and Z
        cleaned = expires_at.replace("Z", "+00:00")
        exp = datetime.fromisoformat(cleaned)
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return exp < datetime.now(timezone.utc)
    except ValueError:
        return True


def public_user(user: dict) -> dict:
    return {
        "id": user["id"],
        "email": user["email"],
        "display_name": user["display_name"],
    }


async def get_optional_user(
    authorization: str | None = Header(default=None),
) -> dict | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    session = db.get_session(token)
    if not session:
        return None
    if is_expired(session["expires_at"]):
        db.delete_session(token)
        return None
    return {
        "id": session["user_id"],
        "email": session["email"],
        "display_name": session["display_name"],
        "token": token,
    }


async def require_user(user: dict | None = Depends(get_optional_user)) -> dict:
    if not user:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user
