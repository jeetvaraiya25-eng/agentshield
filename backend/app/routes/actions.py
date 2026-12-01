"""Record an action request after the policy engine decides.

The decision and status come from the interceptor. This route does not run tools.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import ActionRequest, Agent
from app.schemas.actions import ActionRequestCreate, ActionRequestRead
from app.security.interceptor import intercept_action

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
    """Evaluate the request and store the decision. The submitted status is not accepted."""
    return intercept_action(db, payload)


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
