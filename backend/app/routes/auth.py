"""Register, log in, and log out human reviewers.

The session token is stored in an HttpOnly cookie. It is not returned in the body.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.database.models import User, UserSession
from app.schemas.auth import AuthSessionRead, UserLogin, UserRead, UserRegister
from app.security.auth_clients import (
    ANONYMOUS,
    CLIENT_COOKIE,
    PRIOR_COOKIE,
    attach_client_cookie,
    attach_prior_cookie,
    client_id_from_cookie,
    issue_client_token,
    prior_matches,
)
from app.security.auth_limits import (
    acquire_verification,
    record_login_failure,
    release_account_budget,
    release_verification,
    reserve_login,
    retract_login,
)
from app.security.credentials import AuthenticationNotConfigured, hash_password, new_user_session, verify_password
from app.security.dependencies import HumanAuth, attach_auth_cookies, clear_auth_cookies, require_csrf
from app.security.request_limits import limit_client_mint, limit_register

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


def _not_configured() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication is not configured.",
    )


def _trusted_origin_or_403(request: Request) -> None:
    """Allow a missing Origin for non-browser clients. A present Origin must be configured.

    Browsers send Origin on registration and login. CORS does not replace this check:
    the session cookie is rejected here before any account or session row is written.
    """
    origin = request.headers.get("origin")
    if origin is None or not origin.strip():
        return
    allowed = {item.rstrip("/") for item in settings.cors_origin_list}
    if origin.strip().rstrip("/") not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This origin is not allowed.")


@router.post("/client")
def issue_client(request: Request, response: Response) -> dict[str, str]:
    """Issue one HttpOnly client cookie. The token is not returned in the body."""
    _trusted_origin_or_403(request)
    try:
        existing = client_id_from_cookie(request.cookies.get(CLIENT_COOKIE))
    except AuthenticationNotConfigured:
        raise _not_configured()
    if existing != ANONYMOUS:
        return {"status": "ready"}
    try:
        limit_client_mint()
        attach_client_cookie(response, issue_client_token())
    except AuthenticationNotConfigured:
        raise _not_configured()
    return {"status": "ready"}


@router.post("/register", response_model=AuthSessionRead, status_code=status.HTTP_201_CREATED)
def register(
    payload: UserRegister,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthSessionRead:
    """Create a human account and start a session."""
    _trusted_origin_or_403(request)
    acquire_verification()
    try:
        limit_register(payload.email)
        try:
            existing = db.scalar(select(User).where(User.email == payload.email))
        except SQLAlchemyError:
            raise _database_unavailable()
        if existing is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with that email already exists.")
        try:
            user = User(
                email=payload.email,
                name=payload.name,
                password_hash=hash_password(payload.password),
                status="active",
            )
        except AuthenticationNotConfigured:
            raise _not_configured()
        db.add(user)
        try:
            db.flush()
            auth = _open_session(db, user, response)
            db.commit()
            _remember_client(request, response, payload.email)
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with that email already exists.")
        except AuthenticationNotConfigured:
            db.rollback()
            raise _not_configured()
        except SQLAlchemyError:
            db.rollback()
            raise _database_unavailable()
        return auth
    finally:
        release_verification()


@router.post("/login", response_model=AuthSessionRead)
def login(
    payload: UserLogin,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthSessionRead:
    """Start a session when the email and password match an active account."""
    _trusted_origin_or_403(request)
    try:
        client_id = client_id_from_cookie(request.cookies.get(CLIENT_COOKIE))
        recognized = prior_matches(request.cookies.get(PRIOR_COOKIE), payload.email, client_id)
    except AuthenticationNotConfigured:
        raise _not_configured()
    reservation = reserve_login(payload.email, client_id, recognized)
    kept = False
    held = False
    try:
        acquire_verification()
        held = True
        try:
            user = db.scalar(select(User).where(User.email == payload.email))
            stored_hash = user.password_hash if user is not None else None
            password_ok = verify_password(payload.password, stored_hash)
        except AuthenticationNotConfigured:
            raise _not_configured()
        except SQLAlchemyError:
            raise _database_unavailable()
        if user is None or not password_ok or user.status != "active":
            record_login_failure(payload.email, client_id)
            kept = True
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
        try:
            _revoke_active_sessions(db, user.id)
            auth = _open_session(db, user, response)
            db.commit()
        except AuthenticationNotConfigured:
            db.rollback()
            raise _not_configured()
        except SQLAlchemyError:
            db.rollback()
            raise _database_unavailable()
        release_account_budget(reservation, payload.email)
        kept = True
        _remember_client(request, response, payload.email)
        return auth
    finally:
        if held:
            release_verification()
        if not kept:
            retract_login(reservation)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(auth: HumanAuth = Depends(require_csrf), db: Session = Depends(get_db)) -> Response:
    """Revoke the current session and clear its cookies."""
    auth.session.revoked_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    outgoing = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_auth_cookies(outgoing)
    return outgoing


def _remember_client(request: Request, response: Response, email: str) -> None:
    """Attach a prior-success marker for a real client id. Anonymous stays unrecognized."""
    try:
        client_id = client_id_from_cookie(request.cookies.get(CLIENT_COOKIE))
    except AuthenticationNotConfigured:
        return
    attach_prior_cookie(response, email, client_id)


def _revoke_active_sessions(db: Session, user_id) -> None:
    """End this user's current logins. The new session is inserted after this update."""
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    )


def _open_session(db: Session, user: User, response: Response) -> AuthSessionRead:
    session, token, csrf_token = new_user_session(user.id)
    db.add(session)
    db.flush()
    attach_auth_cookies(response, token, csrf_token)
    return AuthSessionRead(user=UserRead.model_validate(user), csrf_token=csrf_token)
