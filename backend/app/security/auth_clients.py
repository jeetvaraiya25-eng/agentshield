"""Server-issued login client cookies.

The cookie is an HMAC of a random id using the existing API key pepper.
A missing or forged cookie shares one anonymous bucket. Forwarding headers
are not a client identity.
"""

from __future__ import annotations

import hmac
import secrets

from fastapi import Response

from app.security.credentials import AuthenticationNotConfigured, hash_secret
from app.security.dependencies import cookies_are_secure, resolved_cookie_samesite

CLIENT_COOKIE = "agentshield_client"
PRIOR_COOKIE = "agentshield_prior"
ANONYMOUS = "anonymous"
_MAX_AGE = 7 * 24 * 60 * 60


def issue_client_token() -> str:
    """Return a new client token. The caller stores it in the client cookie."""
    client_id = secrets.token_hex(8)
    nonce = secrets.token_hex(8)
    mac = hash_secret(f"auth-client:{client_id}.{nonce}")
    return f"{client_id}.{nonce}.{mac}"


def client_id_from_cookie(token: str | None) -> str:
    """Return the client id, or the shared anonymous id when the cookie is not valid."""
    if not token or token.count(".") != 2:
        return ANONYMOUS
    client_id, nonce, mac = token.split(".", 2)
    if len(client_id) != 16 or len(nonce) != 16:
        return ANONYMOUS
    if any(character not in "0123456789abcdef" for character in client_id + nonce):
        return ANONYMOUS
    try:
        expected = hash_secret(f"auth-client:{client_id}.{nonce}")
    except AuthenticationNotConfigured:
        raise
    if len(mac) != len(expected) or not hmac.compare_digest(expected, mac):
        return ANONYMOUS
    return client_id


def issue_prior_token(email: str, client_id: str) -> str:
    """Return a marker that this client id has already authenticated as this email.

    The marker is an HMAC. It is not a device identity and it is not a session.
    """
    return hash_secret(f"auth-prior:{email}:{client_id}")


def prior_matches(token: str | None, email: str, client_id: str) -> bool:
    """True when this cookie was issued for this email and this client id."""
    if client_id == ANONYMOUS or not token:
        return False
    try:
        expected = issue_prior_token(email, client_id)
    except AuthenticationNotConfigured:
        raise
    if len(token) != len(expected):
        return False
    return hmac.compare_digest(expected, token)


def attach_prior_cookie(response: Response, email: str, client_id: str) -> None:
    """Remember a successful authentication for this browser. Anonymous callers are skipped."""
    if client_id == ANONYMOUS:
        return
    response.set_cookie(
        PRIOR_COOKIE,
        issue_prior_token(email, client_id),
        max_age=_MAX_AGE,
        path="/",
        secure=cookies_are_secure(),
        httponly=True,
        samesite=resolved_cookie_samesite(),
    )


def attach_client_cookie(response: Response, token: str) -> None:
    """Store the client id in an HttpOnly cookie. This is not a session."""
    response.set_cookie(
        CLIENT_COOKIE,
        token,
        max_age=_MAX_AGE,
        path="/",
        secure=cookies_are_secure(),
        httponly=True,
        samesite=resolved_cookie_samesite(),
    )
