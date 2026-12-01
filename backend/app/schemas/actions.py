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


class HumanActionRead(ActionRequestRead):
    """Owner view of one action, including execution and approval windows.

    resource and arguments stay for compatibility with the existing action
    response. execution_result contains only allowlisted fields. decision is a
    string so an unexpected historical value does not fail the response.
    """

    decision: str | None = None
    execution_status: str | None = None
    execution_claimed_at: datetime | None = None
    executed_at: datetime | None = None
    execution_result: dict | None = None
    approval_status: str | None = None
    approval_effectively_expired: bool | None = None
    pending_expires_at: datetime | None = None
    expires_at: datetime | None = None


_SUCCEEDED_OUTCOMES = {
    ("email", "send"): "sent",
    ("files", "delete"): "deleted",
    ("payments", "charge"): "charged",
    ("database", "read"): "read",
}


def sanitize_execution_result(
    tool: object,
    action: object,
    execution_status: object,
    raw: object,
) -> dict | None:
    """Return an allowlisted execution result, or null when nothing was stored."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return {"outcome": "unrecognized"}
    outcome = raw.get("outcome")
    if not isinstance(outcome, str):
        return {"outcome": "unrecognized"}
    pair = (_plain(tool), _plain(action))
    if execution_status == "succeeded":
        expected = _SUCCEEDED_OUTCOMES.get(pair)
        if outcome != expected:
            return {"outcome": "unrecognized"}
        if pair != ("database", "read"):
            return {"outcome": expected}
        if "row_count" not in raw:
            return {"outcome": expected}
        row_count = raw.get("row_count")
        if type(row_count) is int and row_count >= 0:
            return {"outcome": expected, "row_count": row_count}
        return {"outcome": "unrecognized"}
    if execution_status == "failed" and outcome == "failed":
        return {"outcome": "failed"}
    if execution_status == "unknown" and outcome == "unknown":
        return {"outcome": "unknown"}
    return {"outcome": "unrecognized"}


def _plain(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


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
