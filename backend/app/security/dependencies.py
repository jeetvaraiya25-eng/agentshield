"""Route dependencies that accept either a human cookie or an agent API key.

A human session is never accepted as an agent key, and an agent key is never
accepted as a human session.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.database.models import Agent, AgentCredential, User, UserSession
from app.security.request_limits import limit_invalid_credential, limit_invalid_session, limit_unauthenticated
from app.security.credentials import (
    AuthenticationNotConfigured,
    csrf_matches,
    parse_agent_key,
    parse_user_token,
    secret_matches,
)

SESSION_COOKIE = "agentshield_session"
CSRF_COOKIE = "agentshield_csrf"


@dataclass
class HumanAuth:
    """The logged-in person and the session row that proved it."""

    user: User
    session: UserSession


def cookies_are_secure() -> bool:
    """Production cookies include the Secure flag. Local development does not."""
    return settings.environment.strip().lower() == "production"


def resolved_cookie_samesite() -> str:
    """Return the configured SameSite value. None is refused unless cookies are Secure."""
    value = settings.cookie_samesite.strip().lower()
    if value not in {"lax", "strict", "none"} or (value == "none" and not cookies_are_secure()):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured.",
        )
    return value


def attach_auth_cookies(response: Response, session_token: str, csrf_token: str) -> None:
    """Store the session in an HttpOnly cookie and the CSRF token in a readable cookie."""
    secure = cookies_are_secure()
    samesite = resolved_cookie_samesite()
    max_age = settings.session_ttl_hours * 60 * 60
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite=samesite,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=max_age,
        httponly=False,
        secure=secure,
        samesite=samesite,
        path="/",
    )


def clear_auth_cookies(response: Response) -> None:
    """Remove both auth cookies using the same path and flags they were set with."""
    secure = cookies_are_secure()
    samesite = resolved_cookie_samesite()
    response.delete_cookie(SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite=samesite)
    response.delete_cookie(CSRF_COOKIE, path="/", secure=secure, httponly=False, samesite=samesite)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> HumanAuth:
    """Read the human session cookie. Agent API keys are rejected."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        limit_unauthenticated()
        raise _required()
    parsed = parse_user_token(token)
    if parsed is None:
        limit_invalid_session()
        raise _invalid_session()
    session_id, secret = parsed
    try:
        row = db.get(UserSession, session_id)
        stored_hash = row.secret_hash if row is not None else None
        if not secret_matches(secret, stored_hash) or row is None:
            limit_invalid_session()
            raise _invalid_session()
        if row.revoked_at is not None or _is_expired(row.expires_at):
            limit_invalid_session()
            raise _invalid_session()
        user = db.get(User, row.user_id)
    except AuthenticationNotConfigured:
        raise _not_configured()
    except SQLAlchemyError:
        raise _database_unavailable()
    if user is None or user.status != "active":
        limit_invalid_session()
        raise _invalid_session()
    return HumanAuth(user=user, session=row)


def require_csrf(request: Request, auth: HumanAuth = Depends(get_current_user)) -> HumanAuth:
    """Require a CSRF header that matches the cookie and the session hash."""
    header = request.headers.get("x-csrf-token")
    cookie = request.cookies.get(CSRF_COOKIE)
    try:
        matches = csrf_matches(header, cookie, auth.session.csrf_hash)
    except AuthenticationNotConfigured:
        raise _not_configured()
    if not matches:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token is missing or invalid.")
    return auth


def get_authenticated_agent(request: Request, db: Session = Depends(get_db)) -> Agent:
    """Read the bearer API key. Human session cookies are ignored here."""
    token = _bearer_token(request)
    if token is None:
        limit_unauthenticated()
        raise _required()
    parsed = parse_agent_key(token)
    if parsed is None:
        limit_invalid_credential()
        raise _invalid_key()
    key_id, secret = parsed
    try:
        credential = db.scalar(select(AgentCredential).where(AgentCredential.key_id == key_id))
        stored_hash = credential.secret_hash if credential is not None else None
        if not secret_matches(secret, stored_hash) or credential is None:
            limit_invalid_credential()
            raise _invalid_key()
        if credential.status != "active" or credential.revoked_at is not None:
            limit_invalid_credential()
            raise _invalid_key()
        agent = db.get(Agent, credential.agent_id)
    except AuthenticationNotConfigured:
        raise _not_configured()
    except SQLAlchemyError:
        raise _database_unavailable()
    if agent is None:
        limit_invalid_credential()
        raise _invalid_key()
    return agent


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _is_expired(expires_at: datetime) -> bool:
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= datetime.now(timezone.utc)


def _required() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication is required.")


def _invalid_session() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session.")


def _invalid_key() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key.")


def _not_configured() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication is not configured.",
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )
