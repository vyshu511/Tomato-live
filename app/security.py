"""Password hashing (scrypt), JWT issue/verify and role checks."""
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config
from .errors import APIError

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(actual.hex(), digest)


def make_token(user_id: str, role: str) -> str:
    expires = datetime.now(timezone.utc) + timedelta(days=7)
    return jwt.encode({"sub": user_id, "role": role, "exp": expires}, config.JWT_SECRET, "HS256")


@dataclass
class Actor:
    id: str
    role: str


def current_actor(cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Actor:
    if cred is None:
        raise APIError(401, "UNAUTHENTICATED", "Bearer token required")
    try:
        claims = jwt.decode(cred.credentials, config.JWT_SECRET, algorithms=["HS256"],
                            options={"require": ["sub", "role", "exp"]})
    except jwt.PyJWTError:
        raise APIError(401, "UNAUTHENTICATED", "Invalid or expired token")
    return Actor(claims["sub"], claims["role"])


def require(*roles: str):
    """Dependency that admits only the listed roles."""
    def check(actor: Actor = Depends(current_actor)) -> Actor:
        if actor.role not in roles:
            raise APIError(403, "FORBIDDEN", f"Requires role: {', '.join(roles)}")
        return actor
    return check
