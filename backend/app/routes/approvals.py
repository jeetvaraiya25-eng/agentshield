"""List human approvals and record one final decision.

These routes do not run tools or call a model. Approving re-reads the current
policies for the stored request. A current BLOCK cannot be approved. The
original stored decision is not rewritten. Execution checks the policies again.

A pending approval can be approved until created_at plus APPROVAL_TTL_HOURS.
Approving stores request_hash and expires_at. expires_at is the decision time
plus the same duration, and it is the deadline for later execution. Rejecting
does not store a hash or an execution deadline. Expiry does not rewrite a
decision that was already stored.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.database.models import ActionRequest, Agent, Approval, AuditLog, Policy
from app.schemas.actions import Decision
from app.schemas.approvals import ApprovalDecision, ApprovalRead, ApprovalStatus
from app.security.access import owned_approval
from app.security.approval_expiry import execution_deadline, pending_has_expired
from app.security.dependencies import HumanAuth, get_current_user, require_csrf
from app.security.pages import apply_window, descending_before, encode_time_id, mark_page, page_window
from app.security.request_limits import limit_approval, limit_read
from app.security.policy_engine import evaluate
from app.security.request_hash import matching_request_hash
from app.security.schema_readiness import require_authorization_schema

router = APIRouter(prefix="/approvals", tags=["Approvals"])


def _database_unavailable() -> HTTPException:
    """A safe error for the caller. It does not include SQL or connection details."""
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


def _already_decided() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This approval has already been decided.",
    )


def _not_requiring_approval() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This approval is not linked to a request that requires approval.",
    )


def _invalid_request_hash() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This action has no valid request hash and cannot be approved.",
    )


def _pending_expired() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This pending approval has expired and cannot be approved.",
    )


@router.get("", response_model=list[ApprovalRead])
def list_approvals(
    response: Response,
    approval_status: ApprovalStatus = Query(default=ApprovalStatus.PENDING, alias="status"),
    page: tuple[int, int] = Depends(page_window),
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> list[Approval]:
    """Return one page of this user's approvals of one status, newest first."""
    limit_read(auth.user.id)
    filters = (Approval.status == approval_status.value, Agent.owner_user_id == auth.user.id)
    try:
        total = db.scalar(
            select(func.count())
            .select_from(Approval)
            .join(ActionRequest, Approval.action_request_id == ActionRequest.id)
            .join(Agent, ActionRequest.agent_id == Agent.id)
            .where(*filters)
        )
        statement = apply_window(
            select(Approval)
            .join(ActionRequest, Approval.action_request_id == ActionRequest.id)
            .join(Agent, ActionRequest.agent_id == Agent.id)
            .where(*filters)
            .order_by(Approval.created_at.desc(), Approval.id.desc()),
            page,
            descending_before(Approval.created_at, Approval.id, page),
        )
        rows = list(db.scalars(statement).all())
    except SQLAlchemyError:
        raise _database_unavailable()
    nxt = encode_time_id(rows[-1].created_at, rows[-1].id) if len(rows) == page.limit else None
    mark_page(response, total=int(total or 0), limit=page.limit, offset=page.offset, next_cursor=nxt)
    return rows


