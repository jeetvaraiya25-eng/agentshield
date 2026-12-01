"""Typed responses for the implemented AgentShield HTTP contract."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

DecisionValue = Literal["ALLOW", "BLOCK", "REQUIRE_APPROVAL"]
LifecycleStatus = Literal["allowed", "blocked", "pending_approval", "approved", "rejected"]
ApprovalValue = Literal["pending", "approved", "rejected", "unrecognized"]
ExecutionValue = Literal["not_started", "executing", "succeeded", "failed", "prevented", "unknown", "unrecognized"]
OutcomeValue = Literal["sent", "deleted", "charged", "read", "failed", "unknown", "unrecognized"]

_SUCCESS_PAIRS = {
    ("email", "send"): "sent",
    ("files", "delete"): "deleted",
    ("payments", "charge"): "charged",
    ("database", "read"): "read",
}


def _strict_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    raise ValueError("expected a boolean")


def _strict_optional_bool(value: object) -> bool | None:
    if value is None:
        return None
    return _strict_bool(value)


class ActionSubmission(BaseModel):
    """The 201 body from POST /actions. The server chooses the decision and status."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    agent_id: UUID
    tool: str
    action: str
    resource: str | None = None
    arguments: dict
    decision: DecisionValue | None
    status: LifecycleStatus
    created_at: datetime


class ExecutionResult(BaseModel):
    """An allowlisted tool result. Extra stored fields are discarded."""

    model_config = ConfigDict(extra="ignore")

    outcome: OutcomeValue
    row_count: int | None = None

    @field_validator("row_count", mode="before")
    @classmethod
    def row_count_is_a_non_negative_integer(cls, value: object) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("invalid row count")
        return value

    @model_validator(mode="after")
    def row_count_belongs_only_to_a_read(self) -> "ExecutionResult":
        if self.outcome != "read":
            self.row_count = None
        return self


class AgentActionStatus(BaseModel):
    """The read-only status body. It does not authorize execution."""

    model_config = ConfigDict(extra="forbid")

    action_request_id: UUID
    decision: DecisionValue | None
    action_status: LifecycleStatus | Literal["unrecognized"]
    approval_status: ApprovalValue | None
    approval_effectively_expired: bool | None
    pending_expires_at: datetime | None
    expires_at: datetime | None
    execution_status: ExecutionValue
    execution_claimed_at: datetime | None
    executed_at: datetime | None
    execution_result: ExecutionResult | None

    @field_validator("approval_effectively_expired", mode="before")
    @classmethod
    def expiry_flag_is_boolean(cls, value: object) -> bool | None:
        return _strict_optional_bool(value)

    @field_validator("execution_result", mode="before")
    @classmethod
    def empty_result_is_null(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, dict):
            raise ValueError("invalid execution result")
        return value


class Execution(BaseModel):
    """A successful simulated execution. HTTP 200 alone is not enough."""

    model_config = ConfigDict(extra="forbid")

    action_request_id: UUID
    decision: DecisionValue | None
    approval_status: Literal["pending", "approved", "rejected"] | None = None
    action_status: LifecycleStatus
    execution_status: Literal["succeeded"]
    tool: str
    action: str
    simulated: bool
    result: ExecutionResult

    @field_validator("simulated", mode="before")
    @classmethod
    def simulated_is_boolean(cls, value: object) -> bool:
        return _strict_bool(value)

    @field_validator("result", mode="before")
    @classmethod
    def result_is_an_object(cls, value: object) -> object:
        if not isinstance(value, dict):
            raise ValueError("invalid execution result")
        return value

    @model_validator(mode="after")
    def success_matches_the_registered_tool(self) -> "Execution":
        if self.simulated is not True:
            raise ValueError("execution is not simulated")
        pair = (self.tool.strip().lower(), self.action.strip().lower())
        if _SUCCESS_PAIRS.get(pair) != self.result.outcome:
            raise ValueError("execution result does not match the tool")
        return self
