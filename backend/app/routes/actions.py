"""Record an action request after the policy engine decides.

POST /actions stores the decision. It does not run a tool.
POST /actions/{id}/execute is the only route that can call a registered simulator.
"""

from contextlib import aclosing
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.database.connection import get_db
from app.database.models import ActionRequest, Agent, Approval
from app.schemas.actions import (
    ActionRequestCreate,
    ActionRequestRead,
    AgentActionStatus,
    ExecutionRead,
    HumanActionRead,
    build_agent_action_status,
    sanitize_execution_result,
)
from app.schemas.explanations import ExplanationRead, explanation_read
from app.security.approval_expiry import is_past_deadline, pending_deadline, pending_has_expired
from app.security.access import owned_action, owned_agent
from app.security.explanation_facts import build_explanation_facts
from app.security.gemini_explainer import select_explanation
from app.security.credentials import parse_agent_key
from app.security.dependencies import HumanAuth, get_authenticated_agent, get_current_user, require_csrf
from app.security.executor import execute_action
from app.security.interceptor import intercept_action
from app.security.pages import apply_window, descending_before, encode_time_id, mark_page, page_window
from app.security.request_limits import limit_execute, limit_explain, limit_read, limit_status, limit_submit

router = APIRouter(prefix="/actions", tags=["Actions"])

# Route-local cap for an endpoint that takes no body. Content-Length is not
# consulted. This does not replace a production server body or connection limit.
_EXPLAIN_BODY_CAP = 1024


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
    limit_submit(agent.id)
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
    limit_execute(agent.id)
    return execute_action(db, action_id, agent.id, key_id, secret)


@router.post("/{action_id}/explain", response_model=ExplanationRead)
async def explain_action(
    action_id: UUID,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> ExplanationRead:
    """Explain one owned action from a snapshot of its stored security state.

    The read transaction is closed before any provider call. The response
    describes that snapshot. It does not approve, execute, or update the row.
    The provider limits are per process and are applied only after this read.
    """
    limit_explain(auth.user.id)
    await _reject_unexpected_explanation_body(request)
    response.headers["Cache-Control"] = "no-store"
    owner_key = str(auth.user.id)
    try:
        action = owned_action(db, action_id, auth.user.id)
        approval = db.scalar(select(Approval).where(Approval.action_request_id == action.id))
        if approval is not None and approval.action_request_id != action.id:
            approval = None
        facts = build_explanation_facts(
            decision=action.decision,
            tool=action.tool,
            action=action.action,
            action_status=action.status,
            execution_status=action.execution_status,
            has_approval=approval is not None,
            approval_status=None if approval is None else approval.status,
            approval_created_at=None if approval is None else approval.created_at,
            approval_expires_at=None if approval is None else approval.expires_at,
            now=_now(),
        )
        snapshot_id = action.id
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    _release_read(db)
    selected = select_explanation(facts, user_key=owner_key)
    return explanation_read(snapshot_id, facts, selected)


async def _reject_unexpected_explanation_body(request: Request) -> None:
    """Reject body content without storing more than the small prefix.

    A chunk that would pass the cap is not kept. The error does not quote the
    body. A production deployment still needs the server's own size and
    connection limits. This check is not a denial-of-service control.
    """
    kept = bytearray()
    async with aclosing(request.stream()) as chunks:
        async for chunk in chunks:
            if not chunk:
                continue
            if len(chunk) > _EXPLAIN_BODY_CAP - len(kept):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Explanation does not accept a request body.",
                )
            kept.extend(chunk)
    if bytes(kept).strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Explanation does not accept a request body.",
        )


def _release_read(db: Session) -> None:
    """End the read transaction and return its connection. Nothing is committed."""
    try:
        if db.in_transaction():
            db.rollback()
    finally:
        db.close()


