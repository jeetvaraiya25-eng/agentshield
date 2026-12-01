"""Record an action request and an audit log.

Saving a request does not run the tool and does not make a security decision.
The policy engine will do that in a later step.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import ActionRequest, Agent, AuditLog
from app.schemas.actions import ActionRequestCreate, ActionRequestRead

router = APIRouter(prefix="/actions", tags=["Actions"])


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


@router.post("", response_model=ActionRequestRead, status_code=status.HTTP_201_CREATED)
def create_action(payload: ActionRequestCreate, db: Session = Depends(get_db)) -> ActionRequest:
    """Store the request and an audit row in one transaction."""
    agent = _agent_or_404(db, payload.agent_id)
    action_request = ActionRequest(
        agent_id=agent.id,
        tool=payload.tool,
        action=payload.action,
        resource=payload.resource,
        arguments=payload.arguments,
        decision=None,
        status=payload.status,
    )
    db.add(action_request)
    try:
        # Flush gives the request an id before the audit row points at it.
        # Commit happens once, after both rows are added.
        db.flush()
        db.add(
            AuditLog(
                agent_id=agent.id,
                action_request_id=action_request.id,
                event_type="action_requested",
                decision=None,
                detail={
                    "tool": action_request.tool,
                    "action": action_request.action,
                    "resource": action_request.resource,
                },
            )
        )
        db.commit()
        db.refresh(action_request)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return action_request


@router.get("/agent/{agent_id}", response_model=list[ActionRequestRead])
def list_agent_actions(agent_id: UUID, db: Session = Depends(get_db)) -> list[ActionRequest]:
    """Return one agent's requests, newest first. No requests gives an empty list."""
    _agent_or_404(db, agent_id)
    try:
        actions = db.scalars(
            select(ActionRequest)
            .where(ActionRequest.agent_id == agent_id)
            .order_by(ActionRequest.created_at.desc())
        ).all()
    except SQLAlchemyError:
        raise _database_unavailable()
    return list(actions)


@router.get("/{action_id}", response_model=ActionRequestRead)
def get_action(action_id: UUID, db: Session = Depends(get_db)) -> ActionRequest:
    """Return one stored request, or 404 when the id is unknown."""
    try:
        action_request = db.get(ActionRequest, action_id)
    except SQLAlchemyError:
        raise _database_unavailable()
    if action_request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action request not found.")
    return action_request
