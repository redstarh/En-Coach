"""Authentication and user-ownership checks for the HTTP API."""

from __future__ import annotations

from dataclasses import dataclass
from secrets import compare_digest
from uuid import UUID

from fastapi import HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_auth_settings

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    """The user identity established for one API request."""

    id: UUID | None


def require_authenticated_user(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> AuthenticatedUser:
    """Validate the configured bearer token when API authentication is enabled."""
    settings = get_auth_settings()
    if settings.mode == "disabled":
        return AuthenticatedUser(id=None)

    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not compare_digest(credentials.credentials, settings.token)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AuthenticatedUser(id=settings.user_id)


def require_user_access(principal: AuthenticatedUser, user_id: UUID) -> None:
    """Reject access to a user resource that is not owned by the caller."""
    if principal.id is not None and principal.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="user access forbidden",
        )