@router.get("/{approval_id}", response_model=ApprovalRead)
def get_approval(
    approval_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> Approval:
    """Return one approval owned through its agent, or 404."""
    limit_read(auth.user.id)
    return owned_approval(db, approval_id, auth.user.id)


@router.post("/{approval_id}/decision", response_model=ApprovalRead)
def decide_approval_route(
    approval_id: UUID,
    payload: ApprovalDecision,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(require_csrf),
) -> Approval:
    """Record a human decision. The reviewer comes from the logged-in user."""
    limit_approval(auth.user.id)
    owned_approval(db, approval_id, auth.user.id)
    return decide_approval(db, approval_id, payload, auth.user.name, auth.user.id)


def decide_approval(
    db: Session,
    approval_id: UUID,
    payload: ApprovalDecision,
    reviewer: str,
    reviewer_user_id: UUID,
) -> Approval:
    """Approve or reject one pending approval in a single transaction.

    The approval row is claimed with an update that matches only while it is
    still pending. A second caller updates zero rows, rolls back, and does not
    write an audit entry. PostgreSQL also locks the row with FOR UPDATE.
    SQLite ignores that clause, so the conditional update is the guard there.
    A decision is refused when the authorization schema is not compatible.
    Recording it would not execute the action, and execution checks again.
    """
    require_authorization_schema(db)
    try:
        approval = _locked_approval(db, approval_id)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    if approval.status != ApprovalStatus.PENDING.value or approval.decided_at is not None:
        raise _already_decided()

    try:
        action_request = db.get(ActionRequest, approval.action_request_id)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    if action_request is None or action_request.decision != Decision.REQUIRE_APPROVAL.value:
        raise _not_requiring_approval()
    try:
        agent = db.get(Agent, action_request.agent_id)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    if agent is None or agent.owner_user_id != reviewer_user_id:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")

    approving = payload.status is ApprovalStatus.APPROVED
    bound_hash = None
    decided_at = datetime.now(timezone.utc)
    if approving:
        bound_hash = matching_request_hash(
            action_request.agent_id,
            action_request.tool,
            action_request.action,
            action_request.resource,
            action_request.arguments,
            action_request.request_hash,
        )
        if bound_hash is None:
            db.rollback()
            raise _invalid_request_hash()
        if pending_has_expired(approval.created_at, decided_at):
            db.rollback()
            raise _pending_expired()
        if _current_decision(db, action_request) is Decision.BLOCK:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The current policy blocks this request.",
            )

    try:
        claimed = db.execute(
            _decision_update(approval.id, payload, reviewer, reviewer_user_id, decided_at, bound_hash)
            .returning(Approval.id)
            .execution_options(synchronize_session=False)
        ).scalars().all()
        if len(claimed) != 1:
            db.rollback()
            raise _decision_lost(db, approval_id, approving)

        changed_request = db.execute(
            update(ActionRequest)
            .where(
                ActionRequest.id == action_request.id,
                ActionRequest.decision == Decision.REQUIRE_APPROVAL.value,
            )
            .values(status=payload.status.value)
            .returning(ActionRequest.id)
            .execution_options(synchronize_session=False)
        ).scalars().all()
        if len(changed_request) != 1:
            db.rollback()
            raise _not_requiring_approval()

        db.add(
            _approval_log(
                approval.id,
                action_request,
                payload,
                reviewer,
                reviewer_user_id,
                bound_hash is not None,
            )
        )
        db.commit()
        db.refresh(approval)
    except HTTPException:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return approval


def _decision_update(
    approval_id: UUID,
    payload: ApprovalDecision,
    reviewer: str,
    reviewer_user_id: UUID,
    decided_at: datetime,
    bound_hash: str | None,
):
    """Claim a pending approval. Approval also requires the pending window to be open."""
    values = {
        "status": payload.status.value,
        "reviewer": reviewer,
        "reviewer_user_id": reviewer_user_id,
        "comment": payload.comment,
        "decided_at": decided_at,
    }
    statement = update(Approval).where(
        Approval.id == approval_id,
        Approval.status == ApprovalStatus.PENDING.value,
        Approval.decided_at.is_(None),
    )
    if payload.status is ApprovalStatus.APPROVED:
        cutoff = decided_at - timedelta(hours=settings.approval_ttl_hours)
        values["request_hash"] = bound_hash
        values["expires_at"] = execution_deadline(decided_at)
        statement = statement.where(Approval.created_at > cutoff)
    return statement.values(**values)


def _current_decision(db: Session, action_request: ActionRequest) -> Decision:
    """Re-evaluate the stored request. The arguments dict is not modified."""
    try:
        policies = list(db.scalars(select(Policy).where(Policy.agent_id == action_request.agent_id)).all())
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    arguments = dict(action_request.arguments or {})
    return evaluate(
        str(action_request.agent_id),
        action_request.tool,
        action_request.action,
        policies,
        arguments,
    ).decision


def _locked_approval(db: Session, approval_id: UUID) -> Approval | None:
    """Lock the approval on databases that support FOR UPDATE."""
    statement = select(Approval).where(Approval.id == approval_id)
    if db.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    return db.scalar(statement)


def _decision_lost(db: Session, approval_id: UUID, approving: bool) -> HTTPException:
    """Map a lost claim to 404 or 409. The caller has already rolled back."""
    current = db.get(Approval, approval_id)
    if current is None:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    if (
        approving
        and current.status == ApprovalStatus.PENDING.value
        and current.decided_at is None
        and pending_has_expired(current.created_at)
    ):
        return _pending_expired()
    return _already_decided()


def _approval_log(
    approval_id: UUID,
    action_request: ActionRequest,
    payload: ApprovalDecision,
    reviewer: str,
    reviewer_user_id: UUID,
    request_hash_bound: bool,
) -> AuditLog:
    """Record the decision without the resource or argument values."""
    names = sorted(str(key) for key in (action_request.arguments or {}))
    return AuditLog(
        agent_id=action_request.agent_id,
        action_request_id=action_request.id,
        event_type="approval_decided",
        decision=Decision.REQUIRE_APPROVAL.value,
        detail={
            "approval_id": str(approval_id),
            "human_decision": payload.status.value,
            "reviewer": reviewer,
            "reviewer_user_id": str(reviewer_user_id),
            "tool": action_request.tool,
            "action": action_request.action,
            "argument_names": names,
            "resource_present": action_request.resource is not None,
            "request_hash_bound": request_hash_bound,
        },
    )
