"""Validation for explanation text.

The provider may supply one statement code. Decision, approval, execution,
and review guidance stay on the server and are not read from model output.
"""

import json
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
StatementCode = Literal[
    "allow_not_started",
    "block_not_started",
    "approval_pending_open",
    "approval_pending_closed",
    "approval_open_not_started",
    "approval_closed_not_started",
    "approval_rejected",
    "execution_in_progress",
    "execution_unknown",
    "execution_failed",
    "execution_prevented",
    "simulator_succeeded",
    "simulator_succeeded_window_closed",
]


class ProviderDraft(BaseModel):
    """The only JSON object the provider is asked to return."""

    model_config = ConfigDict(extra="forbid")

    statement: StatementCode


class ExplanationRead(BaseModel):
    """One explanation response. Status fields come from the server snapshot.

    A missing approval is null, matching the action status API. An unrecognized
    stored value is the fixed word unrecognized, never the original text.
    approval_effectively_expired is true, false, or null when expiry is unknown.
    The prose describes the snapshot collected before generation. It does not
    promise that the stored row stayed unchanged while the text was produced.
    """

    model_config = ConfigDict(extra="forbid")

    action_request_id: UUID
    decision: str
    action_status: str
    approval_status: str | None
    approval_effectively_expired: bool | None
    execution_status: str
    explanation: str
    review_guidance: str
    explanation_source: Literal["gemini", "deterministic_fallback"]


class ExplanationResult(BaseModel):
    """A selected explanation.

    review_guidance is always the deterministic server sentence. explanation_source
    is gemini only when the model selected the one compatible statement code.
    The words of that statement are still the server's fixed sentence.
    """

    model_config = ConfigDict(extra="forbid")

    explanation: str
    review_guidance: str
    explanation_source: Literal["gemini", "deterministic_fallback"]


def explanation_read(action_id: UUID, facts: object, result: ExplanationResult) -> ExplanationRead:
    """Combine the sanitized snapshot with the selected prose."""
    expiry = {"true": True, "false": False, "unknown": None}[facts.approval_effectively_expired]
    approval_status = None if facts.approval_status == "none" else facts.approval_status
    return ExplanationRead(
        action_request_id=action_id,
        decision=facts.decision,
        action_status=facts.action_status,
        approval_status=approval_status,
        approval_effectively_expired=expiry,
        execution_status=facts.execution_status,
        explanation=result.explanation,
        review_guidance=result.review_guidance,
        explanation_source=result.explanation_source,
    )


def parse_provider_text(raw: object) -> ProviderDraft:
    """Accept one statement object or raise ValueError with a fixed reason code.

    The reason is one of: empty, malformed, invalid_output. Free prose, links,
    markup, extra fields, and look-alike codes are invalid_output.
    """
    if not isinstance(raw, str) or raw.strip() == "":
        raise ValueError("empty")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError("malformed") from None
    if not isinstance(body, dict):
        raise ValueError("malformed")
    statement = body.get("statement")
    if isinstance(statement, str) and (statement != statement.strip(" \t\r\n") or _CONTROL.search(statement)):
        raise ValueError("invalid_output")
    try:
        return ProviderDraft.model_validate(body)
    except ValidationError:
        raise ValueError("invalid_output") from None
