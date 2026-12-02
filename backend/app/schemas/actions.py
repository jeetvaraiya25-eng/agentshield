"""Request and response shapes for an action an agent wants to perform."""

import json
from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.security.approval_expiry import is_past_deadline, pending_deadline, pending_has_expired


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
    resource: str | None = Field(default=None, max_length=2048)
    arguments: dict = Field(default_factory=dict)

    @field_validator("arguments")
    @classmethod
    def arguments_are_bounded(cls, value: dict) -> dict:
        """Reject a payload that is too large or too deep. Do not keep a shortened copy."""
        _bounded_json(value, depth=1)
        encoded = json.dumps(value, separators=(",", ":"), sort_keys=True)
        if len(encoded.encode()) > 32 * 1024:
            raise ValueError("The arguments are too large.")
        return value


def _bounded_json(value: object, depth: int) -> None:
    if depth > 8:
        raise ValueError("The value is too deeply nested.")
    if isinstance(value, dict):
        if len(value) > 64:
            raise ValueError("The value has too many fields.")
        for item in value.values():
            _bounded_json(item, depth + 1)
        return
    if isinstance(value, list):
        if len(value) > 64:
            raise ValueError("The value has too many items.")
        for item in value:
            _bounded_json(item, depth + 1)
        return
    if isinstance(value, bool) or value is None or isinstance(value, (int, float, str)):
        if isinstance(value, str) and len(value) > 4096:
            raise ValueError("A text value is too long.")
        return
    raise ValueError("The value is not supported.")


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


_DECISIONS = frozenset({"ALLOW", "BLOCK", "REQUIRE_APPROVAL"})
_ACTION_STATUSES = frozenset({"allowed", "blocked", "pending_approval", "approved", "rejected"})
_APPROVAL_STATUSES = frozenset({"pending", "approved", "rejected"})
_EXECUTION_STATUSES = frozenset({"not_started", "executing", "succeeded", "failed", "prevented", "unknown"})
UNRECOGNIZED_STATUS = "unrecognized"


class AgentActionStatus(BaseModel):
    """Read-only progress for the agent that submitted the action.

    decision is null when the stored decision is missing or not one of the
    three policy values. Lifecycle, approval, and execution values outside
    their allowlists become the fixed unrecognized fallback. A future SDK
    must stop on a null decision, an unrecognized status, or a combination
    that does not describe a usable approval. This response does not grant
    permission to execute.
    """

    action_request_id: UUID
    decision: str | None
    action_status: str
    approval_status: str | None
    approval_effectively_expired: bool | None
    pending_expires_at: datetime | None
    expires_at: datetime | None
    execution_status: str
    execution_claimed_at: datetime | None
    executed_at: datetime | None
    execution_result: dict | None


def build_agent_action_status(
    *,
    action_request_id: UUID,
    decision: object,
    action_status: object,
    tool: object,
    action_name: object,
    execution_status: object,
    execution_claimed_at: datetime | None,
    executed_at: datetime | None,
    execution_result: object,
    approval_status: object,
    approval_created_at: datetime | None,
    approval_expires_at: datetime | None,
    has_approval: bool,
    now: datetime,
) -> AgentActionStatus:
    """Build the agent status view. Stored rows are not changed."""
    public_decision = decision if isinstance(decision, str) and decision in _DECISIONS else None
    public_action = action_status if isinstance(action_status, str) and action_status in _ACTION_STATUSES else UNRECOGNIZED_STATUS
    public_execution = (
        execution_status if isinstance(execution_status, str) and execution_status in _EXECUTION_STATUSES else UNRECOGNIZED_STATUS
    )
    public_approval, expired, pending_expires, expires_at = _approval_window(
        has_approval,
        approval_status,
        approval_created_at,
        approval_expires_at,
        now,
    )
    return AgentActionStatus(
        action_request_id=action_request_id,
        decision=public_decision,
        action_status=public_action,
        approval_status=public_approval,
        approval_effectively_expired=expired,
        pending_expires_at=pending_expires,
        expires_at=expires_at,
        execution_status=public_execution,
        execution_claimed_at=execution_claimed_at,
        executed_at=executed_at,
        execution_result=sanitize_execution_result(tool, action_name, execution_status, execution_result),
    )


def _approval_window(
    has_approval: bool,
    status: object,
    created_at: datetime | None,
    expires_at: datetime | None,
    now: datetime,
) -> tuple[str | None, bool | None, datetime | None, datetime | None]:
    """Return the public approval fields. An unrecognized approval is not usable."""
    if not has_approval:
        return None, None, None, None
    public_status = status if isinstance(status, str) and status in _APPROVAL_STATUSES else UNRECOGNIZED_STATUS
    pending_expires = pending_deadline(created_at) if created_at is not None else None
    if public_status == "pending":
        expired = True if created_at is None else pending_has_expired(created_at, now)
    elif public_status == "approved":
        expired = is_past_deadline(expires_at, now)
    elif public_status == "rejected":
        expired = False
    else:
        expired = True
    return public_status, expired, pending_expires, expires_at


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
