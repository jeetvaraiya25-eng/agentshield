"""Local explanation sentences.

These sentences come only from sanitized facts. They do not name a policy,
a threshold, a path, or a person, and they do not approve or reject anything.
"""

from dataclasses import dataclass

from app.security.explanation_facts import NO_APPROVAL, ExplanationFacts, is_consistent

_NEUTRAL = "This text does not approve, reject, or execute the action."
_NO_RETRY = "Do not automatically retry this action."
_NOT_PERMISSION = "Do not treat this record as permission to run the action."
_SIMULATED = {
    ("email", "send"): "The simulator reported success for email/send. That is not an email sent to a mailbox.",
    ("files", "delete"): "The simulator reported success for files/delete. That is not a deleted file.",
    ("payments", "charge"): "The simulator reported success for payments/charge. That is not a transfer of money.",
    ("database", "read"): "The simulator reported success for database/read. That is not a query of a customer database.",
}


@dataclass(frozen=True)
class FallbackText:
    """Two fixed sentences for one fact combination."""

    explanation: str
    review_guidance: str


def deterministic_explanation(facts: ExplanationFacts) -> FallbackText:
    """Explain one sanitized record without a model or a network call."""
    case = _case(facts)
    explanation = _succeeded(facts) if case == "succeeded" else _EXPLANATIONS[case]
    if facts.tool == "unrecognized_tool" and case not in {"inconsistent", "succeeded"}:
        explanation = f"{explanation} The tool and action are not a recognized simulator pair."
    guidance = _NEUTRAL
    if case == "pending_open":
        guidance = f"A person can decide the request through the existing approval workflow. {_NEUTRAL}"
    elif case == "unknown":
        guidance = f"{_NO_RETRY} {_NEUTRAL}"
    elif case in {"inconsistent", "prevented", "approved_expired", "pending_expired"}:
        guidance = f"{_NOT_PERMISSION} {_NEUTRAL}"
    return FallbackText(explanation, guidance)


def _case(facts: ExplanationFacts) -> str:
    if not is_consistent(facts):
        return "inconsistent"
    if facts.execution_status == "executing":
        return "executing"
    if facts.execution_status == "unknown":
        return "unknown"
    if facts.execution_status == "failed":
        return "failed"
    if facts.execution_status == "prevented":
        return "prevented"
    if facts.execution_status == "succeeded":
        return "succeeded"
    if facts.decision == "BLOCK":
        return "blocked"
    if facts.decision == "ALLOW":
        return "allow_waiting"
    if facts.approval_status == "rejected":
        return "rejected"
    if facts.approval_status == "pending" and facts.approval_effectively_expired == "true":
        return "pending_expired"
    if facts.approval_status == "pending":
        return "pending_open"
    if facts.approval_effectively_expired == "true":
        return "approved_expired"
    if facts.approval_status == "approved":
        return "approved_open"
    return "inconsistent"


def _succeeded(facts: ExplanationFacts) -> str:
    simulated = _SIMULATED.get(
        (facts.tool, facts.action),
        "The simulator reported success for an unrecognized tool pair. That is not a real external action.",
    )
    prefix = f"The stored policy decision is {facts.decision}. {simulated}"
    if facts.approval_status == NO_APPROVAL:
        return f"{prefix} The original decision is not itself the execution."
    if facts.approval_effectively_expired == "true":
        return (
            f"{prefix} A person had approved the request, and that execution window is now closed. "
            "The closed window does not undo the simulated result and does not authorize another run."
        )
    return f"{prefix} A person approved the request. Approval alone is not the execution."


_EXPLANATIONS = {
    "allow_waiting": (
        "The stored policy decision is ALLOW, and execution has not started. "
        "ALLOW records permission only. It is not a completed tool call and it is not a human approval."
    ),
    "blocked": "The stored policy decision is BLOCK, and the action lifecycle is blocked. Execution has not started.",
    "pending_open": (
        "The stored policy decision is REQUIRE_APPROVAL. The human approval is still pending and its decision window is open. "
        "This is not an approval and not an execution."
    ),
    "pending_expired": (
        "The stored policy decision is REQUIRE_APPROVAL. The pending approval window has closed. "
        "The stored approval status remains pending. This does not approve the action and does not authorize execution."
    ),
    "approved_open": (
        "A person approved this request and the execution window is still open. "
        "Approval is not execution. The simulated tool has not run."
    ),
    "approved_expired": (
        "A person approved this request and the execution window has closed. "
        "The stored approval remains approved. This record does not currently authorize execution."
    ),
    "rejected": (
        "A person rejected this request. The stored policy decision remains REQUIRE_APPROVAL. Execution has not started."
    ),
    "executing": "Execution has been claimed and is still in progress. The outcome is not known yet.",
    "unknown": "The execution outcome is unknown. The simulated tool may already have run. The original policy decision is unchanged.",
    "failed": "The simulated tool reported a failure. The original policy decision is unchanged. A failure is not a successful execution.",
    "prevented": (
        "Execution was prevented. The original stored decision does not mean the action is currently authorized or that it ran."
    ),
    "inconsistent": (
        "The stored decision, approval, and execution values are not a recognized combination. "
        "This record is not treated as authorization to run the action."
    ),
}
