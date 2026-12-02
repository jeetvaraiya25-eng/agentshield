"""Allowlisted facts for an explanation.

The object is built from individual stored values. It does not accept an
ActionRequest, an Approval, a human response, or an audit row. The provider
payload is these seven fields and nothing else.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from app.security.approval_expiry import as_utc, is_past_deadline, pending_has_expired

DECISIONS = frozenset({"ALLOW", "BLOCK", "REQUIRE_APPROVAL"})
ACTION_STATUSES = frozenset({"allowed", "blocked", "pending_approval", "approved", "rejected"})
APPROVAL_STATUSES = frozenset({"pending", "approved", "rejected"})
EXECUTION_STATUSES = frozenset({"not_started", "executing", "succeeded", "failed", "prevented", "unknown"})
PAIRS = {
    ("email", "send"): ("email", "send"),
    ("files", "delete"): ("files", "delete"),
    ("payments", "charge"): ("payments", "charge"),
    ("database", "read"): ("database", "read"),
}
UNRECOGNIZED = "unrecognized"
UNRECOGNIZED_TOOL = "unrecognized_tool"
UNRECOGNIZED_ACTION = "unrecognized_action"
NO_APPROVAL = "none"
UNKNOWN_EXPIRY = "unknown"
PAYLOAD_FIELDS = (
    "decision",
    "tool",
    "action",
    "action_status",
    "approval_status",
    "approval_effectively_expired",
    "execution_status",
)


@dataclass(frozen=True)
class ExplanationFacts:
    """Seven safe strings. There is no identifier and no free text from the caller."""

    decision: str
    tool: str
    action: str
    action_status: str
    approval_status: str
    approval_effectively_expired: str
    execution_status: str

    def provider_payload(self) -> dict[str, str]:
        """Return the exact object that may be sent to a provider."""
        return {field: getattr(self, field) for field in PAYLOAD_FIELDS}


def build_explanation_facts(
    *,
    decision: object,
    tool: object,
    action: object,
    action_status: object,
    execution_status: object,
    has_approval: bool,
    approval_status: object = None,
    approval_created_at: datetime | None = None,
    approval_expires_at: datetime | None = None,
    now: datetime | None = None,
) -> ExplanationFacts:
    """Copy one moment of stored state into safe tokens.

    ``now`` is the only clock reading. Pending and approved expiry both use it.
    """
    reference = as_utc(now) if now is not None else datetime.now(timezone.utc)
    public_tool, public_action = _pair(tool, action)
    approval, expired = _approval(
        has_approval,
        approval_status,
        approval_created_at,
        approval_expires_at,
        reference,
    )
    return ExplanationFacts(
        decision=decision if isinstance(decision, str) and decision in DECISIONS else UNRECOGNIZED,
        tool=public_tool,
        action=public_action,
        action_status=_choice(action_status, ACTION_STATUSES),
        approval_status=approval,
        approval_effectively_expired=expired,
        execution_status=_choice(execution_status, EXECUTION_STATUSES),
    )


def is_consistent(facts: ExplanationFacts) -> bool:
    """True only for combinations the backend can actually store through its normal path.

    An ALLOW decision can later be prevented, and an approval can expire after
    the simulated tool has already finished. Those two histories are consistent.
    A recognized value in the wrong place is not.
    """
    if facts.decision == "ALLOW":
        return (
            facts.action_status == "allowed"
            and facts.approval_status == NO_APPROVAL
            and facts.approval_effectively_expired == UNKNOWN_EXPIRY
            and facts.execution_status in EXECUTION_STATUSES
        )
    if facts.decision == "BLOCK":
        return (
            facts.action_status == "blocked"
            and facts.approval_status == NO_APPROVAL
            and facts.approval_effectively_expired == UNKNOWN_EXPIRY
            and facts.execution_status == "not_started"
        )
    if facts.decision != "REQUIRE_APPROVAL":
        return False
    if (
        facts.action_status == "pending_approval"
        and facts.approval_status == "pending"
        and facts.execution_status == "not_started"
        and facts.approval_effectively_expired in {"true", "false"}
    ):
        return True
    if (
        facts.action_status == "approved"
        and facts.approval_status == "approved"
        and facts.approval_effectively_expired in {"true", "false"}
        and facts.execution_status in EXECUTION_STATUSES
    ):
        return True
    return (
        facts.action_status == "rejected"
        and facts.approval_status == "rejected"
        and facts.approval_effectively_expired == "false"
        and facts.execution_status == "not_started"
    )


def _pair(tool: object, action: object) -> tuple[str, str]:
    if not isinstance(tool, str) or not isinstance(action, str):
        return UNRECOGNIZED_TOOL, UNRECOGNIZED_ACTION
    return PAIRS.get((tool.strip().lower(), action.strip().lower()), (UNRECOGNIZED_TOOL, UNRECOGNIZED_ACTION))


def _choice(value: object, allowed: frozenset[str]) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    return UNRECOGNIZED


def _approval(
    has_approval: bool,
    status: object,
    created_at: datetime | None,
    expires_at: datetime | None,
    now: datetime,
) -> tuple[str, str]:
    if not has_approval:
        return NO_APPROVAL, UNKNOWN_EXPIRY
    if not isinstance(status, str) or status not in APPROVAL_STATUSES:
        return UNRECOGNIZED, UNKNOWN_EXPIRY
    if status == "pending":
        expired = True if created_at is None else pending_has_expired(created_at, now)
    elif status == "approved":
        expired = is_past_deadline(expires_at, now)
    else:
        expired = False
    return status, "true" if expired else "false"
