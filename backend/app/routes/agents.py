"""Register agents, change their status, and manage their API keys.

These routes talk to the database. They do not create tables.
A human session is required. The plaintext API key is returned once.
"""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Agent, AgentCredential
from app.schemas.agents import (
    AgentCreate,
    AgentCreated,
    AgentRead,
    AgentStatusUpdate,
    CredentialCreated,
    CredentialRead,
)
from app.security.access import owned_agent
from app.security.credentials import AuthenticationNotConfigured, new_agent_credential
from app.security.dependencies import HumanAuth, get_current_user, require_csrf

router = APIRouter(prefix="/agents", tags=["Agents"])


def _database_unavailable() -> HTTPException:
    """A safe error for the caller. It does not include SQL or connection details."""
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


def _not_configured() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication is not configured.",
    )


@router.post("", response_model=AgentCreated, status_code=status.HTTP_201_CREATED)
def create_agent(
    payload: AgentCreate,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> AgentCreated:
    """Save one agent, issue its first API key, and return that key once."""
    agent = Agent(
        name=payload.name,
        description=payload.description,
        status=payload.status,
        owner_user_id=auth.user.id,
    )
    db.add(agent)
    try:
        db.flush()
        credential, api_key = new_agent_credential(agent.id)
        db.add(credential)
        db.commit()
        db.refresh(agent)
        db.refresh(credential)
    except AuthenticationNotConfigured:
        db.rollback()
        raise _not_configured()
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return _created(agent, credential, api_key)


@router.get("", response_model=list[AgentRead])
def list_agents(
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> list[Agent]:
    """Return this user's agents, newest first."""
    try:
        agents = db.scalars(
            select(Agent).where(Agent.owner_user_id == auth.user.id).order_by(Agent.created_at.desc())
        ).all()
    except SQLAlchemyError:
        raise _database_unavailable()
    return list(agents)


@router.get("/{agent_id}", response_model=AgentRead)
def get_agent(
    agent_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> Agent:
    """Return one agent owned by this user, or 404."""
    return owned_agent(db, agent_id, auth.user.id)


@router.patch("/{agent_id}", response_model=AgentRead)
def update_agent_status(
    agent_id: UUID,
    payload: AgentStatusUpdate,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> Agent:
    """Set an agent to active or inactive."""
    agent = owned_agent(db, agent_id, auth.user.id)
    agent.status = payload.status
    try:
        db.commit()
        db.refresh(agent)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return agent


@router.get("/{agent_id}/credentials", response_model=list[CredentialRead])
def list_credentials(
    agent_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> list[AgentCredential]:
    """Return key ids and hints. Secrets and hashes are not included."""
    owned_agent(db, agent_id, auth.user.id)
    try:
        rows = db.scalars(
            select(AgentCredential)
            .where(AgentCredential.agent_id == agent_id)
            .order_by(AgentCredential.created_at.desc())
        ).all()
    except SQLAlchemyError:
        raise _database_unavailable()
    return list(rows)


@router.post("/{agent_id}/credentials", response_model=CredentialCreated, status_code=status.HTTP_201_CREATED)
def rotate_credential(
    agent_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> CredentialCreated:
    """Issue another active key. Older keys stay active until they are revoked."""
    owned_agent(db, agent_id, auth.user.id)
    try:
        credential, api_key = new_agent_credential(agent_id)
        db.add(credential)
        db.commit()
        db.refresh(credential)
    except AuthenticationNotConfigured:
        db.rollback()
        raise _not_configured()
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return CredentialCreated(
        id=credential.id,
        key_id=credential.key_id,
        key_hint=credential.key_hint,
        status=credential.status,
        created_at=credential.created_at,
        revoked_at=credential.revoked_at,
        api_key=api_key,
    )


@router.post("/{agent_id}/credentials/{credential_id}/revoke", response_model=CredentialRead)
def revoke_credential(
    agent_id: UUID,
    credential_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> AgentCredential:
    """Revoke one key. Other keys for the same agent are left unchanged."""
    owned_agent(db, agent_id, auth.user.id)
    try:
        credential = db.get(AgentCredential, credential_id)
    except SQLAlchemyError:
        raise _database_unavailable()
    if credential is None or credential.agent_id != agent_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")
    if credential.status != "active" or credential.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This credential is already revoked.")
    credential.status = "revoked"
    credential.revoked_at = datetime.now(timezone.utc)
    try:
        db.commit()
        db.refresh(credential)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return credential


def _created(agent: Agent, credential: AgentCredential, api_key: str) -> AgentCreated:
    return AgentCreated(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        status=agent.status,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
        api_key=api_key,
        credential_id=credential.id,
        key_hint=credential.key_hint,
    )
