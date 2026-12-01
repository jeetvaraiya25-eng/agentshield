"""List human approvals and record one final decision.

These routes do not run tools, call a model, or evaluate policies again.
The interceptor is the only code that opens an approval.
"""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import ActionRequest, Approval, AuditLog
from app.schemas.actions import Decision
from app.schemas.approvals import ApprovalDecision, ApprovalRead, ApprovalStatus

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


@router.get("", response_model=list[ApprovalRead])
def list_approvals(
    approval_status: ApprovalStatus = Query(default=ApprovalStatus.PENDING, alias="status"),
    db: Session = Depends(get_db),
) -> list[Approval]:
    """Return approvals of one status, newest first. The default status is pending."""
    try:
        rows = db.scalars(
            select(Approval)
            .where(Approval.status == approval_status.value)
            .order_by(Approval.created_at.desc(), Approval.id.desc())
        ).all()
    except SQLAlchemyError:
        raise _database_unavailable()
    return list(rows)


@router.get("/{approval_id}", response_model=ApprovalRead)
def get_approval(approval_id: UUID, db: Session = Depends(get_db)) -> Approval:
    """Return one approval, or 404 when the id is unknown."""
    try:
        approval = db.get(Approval, approval_id)
    except SQLAlchemyError:
        raise _database_unavailable()
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    return approval


@router.post("/{approval_id}/decision", response_model=ApprovalRead)
def decide_approval_route(
    approval_id: UUID,
    payload: ApprovalDecision,
    db: Session = Depends(get_db),
) -> Approval:
    """Record a human decision for one pending approval."""
    return decide_approval(db, approval_id, payload)


def decide_approval(db: Session, approval_id: UUID, payload: ApprovalDecision) -> Approval:
    """Approve or reject one pending approval in a single transaction.

    The approval row is claimed with an update that matches only while it is
    still pending. A second caller updates zero rows, rolls back, and does not
    write an audit entry. PostgreSQL also locks the row with FOR UPDATE.
    SQLite ignores that clause, so the conditional update is the guard there.
    """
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

    decided_at = datetime.now(timezone.utc)
    try:
        claimed = db.execute(
            update(Approval)
            .where(
                Approval.id == approval.id,
                Approval.status == ApprovalStatus.PENDING.value,
                Approval.decided_at.is_(None),
            )
            .values(
                status=payload.status.value,
                reviewer=payload.reviewer,
                comment=payload.comment,
                decided_at=decided_at,
            )
            .returning(Approval.id)
            .execution_options(synchronize_session=False)
        ).scalars().all()
        if len(claimed) != 1:
            db.rollback()
            raise _decision_lost(db, approval_id)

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

        db.add(_approval_log(approval.id, action_request, payload))
        db.commit()
        db.refresh(approval)
    except HTTPException:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return approval


def _locked_approval(db: Session, approval_id: UUID) -> Approval | None:
    """Lock the approval on databases that support FOR UPDATE."""
    statement = select(Approval).where(Approval.id == approval_id)
    if db.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    return db.scalar(statement)


def _decision_lost(db: Session, approval_id: UUID) -> HTTPException:
    """Map a lost claim to 404 or 409. The caller has already rolled back."""
    current = db.get(Approval, approval_id)
    if current is None:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    return _already_decided()


def _approval_log(approval_id: UUID, action_request: ActionRequest, payload: ApprovalDecision) -> AuditLog:
    return AuditLog(
        agent_id=action_request.agent_id,
        action_request_id=action_request.id,
        event_type="approval_decided",
        decision=Decision.REQUIRE_APPROVAL.value,
        detail={
            "approval_id": str(approval_id),
            "human_decision": payload.status.value,
            "reviewer": payload.reviewer,
            "comment": payload.comment,
            "tool": action_request.tool,
            "action": action_request.action,
            "resource": action_request.resource,
        },
    )
