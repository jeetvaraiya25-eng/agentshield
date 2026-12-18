"""Build a public audit event from allowlisted values.

The stored detail object is never copied. Each field is accepted only when its
type and value match a fixed set. Historical rows are not changed.
"""

from datetime import datetime
from uuid import UUID

from app.schemas.actions import Decision
from app.schemas.logs import AuditEventRead

RECOGNIZED_PAIRS = {
    ("email", "send"): ("email", "send"),
    ("files", "delete"): ("files", "delete"),
    ("payments", "charge"): ("payments", "charge"),
    ("database", "read"): ("database", "read"),
}
EVENT_TYPES = frozenset(
    {
        "action_requested",
        "action_decided",
        "approval_decided",
        "execution_claimed",
        "execution_succeeded",
        "execution_failed",
        "execution_prevented",
        "execution_replayed",
        "execution_deferred",
        "execution_uncertain",
        "execution_recovered",
    }
)
DECISIONS = frozenset(item.value for item in Decision)
EXECUTION_STATUSES = frozenset(
    {"not_started", "executing", "succeeded", "failed", "prevented", "unknown"}
)
REASON_CODES = frozenset(
    {
        "agent_inactive",
        "already_claimed",
        "decision_block",
        "missing_request_hash",
        "request_hash_mismatch",
        "policy_not_allow",
        "approval_pending",
        "approval_missing",
        "approval_rejected",
        "approval_not_approved",
        "approval_hash_mismatch",
        "approval_expired",
        "policy_blocked",
        "decision_not_executable",
        "tool_not_registered",
        "invalid_arguments",
        "claim_committed",
        "credential_inactive",
        "simulator_failed",
        "uncertain_outcome",
        "simulator_completed",
        "stale_claim",
    }
)
HUMAN_DECISIONS = frozenset({"approved", "rejected"})
POLICY_REASON_CODES = frozenset(
    {
        "legacy_match",
        "no_match",
        "conditional_match",
        "restrictive_precedence",
        "argument_rejected",
        "invalid_policy",
    }
)
UNRECOGNIZED_TOOL = "unrecognized_tool"
UNRECOGNIZED_ACTION = "unrecognized_action"
UNRECOGNIZED_EVENT = "unrecognized_event"


def redact_audit(
    audit_id: UUID,
    agent_id: UUID,
    action_request_id: UUID | None,
    event_type: str,
    decision: str | None,
    created_at: datetime,
    detail: object,
) -> AuditEventRead:
    """Return one safe event. action_request_id must already be ownership-checked."""
    stored = detail if isinstance(detail, dict) else {}
    tool, action = _pair(stored.get("tool"), stored.get("action"))
    return AuditEventRead(
        id=audit_id,
        agent_id=agent_id,
        action_request_id=action_request_id,
        event_type=event_type if event_type in EVENT_TYPES else UNRECOGNIZED_EVENT,
        decision=Decision(decision) if decision in DECISIONS else None,
        created_at=created_at,
        tool=tool,
        action=action,
        resource_present=_resource_present(stored),
        execution_status=_choice(stored.get("execution_status"), EXECUTION_STATUSES),
        reason_code=_choice(stored.get("reason"), REASON_CODES),
        policy_reason_code=_choice(stored.get("policy_reason_code"), POLICY_REASON_CODES),
        human_decision=_choice(stored.get("human_decision"), HUMAN_DECISIONS),
        request_hash_bound=stored.get("request_hash_bound") if isinstance(stored.get("request_hash_bound"), bool) else None,
    )


def _pair(tool: object, action: object) -> tuple[str, str]:
    if not isinstance(tool, str) or not isinstance(action, str):
        return UNRECOGNIZED_TOOL, UNRECOGNIZED_ACTION
    return RECOGNIZED_PAIRS.get(
        (tool.strip().lower(), action.strip().lower()),
        (UNRECOGNIZED_TOOL, UNRECOGNIZED_ACTION),
    )


def _resource_present(stored: dict) -> bool:
    if stored.get("resource_present") is True:
        return True
    return "resource" in stored and stored.get("resource") is not None


def _choice(value: object, allowed: frozenset[str]) -> str | None:
    if isinstance(value, str) and value in allowed:
        return value
    return None
