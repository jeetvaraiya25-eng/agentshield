"""Request and response shapes for an action an agent wants to perform."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Decision(str, Enum):
    """The three outcomes the policy engine can return. Values match the database text."""

    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"


class ActionRequestCreate(BaseModel):
    """What an agent sends when it asks to use a tool.

    The server chooses the decision and status. A caller cannot set them.
    """

    agent_id: UUID
    tool: str = Field(min_length=1, max_length=80)
    action: str = Field(min_length=1, max_length=80)
    resource: str | None = None
    arguments: dict = Field(default_factory=dict)


class ActionRequestRead(BaseModel):
    """A stored action request, including any decision already recorded."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_id: UUID
    tool: str
    action: str
    resource: str | None
    arguments: dict
    decision: Decision | None
    status: str
    created_at: datetime


class ExecutionRead(BaseModel):
    """The execution gateway's view of one stored action.

    decision is the original policy result. action_status is the action
    lifecycle. approval_status is the human decision, when one exists.
    execution_status says whether the registered tool ran.
    """

    action_request_id: UUID
    decision: Decision | None
    approval_status: str | None
    action_status: str
    execution_status: str
    tool: str
    action: str
    simulated: bool
    result: dict | None = None
