"""Verifies Supabase access tokens and applies role permissions."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.db import Session
from app.errors import AppError
from app.models import User

_bearer = HTTPBearer(auto_error=False)
# Asymmetric only: a shared-secret algorithm would let a public key be used to forge tokens.
_ALGORITHMS = ["ES256", "RS256"]


@dataclass(frozen=True, slots=True)
class CurrentUser:
    id: UUID
    email: str
    full_name: str | None
    role: str


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(get_settings().jwks_url, cache_keys=True, lifespan=600, timeout=5)


def _decode(token: str) -> dict[str, Any]:
    key = _jwks_client().get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        key,
        algorithms=_ALGORITHMS,
        audience="authenticated",
        issuer=get_settings().token_issuer,
        options={"require": ["exp", "sub", "aud", "iss"]},
        leeway=10,
    )


async def current_user(
    session: Session, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> CurrentUser:
    if credentials is None:
        raise AppError(401, "not_authenticated", "Sign in to continue.")
    try:
        claims = await asyncio.to_thread(_decode, credentials.credentials)
        user_id = UUID(claims["sub"])
    except jwt.PyJWKClientConnectionError as exc:
        raise AppError(503, "auth_unavailable", "Sign-in service is unavailable. Try again shortly.") from exc
    except (jwt.PyJWTError, ValueError) as exc:
        raise AppError(401, "invalid_token", "Your session is no longer valid. Sign in again.") from exc
    # The role is read from our own table on every request. Token claims are not
    # used, so a role change or deactivation takes effect immediately.
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError(403, "account_inactive", "This account does not have access.")
    return CurrentUser(id=user.id, email=user.email, full_name=user.full_name, role=user.role)


Authenticated = Annotated[CurrentUser, Depends(current_user)]


def require_role(*roles: str) -> Callable[[CurrentUser], Awaitable[CurrentUser]]:
    async def check(user: Authenticated) -> CurrentUser:
        if user.role not in roles:
            raise AppError(403, "forbidden", "Your role does not allow this action.")
        return user

    return check


Operator = Annotated[CurrentUser, Depends(require_role("operations_manager", "admin"))]
Reviewer = Annotated[CurrentUser, Depends(require_role("reviewer", "admin"))]
Admin = Annotated[CurrentUser, Depends(require_role("admin"))]
