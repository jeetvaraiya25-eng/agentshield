"""Record an action request after the policy engine decides.

POST /actions stores the decision. It does not run a tool.
POST /actions/{id}/execute is the only route that can call a registered simulator.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import ActionRequest, Agent
from app.schemas.actions import ActionRequestCreate, ActionRequestRead, ExecutionRead
from app.security.access import owned_action, owned_agent
from app.security.credentials import parse_agent_key
from app.security.dependencies import HumanAuth, get_authenticated_agent, get_current_user
from app.security.executor import execute_action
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


@router.post("/{action_id}/execute", response_model=ExecutionRead)
async def execute_stored_action(
    action_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_authenticated_agent),
) -> ExecutionRead:
    """Run the stored action. A request body is rejected, and the key must match the agent."""
    raw_body = await request.body()
    if raw_body.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Execution does not accept a request body.",
        )
    token = _bearer_token(request)
    parsed = parse_agent_key(token) if token else None
    if parsed is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key.")
    key_id, secret = parsed
    return execute_action(db, action_id, agent.id, key_id, secret)


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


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