@router.get("/{action_id}/status", response_model=AgentActionStatus)
def get_action_status(
    action_id: UUID,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_authenticated_agent),
) -> AgentActionStatus:
    """Return this agent's stored progress. The read does not execute or change anything.

    A missing action and another agent's action produce the same not-found response.
    The response describes stored state. It does not authorize a later execution.
    """
    limit_status(agent.id)
    try:
        action = _load_agent_action(db, action_id, agent.id)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found.")
    if agent.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This agent is inactive.")
    try:
        approval = action.approval
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return build_agent_action_status(
        action_request_id=action.id,
        decision=action.decision,
        action_status=action.status,
        tool=action.tool,
        action_name=action.action,
        execution_status=action.execution_status,
        execution_claimed_at=action.execution_claimed_at,
        executed_at=action.executed_at,
        execution_result=action.execution_result,
        approval_status=None if approval is None else approval.status,
        approval_created_at=None if approval is None else approval.created_at,
        approval_expires_at=None if approval is None else approval.expires_at,
        has_approval=approval is not None,
        now=_now(),
    )


def _load_agent_action(db: Session, action_id: UUID, agent_id: UUID) -> ActionRequest | None:
    """Load one action for this agent, including its approval. This does not lock the row."""
    return db.scalars(
        select(ActionRequest)
        .options(joinedload(ActionRequest.approval))
        .where(ActionRequest.id == action_id, ActionRequest.agent_id == agent_id)
    ).unique().one_or_none()


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


@router.get("/agent/{agent_id}", response_model=list[HumanActionRead])
def list_agent_actions(
    agent_id: UUID,
    response: Response,
    page: tuple[int, int] = Depends(page_window),
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> list[HumanActionRead]:
    """Return one page of an agent's requests, newest first.

    The body stays a list. X-Total-Count, X-Limit, and X-Offset describe the page.
    X-Next-Cursor continues after the last row. offset cannot pass 10000.
    """
    limit_read(auth.user.id)
    owned_agent(db, agent_id, auth.user.id)
    now = _now()
    try:
        total = db.scalar(
            select(func.count()).select_from(ActionRequest).where(ActionRequest.agent_id == agent_id)
        )
        statement = apply_window(
            select(ActionRequest)
            .options(joinedload(ActionRequest.approval))
            .where(ActionRequest.agent_id == agent_id)
            .order_by(ActionRequest.created_at.desc(), ActionRequest.id.desc()),
            page,
            descending_before(ActionRequest.created_at, ActionRequest.id, page),
        )
        actions = list(db.scalars(statement).unique().all())
    except SQLAlchemyError:
        raise _database_unavailable()
    nxt = encode_time_id(actions[-1].created_at, actions[-1].id) if len(actions) == page.limit else None
    mark_page(response, total=int(total or 0), limit=page.limit, offset=page.offset, next_cursor=nxt)
    return [_human_action(action, now) for action in actions]


@router.get("/{action_id}", response_model=HumanActionRead)
def get_action(
    action_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> HumanActionRead:
    """Return one stored request owned through its agent, or 404."""
    limit_read(auth.user.id)
    action = owned_action(db, action_id, auth.user.id)
    now = _now()
    try:
        approval = action.approval
    except SQLAlchemyError:
        raise _database_unavailable()
    return _human_action(action, now, approval)


def _human_action(
    action: ActionRequest,
    now: datetime,
    approval: Approval | None = None,
) -> HumanActionRead:
    """Build the owner response. A missing approval leaves the new approval fields empty."""
    if approval is None:
        approval = action.approval if "approval" not in action.__dict__ else action.__dict__.get("approval")
    status_value = None
    expired = None
    pending_expires = None
    expires_at = None
    if approval is not None:
        status_value = approval.status
        pending_expires = pending_deadline(approval.created_at)
        expires_at = approval.expires_at
        if approval.status == "pending":
            expired = pending_has_expired(approval.created_at, now)
        elif approval.status == "approved":
            expired = is_past_deadline(approval.expires_at, now)
        else:
            expired = False
    return HumanActionRead(
        id=action.id,
        agent_id=action.agent_id,
        tool=action.tool,
        action=action.action,
        resource=action.resource,
        arguments=action.arguments or {},
        decision=action.decision,
        status=action.status,
        created_at=action.created_at,
        execution_status=action.execution_status,
        execution_claimed_at=action.execution_claimed_at,
        executed_at=action.executed_at,
        execution_result=sanitize_execution_result(
            action.tool,
            action.action,
            action.execution_status,
            action.execution_result,
        ),
        approval_status=status_value,
        approval_effectively_expired=expired,
        pending_expires_at=pending_expires,
        expires_at=expires_at,
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)
