"""Request and response shapes for audit history."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.actions import Decision


class AuditLogCreate(BaseModel):
    """One history event. The agent and action request are optional."""

    agent_id: UUID | None = None
    action_request_id: UUID | None = None
    event_type: str = Field(min_length=1, max_length=80)
    decision: Decision | None = None
    detail: dict = Field(default_factory=dict)


class AuditLogRead(BaseModel):
    """A stored audit event, including its id and time."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_id: UUID | None
    action_request_id: UUID | None
    event_type: str
    decision: Decision | None
    detail: dict
    created_at: datetime
