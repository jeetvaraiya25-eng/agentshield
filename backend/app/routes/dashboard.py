"""Owner-scoped counts for the human dashboard.

A successful request runs six business statements: one agent aggregate, one
action aggregate, one approval aggregate, one page of at most eight current
actions, then the audit count and the audit page of at most ten rows.
Authentication runs its own session and user reads before those statements.
The six business statements are not one snapshot.
A write that commits between them can appear in one group and not another.
Inside a single aggregate, every row is counted once, so that group's counts
add up to its total.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.database.models import ActionRequest, Agent, Approval
from app.routes.logs import _public_event, _select_page
from app.schemas.dashboard import (
    ActionStatistics,
    ActionStatusCounts,
    AgentCounts,
    ApprovalStatistics,
    DashboardRead,
    DecisionCounts,
    ExecutionCounts,
    RecentActionRead,
)
from app.security.access import database_unavailable
from app.security.dependencies import HumanAuth, get_current_user
from app.security.request_limits import limit_read

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

_DECISIONS = ("ALLOW", "BLOCK", "REQUIRE_APPROVAL")
_ACTION_STATUSES = ("allowed", "blocked", "pending_approval", "approved", "rejected")
_EXECUTION_STATUSES = ("not_started", "executing", "succeeded", "failed", "prevented", "unknown")
_APPROVAL_STATUSES = ("pending", "approved", "rejected")


@router.get("", response_model=DashboardRead)
def get_dashboard(
    db: Session = Depends(get_db),
    auth: HumanAuth = Depends(get_current_user),
) -> DashboardRead:
    """Return this user's counts. An agent API key is not accepted."""
    limit_read(auth.user.id)
    now = _now()
    cutoff = now - timedelta(hours=settings.approval_ttl_hours)
    try:
        agents = _agent_counts(db, auth.user.id)
        actions = _action_counts(db, auth.user.id)
        approvals = _approval_counts(db, auth.user.id, now, cutoff)
        recent_actions = _recent_actions(db, auth.user.id)
        recent, _total = _select_page(db, auth.user.id, None, None, None, None, None, None, 10, 0)
    except SQLAlchemyError:
        db.rollback()
        raise database_unavailable()
    return DashboardRead(
        agents=agents,
        actions=actions,
        approvals=approvals,
        recent_actions=recent_actions,
        recent_activity=[_public_event(audit, action_agent_id) for audit, action_agent_id in recent],
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _recent_actions(db: Session, owner_id: UUID) -> list[RecentActionRead]:
    """Return the newest owned actions, one row each, with their current state."""
    rows = db.execute(
        select(ActionRequest, Agent.name)
        .join(Agent, ActionRequest.agent_id == Agent.id)
        .where(Agent.owner_user_id == owner_id)
        .order_by(ActionRequest.created_at.desc(), ActionRequest.id.desc())
        .limit(8)
    ).all()
    return [
        RecentActionRead(
            id=action.id,
            agent_id=action.agent_id,
            agent_name=name,
            tool=action.tool,
            action=action.action,
            decision=action.decision,
            status=action.status,
            execution_status=action.execution_status,
            created_at=action.created_at,
        )
        for action, name in rows
    ]


def _agent_counts(db: Session, owner_id: UUID) -> AgentCounts:
    active, inactive, other, total = db.execute(
        select(
            _bucket(Agent.status == "active"),
            _bucket(Agent.status == "inactive"),
            _bucket(or_(Agent.status.is_(None), Agent.status.notin_(("active", "inactive")))),
            func.count(),
        ).where(Agent.owner_user_id == owner_id)
    ).one()
    return AgentCounts(total=_int(total), active=_int(active), inactive=_int(inactive), other=_int(other))


def _action_counts(db: Session, owner_id: UUID) -> ActionStatistics:
    decision_columns = [
        _bucket(ActionRequest.decision == "ALLOW"),
        _bucket(ActionRequest.decision == "BLOCK"),
        _bucket(ActionRequest.decision == "REQUIRE_APPROVAL"),
        _bucket(ActionRequest.decision.is_(None)),
        _bucket(ActionRequest.decision.is_not(None) & ActionRequest.decision.notin_(_DECISIONS)),
    ]
    status_columns = [_bucket(ActionRequest.status == value) for value in _ACTION_STATUSES]
    status_columns.append(_bucket(or_(ActionRequest.status.is_(None), ActionRequest.status.notin_(_ACTION_STATUSES))))
    execution_columns = [_bucket(ActionRequest.execution_status == value) for value in _EXECUTION_STATUSES]
    execution_columns.append(
        _bucket(
            or_(
                ActionRequest.execution_status.is_(None),
                ActionRequest.execution_status.notin_(_EXECUTION_STATUSES),
            )
        )
    )
    row = db.execute(
        select(
            func.count(),
            *decision_columns,
            *status_columns,
            *execution_columns,
        )
        .select_from(ActionRequest)
        .join(Agent, ActionRequest.agent_id == Agent.id)
        .where(Agent.owner_user_id == owner_id)
    ).one()
    values = [_int(item) for item in row]
    total = values[0]
    allow, block, require_approval, undecided, decision_other = values[1:6]
    statuses = values[6:12]
    executions = values[12:19]
    return ActionStatistics(
        total=total,
        decisions=DecisionCounts(
            allow=allow,
            block=block,
            require_approval=require_approval,
            undecided=undecided,
            other=decision_other,
        ),
        action_status=ActionStatusCounts(
            allowed=statuses[0],
            blocked=statuses[1],
            pending_approval=statuses[2],
            approved=statuses[3],
            rejected=statuses[4],
            other=statuses[5],
        ),
        executions=ExecutionCounts(
            not_started=executions[0],
            executing=executions[1],
            succeeded=executions[2],
            failed=executions[3],
            prevented=executions[4],
            unknown=executions[5],
            other=executions[6],
        ),
    )


def _approval_counts(db: Session, owner_id: UUID, now: datetime, cutoff: datetime) -> ApprovalStatistics:
    pending = Approval.status == "pending"
    approved = Approval.status == "approved"
    pending_expired = pending & or_(Approval.created_at.is_(None), Approval.created_at <= cutoff)
    actionable_pending = pending & Approval.created_at.is_not(None) & (Approval.created_at > cutoff)
    approved_unexpired = approved & Approval.expires_at.is_not(None) & (Approval.expires_at > now)
    approved_expired = approved & or_(Approval.expires_at.is_(None), Approval.expires_at <= now)
    total, stored_pending, stored_approved, rejected, other, actionable, expired_pending, unexpired, expired_approved = db.execute(
        select(
            func.count(),
            _bucket(pending),
            _bucket(approved),
            _bucket(Approval.status == "rejected"),
            _bucket(or_(Approval.status.is_(None), Approval.status.notin_(_APPROVAL_STATUSES))),
            _bucket(actionable_pending),
            _bucket(pending_expired),
            _bucket(approved_unexpired),
            _bucket(approved_expired),
        )
        .select_from(Approval)
        .join(ActionRequest, Approval.action_request_id == ActionRequest.id)
        .join(Agent, ActionRequest.agent_id == Agent.id)
        .where(Agent.owner_user_id == owner_id)
    ).one()
    expired_pending_count = _int(expired_pending)
    expired_approved_count = _int(expired_approved)
    return ApprovalStatistics(
        total=_int(total),
        pending=_int(stored_pending),
        approved=_int(stored_approved),
        rejected=_int(rejected),
        other=_int(other),
        actionable_pending=_int(actionable),
        pending_expired=expired_pending_count,
        approved_unexpired=_int(unexpired),
        approved_expired=expired_approved_count,
        effectively_expired=expired_pending_count + expired_approved_count,
    )


def _bucket(condition):
    return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)


def _int(value: object) -> int:
    return int(value or 0)
