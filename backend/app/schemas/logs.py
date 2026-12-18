"""Request and response shapes for audit history."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.actions import Decision


class AuditLogCreate(BaseModel):
    """One history event. The agent and action request are optional.

    This shape is not accepted by an HTTP route. Audit rows are written by the
    application, and reads use AuditEventRead.
    """

    agent_id: UUID | None = None
    action_request_id: UUID | None = None
    event_type: str = Field(min_length=1, max_length=80)
    decision: Decision | None = None
    detail: dict = Field(default_factory=dict)


class AuditEventRead(BaseModel):
    """One audit event after allowlist redaction.

    The stored detail object is not included. Tool and action are registry
    labels or fixed fallback labels.
    """

    id: UUID
    agent_id: UUID
    action_request_id: UUID | None
    event_type: str
    decision: Decision | None
    created_at: datetime
    tool: str
    action: str
    resource_present: bool
    execution_status: str | None
    reason_code: str | None
    policy_reason_code: str | None = None
    human_decision: str | None
    request_hash_bound: bool | None


class AuditEventPage(BaseModel):
    """One owner-scoped page of sanitized audit events."""

    items: list[AuditEventRead]
    total: int
    limit: int
    offset: int
