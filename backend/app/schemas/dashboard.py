"""Owner-scoped dashboard counts.

Policy decisions, action lifecycle, approval history, approval expiry, and
execution status are separate. An ALLOW decision is not an execution success.
"""

from pydantic import BaseModel

from app.schemas.logs import AuditEventRead


class AgentCounts(BaseModel):
    """Registered agents for this user. The status counts add up to total."""

    total: int
    active: int
    inactive: int
    other: int


class DecisionCounts(BaseModel):
    """Stored policy decisions. Null is undecided. These add up to the action total."""

    allow: int
    block: int
    require_approval: int
    undecided: int
    other: int


class ActionStatusCounts(BaseModel):
    """Stored action lifecycle values. These add up to the action total."""

    allowed: int
    blocked: int
    pending_approval: int
    approved: int
    rejected: int
    other: int


class ExecutionCounts(BaseModel):
    """Stored execution_status values. These add up to the action total."""

    not_started: int
    executing: int
    succeeded: int
    failed: int
    prevented: int
    unknown: int
    other: int


class ActionStatistics(BaseModel):
    """Every action owned by this user, counted three separate ways."""

    total: int
    decisions: DecisionCounts
    action_status: ActionStatusCounts
    executions: ExecutionCounts


class ApprovalStatistics(BaseModel):
    """Stored human decisions, plus the effective windows calculated for this request.

    pending and approved include rows whose window has closed. actionable_pending
    does not include pending_expired. effectively_expired is pending_expired
    plus approved_expired.
    """

    total: int
    pending: int
    approved: int
    rejected: int
    other: int
    actionable_pending: int
    pending_expired: int
    approved_unexpired: int
    approved_expired: int
    effectively_expired: int


class DashboardRead(BaseModel):
    """Counts and the newest sanitized audit events for one human owner."""

    agents: AgentCounts
    actions: ActionStatistics
    approvals: ApprovalStatistics
    recent_activity: list[AuditEventRead]
