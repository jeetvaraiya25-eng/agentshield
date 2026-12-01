"""Create and check agent API keys and human session secrets.

This module does not call an AI model. It stores hashes, never the secrets themselves.
"""

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.database.models import AgentCredential, UserSession

# Used when a credential or session id is unknown, so the comparison still runs.
_DUMMY_HASH = "0" * 64
_password_hasher = None
_dummy_password_hash: str | None = None


class AuthenticationNotConfigured(Exception):
    """Raised when API_KEY_PEPPER is missing. Callers turn this into HTTP 503."""


def hash_secret(secret: str) -> str:
    """Return the HMAC-SHA256 hex digest of a secret using the server pepper."""
    pepper = settings.api_key_pepper.strip()
    if not pepper:
        raise AuthenticationNotConfigured
    return hmac.new(pepper.encode(), secret.encode(), hashlib.sha256).hexdigest()


def secret_matches(secret: str, stored_hash: str | None) -> bool:
    """Compare a secret with a stored hash. A missing hash still takes the compare path."""
    candidate = hash_secret(secret)
    comparison = stored_hash if stored_hash else _DUMMY_HASH
    return hmac.compare_digest(candidate, comparison)


def csrf_matches(header: str | None, cookie: str | None, stored_hash: str) -> bool:
    """True when the header, the CSRF cookie, and the stored hash all agree."""
    if not header or not cookie:
        return False
    same_value = hmac.compare_digest(header, cookie)
    stored_value = secret_matches(header, stored_hash)
    return same_value and stored_value


def parse_agent_key(token: str) -> tuple[str, str] | None:
    """Split ash_agent_{key_id}.{secret}. A malformed token returns None."""
    if not token.startswith("ash_agent_"):
        return None
    key_id, separator, secret = token.removeprefix("ash_agent_").partition(".")
    if not separator or len(key_id) != 16 or len(secret) < 20:
        return None
    if any(character not in "0123456789abcdef" for character in key_id):
        return None
    return key_id, secret


def parse_user_token(token: str) -> tuple[uuid.UUID, str] | None:
    """Split ash_user_{session_id}.{secret}. A malformed token returns None."""
    if not token.startswith("ash_user_"):
        return None
    session_text, separator, secret = token.removeprefix("ash_user_").partition(".")
    if not separator or len(secret) < 20:
        return None
    try:
        session_id = uuid.UUID(session_text)
    except ValueError:
        return None
    return session_id, secret


def new_agent_credential(agent_id: uuid.UUID) -> tuple[AgentCredential, str]:
    """Build one unsaved credential and the only copy of its plaintext key."""
    key_id = secrets.token_hex(8)
    secret = secrets.token_urlsafe(32)
    credential = AgentCredential(
        agent_id=agent_id,
        key_id=key_id,
        secret_hash=hash_secret(secret),
        key_hint=key_id[:4],
        status="active",
        revoked_at=None,
    )
    return credential, f"ash_agent_{key_id}.{secret}"


def new_user_session(user_id: uuid.UUID) -> tuple[UserSession, str, str]:
    """Build one unsaved session, its cookie token, and its CSRF token."""
    session_id = uuid.uuid4()
    secret = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    session = UserSession(
        id=session_id,
        user_id=user_id,
        secret_hash=hash_secret(secret),
        csrf_hash=hash_secret(csrf_token),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours),
        revoked_at=None,
    )
    return session, f"ash_user_{session_id}.{secret}", csrf_token


def hash_password(password: str) -> str:
    """Hash a human password with Argon2. The plaintext is not retained."""
    return _hasher().hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Check a password. An unknown account still runs a hash comparison."""
    candidate = stored_hash if stored_hash else _dummy_password()
    try:
        matched = bool(_hasher().verify(password, candidate))
    except Exception:
        return False
    return matched if stored_hash else False


def _hasher():
    global _password_hasher
    if _password_hasher is None:
        from pwdlib import PasswordHash

        _password_hasher = PasswordHash.recommended()
    return _password_hasher


def _dummy_password() -> str:
    global _dummy_password_hash
    if _dummy_password_hash is None:
        _dummy_password_hash = hash_password("agentshield-dummy-password")
    return _dummy_password_hash
