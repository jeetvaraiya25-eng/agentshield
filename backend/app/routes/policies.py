"""Create, list, update, and delete agent policies.

These routes store rules. They do not decide whether an action is allowed.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Agent, Policy
from app.schemas.policies import PolicyCreate, PolicyRead, PolicyUpdate

router = APIRouter(prefix="/policies", tags=["Policies"])

# These columns cannot be cleared. Tool and action may be set to null.
_REQUIRED_UPDATES = ("effect", "priority", "enabled")


def _database_unavailable() -> HTTPException:
    """A safe error for the caller. It does not include SQL or connection details."""
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


def _agent_or_404(db: Session, agent_id: UUID) -> Agent:
    try:
        agent = db.get(Agent, agent_id)
    except SQLAlchemyError:
        raise _database_unavailable()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    return agent


def _policy_or_404(db: Session, policy_id: UUID) -> Policy:
    try:
        policy = db.get(Policy, policy_id)
    except SQLAlchemyError:
        raise _database_unavailable()
    if policy is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found.")
    return policy


@router.post("", response_model=PolicyRead, status_code=status.HTTP_201_CREATED)
def create_policy(payload: PolicyCreate, db: Session = Depends(get_db)) -> Policy:
    """Save a policy for an existing agent."""
    _agent_or_404(db, payload.agent_id)
    policy = Policy(
        agent_id=payload.agent_id,
        name=payload.name,
        description=payload.description,
        tool=payload.tool,
        action=payload.action,
        effect=payload.effect.value,
        priority=payload.priority,
        enabled=payload.enabled,
    )
    db.add(policy)
    try:
        db.commit()
        db.refresh(policy)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return policy


@router.get("/{agent_id}", response_model=list[PolicyRead])
def list_policies(agent_id: UUID, db: Session = Depends(get_db)) -> list[Policy]:
    """Return that agent's policies. An existing agent with none gets an empty list."""
    _agent_or_404(db, agent_id)
    try:
        policies = db.scalars(
            select(Policy).where(Policy.agent_id == agent_id).order_by(Policy.priority, Policy.created_at)
        ).all()
    except SQLAlchemyError:
        raise _database_unavailable()
    return list(policies)


@router.patch("/{policy_id}", response_model=PolicyRead)
def update_policy(policy_id: UUID, payload: PolicyUpdate, db: Session = Depends(get_db)) -> Policy:
    """Change only the fields included in the request."""
    policy = _policy_or_404(db, policy_id)
    changes = payload.model_dump(exclude_unset=True)
    for field in _REQUIRED_UPDATES:
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"{field} cannot be null.")
    for field, value in changes.items():
        if field == "effect" and value is not None:
            value = value.value
        setattr(policy, field, value)
    try:
        db.commit()
        db.refresh(policy)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return policy


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_policy(policy_id: UUID, db: Session = Depends(get_db)) -> Response:
    """Remove one policy. The agent is left in place."""
    policy = _policy_or_404(db, policy_id)
    try:
        db.delete(policy)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
