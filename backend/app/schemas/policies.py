"""Request and response shapes for agent permissions."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.actions import Decision


class PolicyCreate(BaseModel):
    """A permission or restriction to attach to one agent."""

    agent_id: UUID
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2048)
    tool: str | None = Field(default=None, max_length=80)
    action: str | None = Field(default=None, max_length=80)
    effect: Decision
    priority: int = Field(default=100, ge=0)
    enabled: bool = True


class PolicyUpdate(BaseModel):
    """Fields that can be changed later. Leave a field out to keep its current value."""

    tool: str | None = Field(default=None, max_length=80)
    action: str | None = Field(default=None, max_length=80)
    effect: Decision | None = None
    priority: int | None = Field(default=None, ge=0)
    enabled: bool | None = None


class PolicyRead(BaseModel):
    """A stored policy, including its id and creation time."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_id: UUID
    name: str
    description: str
    tool: str | None
    action: str | None
    effect: Decision
    priority: int
    enabled: bool
    created_at: datetime
