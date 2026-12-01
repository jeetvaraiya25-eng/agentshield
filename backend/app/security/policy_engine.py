"""Decide whether an agent action is allowed.

This module does not use FastAPI or call an AI model. The same inputs always
produce the same decision.
"""

from dataclasses import dataclass

from app.schemas.actions import Decision

# Lower number is more restrictive. Used only when priorities are equal.
_RESTRICTION_RANK = {
    Decision.BLOCK.value: 0,
    Decision.REQUIRE_APPROVAL.value: 1,
    Decision.ALLOW.value: 2,
}

_WILDCARDS = {"", "*", "any"}


@dataclass(frozen=True)
class PolicyDecision:
    """The result of one evaluation."""

    decision: Decision
    reason: str
    matched_policy_id: str | None = None


def evaluate(agent_id: str, tool: str, action: str, policies: list) -> PolicyDecision:
    """Compare a tool request with an agent's policies.

    Lower numeric priority wins. If two matches share that priority, BLOCK
    beats REQUIRE_APPROVAL, which beats ALLOW. No match is BLOCK.
    """
    matches = [policy for policy in policies if _is_match(policy, agent_id, tool, action)]
    if not matches:
        return PolicyDecision(
            decision=Decision.BLOCK,
            reason="No enabled policy matched this tool and action, so the request is blocked.",
            matched_policy_id=None,
        )

    winner = min(matches, key=_sort_key)
    effect = _effect(winner)
    return PolicyDecision(
        decision=Decision(effect),
        reason=_reason(winner, effect),
        matched_policy_id=str(winner.id),
    )


def _is_match(policy, agent_id: str, tool: str, action: str) -> bool:
    if not getattr(policy, "enabled", True):
        return False
    policy_agent = getattr(policy, "agent_id", None)
    if policy_agent is not None and str(policy_agent) != str(agent_id):
        return False
    if _effect(policy) is None:
        return False
    return _field_matches(getattr(policy, "tool", None), tool) and _field_matches(
        getattr(policy, "action", None), action
    )


def _field_matches(policy_value, requested: str) -> bool:
    """A blank value or a wildcard matches anything. Otherwise compare ignoring case."""
    if policy_value is None:
        return True
    text = str(policy_value).strip().lower()
    if text in _WILDCARDS:
        return True
    return text == str(requested).strip().lower()


def _effect(policy) -> str | None:
    raw = getattr(getattr(policy, "effect", None), "value", getattr(policy, "effect", None))
    if raw is None:
        return None
    text = str(raw).strip().upper()
    if text in _RESTRICTION_RANK:
        return text
    return None


def _sort_key(policy) -> tuple:
    effect = _effect(policy)
    return (
        int(getattr(policy, "priority", 100)),
        _RESTRICTION_RANK[effect],
        str(policy.id),
    )


def _reason(policy, effect: str) -> str:
    tool = getattr(policy, "tool", None) or "any tool"
    action = getattr(policy, "action", None) or "any action"
    return f"Matched policy {policy.id} ({tool}.{action}) with priority {getattr(policy, 'priority', 100)}: {effect}."
