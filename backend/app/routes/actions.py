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
from app.security.access import owned_action, owned_agent
from app.security.dependencies import HumanAuth, get_authenticated_agent, get_current_user
from app.security.interceptor import intercept_action

router = APIRouter(prefix="/actions", tags=["Actions"])


def _database_unavailable() -> HTTPException:
    """A safe error for the caller. It does not include SQL or connection details."""
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


@router.post("", response_model=ActionRequestRead, status_code=status.HTTP_201_CREATED)
def create_action(
    payload: ActionRequestCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_authenticated_agent),
) -> ActionRequest:
    """Check the API key, then let the interceptor decide. A human session is not accepted."""
    if payload.agent_id != agent.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="The API key does not match this agent.")
    if agent.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This agent is inactive.")
    return intercept_action(db, payload)


@router.get("/agent/{agent_id}", response_model=list[ActionRequestRead])
def list_agent_actions(
    agent_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> list[ActionRequest]:
    """Return one agent's requests, newest first. No requests gives an empty list."""
    owned_agent(db, agent_id, auth.user.id)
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
def get_action(
    action_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> ActionRequest:
    """Return one stored request owned through its agent, or 404."""
    return owned_action(db, action_id, auth.user.id)
