"""Owner-scoped audit history.

These routes read events written by the interceptor, approval workflow, and
execution gateway. They do not create or change audit rows. An agent API key
is not accepted.
"""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import ActionRequest, Agent, AuditLog
from app.schemas.actions import Decision
from app.schemas.logs import AuditEventPage, AuditEventRead
from app.security.access import database_unavailable, owned_action, owned_agent, owned_audit
from app.security.audit_redaction import EVENT_TYPES, redact_audit
from app.security.dependencies import HumanAuth, get_current_user

router = APIRouter(prefix="/audit-logs", tags=["Audit logs"])


@router.get("", response_model=AuditEventPage)
def list_audit_logs(
    agent_id: UUID | None = None,
    action_request_id: UUID | None = None,
    event_type: str | None = None,
    decision: Decision | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> AuditEventPage:
    """Return one page of this user's sanitized audit events."""
    start = _aware(created_from)
    end = _aware(created_to)
    if start is not None and end is not None and start > end:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="The date range is invalid.")
    if event_type is not None and event_type not in EVENT_TYPES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="The event type is not recognized.")
    agent = owned_agent(db, agent_id, auth.user.id) if agent_id is not None else None
    action = owned_action(db, action_request_id, auth.user.id) if action_request_id is not None else None
    if agent is not None and action is not None and action.agent_id != agent.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action request not found.")
    try:
        rows, total = _select_page(
            db,
            auth.user.id,
            agent.id if agent is not None else None,
            action,
            event_type,
            decision.value if decision is not None else None,
            start,
            end,
            limit,
            offset,
        )
    except SQLAlchemyError:
        db.rollback()
        raise database_unavailable()
    return AuditEventPage(
        items=[_public_event(audit, action_agent_id) for audit, action_agent_id in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{audit_id}", response_model=AuditEventRead)
def get_audit_log(
    audit_id: UUID,
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> AuditEventRead:
    """Return one sanitized event owned through its agent, or the same 404 for every miss."""
    try:
        audit, visible_action_id = owned_audit(db, audit_id, auth.user.id)
    except SQLAlchemyError:
        db.rollback()
        raise database_unavailable()
    return redact_audit(
        audit.id,
        audit.agent_id,
        visible_action_id,
        audit.event_type,
        audit.decision,
        audit.created_at,
        audit.detail,
    )


def _select_page(
    db: Session,
    owner_id: UUID,
    agent_id: UUID | None,
    action: ActionRequest | None,
    event_type: str | None,
    decision: str | None,
    created_from: datetime | None,
    created_to: datetime | None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[AuditLog, UUID | None]], int]:
    """Load one owned page and the matching total. Both use the same filters."""
    filters = [Agent.owner_user_id == owner_id]
    if agent_id is not None:
        filters.append(AuditLog.agent_id == agent_id)
    if action is not None:
        filters.append(AuditLog.action_request_id == action.id)
        filters.append(AuditLog.agent_id == action.agent_id)
    if event_type is not None:
        filters.append(AuditLog.event_type == event_type)
    if decision is not None:
        filters.append(AuditLog.decision == decision)
    if created_from is not None:
        filters.append(AuditLog.created_at >= created_from)
    if created_to is not None:
        filters.append(AuditLog.created_at < created_to)
    total = db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .join(Agent, AuditLog.agent_id == Agent.id)
        .where(*filters)
    )
    rows = db.execute(
        select(AuditLog, ActionRequest.agent_id)
        .join(Agent, AuditLog.agent_id == Agent.id)
        .outerjoin(ActionRequest, AuditLog.action_request_id == ActionRequest.id)
        .where(*filters)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [(audit, action_agent_id) for audit, action_agent_id in rows], int(total or 0)


def _public_event(audit: AuditLog, action_agent_id: UUID | None) -> AuditEventRead:
    visible_action_id = audit.action_request_id if action_agent_id == audit.agent_id else None
    return redact_audit(
        audit.id,
        audit.agent_id,
        visible_action_id,
        audit.event_type,
        audit.decision,
        audit.created_at,
        audit.detail,
    )


def _aware(value: datetime | None) -> datetime | None:
    """Accept only timestamps that name a timezone, and compare them in UTC."""
    if value is None:
        return None
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Timestamps must include a timezone.",
        )
    return value.astimezone(timezone.utc)
