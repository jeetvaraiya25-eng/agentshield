"""Decide whether an agent action is allowed.

This module does not use FastAPI or call an AI model. The same inputs always
produce the same decision. Legacy policies, which have semantics version 1 and
no conditions, keep the original priority rule. Semantics version 2 can add
typed conditions. A matching restrictive conditional policy is not overridden
by a broader allow. Arguments passed to evaluate are not modified.
"""

from dataclasses import dataclass

from app.schemas.actions import Decision
from app.security.policy_contract import (
    SEMANTICS_CONDITIONAL,
    SEMANTICS_LEGACY,
    assess_conditions,
)
from app.tools.registry import InvalidToolArguments, ToolNotRegistered, prepare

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
    reason_code: str = "legacy_match"


def evaluate(
    agent_id: str,
    tool: str,
    action: str,
    policies: list,
    arguments: dict | None = None,
) -> PolicyDecision:
    """Compare a tool request with an agent's policies.

    When every matching policy is legacy, the lowest numeric priority wins.
    Equal legacy priorities choose BLOCK, then REQUIRE_APPROVAL, then ALLOW.
    No match is BLOCK.

    A semantics version 2 policy is conditional. Its conditions are a
    conjunction. Among the legacy result and the applicable conditional
    results, the more restrictive effect wins. Priority cannot let an allow
    override a matching block or approval requirement.
    """
    supplied = arguments if isinstance(arguments, dict) else {}
    legacy: list = []
    conditional: list = []
    for policy in policies:
        if not _is_match(policy, agent_id, tool, action):
            continue
        mode = _mode(policy)
        if mode == "legacy":
            legacy.append(policy)
        else:
            conditional.append(policy)

    if not conditional:
        return _legacy_decision(legacy)

    if _schema_rejects(tool, action, supplied):
        return _blocked(
            "The arguments are not valid for this tool, so the request is blocked.",
            "argument_rejected",
        )

    legacy_decision = _legacy_decision(legacy) if legacy else None
    conditional_decision = _conditional_decision(conditional, tool, action, supplied)
    return _more_restrictive(legacy_decision, conditional_decision)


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


def _legacy_decision(matches: list) -> PolicyDecision:
    if not matches:
        return _blocked(
            "No enabled policy matched this tool and action, so the request is blocked.",
            "no_match",
        )
    winner = min(matches, key=_sort_key)
    effect = _effect(winner)
    return PolicyDecision(
        decision=Decision(effect),
        reason=_reason(winner, effect),
        matched_policy_id=str(winner.id),
        reason_code="legacy_match",
    )


def _conditional_decision(policies: list, tool: str, action: str, arguments: dict) -> PolicyDecision | None:
    applicable: list[tuple] = []
    for policy in policies:
        mode = _mode(policy)
        effect = _effect(policy)
        if mode == "invalid" or effect is None:
            applicable.append((Decision.BLOCK.value, policy, "invalid_policy"))
            continue
        outcome = assess_conditions(tool, action, getattr(policy, "conditions", None), arguments)
        if outcome == "not_matched":
            continue
        if outcome == "invalid":
            applicable.append((Decision.BLOCK.value, policy, "invalid_policy"))
            continue
        if outcome == "indeterminate":
            applicable.append((Decision.BLOCK.value, policy, "argument_rejected"))
            continue
        applicable.append((effect, policy, "conditional_match"))
    if not applicable:
        return None
    effect, policy, code = min(applicable, key=_conditional_key)
    if code == "invalid_policy":
        reason = "A policy for this tool could not be evaluated, so the request is blocked."
    elif code == "argument_rejected":
        reason = "The arguments are not valid for authorization, so the request is blocked."
    else:
        reason = _reason(policy, effect).replace(" with priority ", " with conditions and priority ", 1)
    return PolicyDecision(
        decision=Decision(effect),
        reason=reason,
        matched_policy_id=str(policy.id),
        reason_code=code,
    )


def _more_restrictive(legacy: PolicyDecision | None, conditional: PolicyDecision | None) -> PolicyDecision:
    if legacy is None and conditional is None:
        return _blocked(
            "No enabled policy matched this tool and action, so the request is blocked.",
            "no_match",
        )
    if legacy is None:
        return conditional
    if conditional is None:
        return legacy
    legacy_rank = _RESTRICTION_RANK[legacy.decision.value]
    conditional_rank = _RESTRICTION_RANK[conditional.decision.value]
    if conditional_rank < legacy_rank:
        if conditional.reason_code == "conditional_match":
            return PolicyDecision(
                decision=conditional.decision,
                reason=f"A matching restrictive policy overrides a broader decision: {conditional.decision.value}.",
                matched_policy_id=conditional.matched_policy_id,
                reason_code="restrictive_precedence",
            )
        return conditional
    if legacy_rank < conditional_rank:
        return legacy
    return conditional


def _conditional_key(item: tuple) -> tuple:
    effect, policy, _code = item
    return (_RESTRICTION_RANK[effect], _sort_key(policy))


def _mode(policy) -> str:
    raw_version = getattr(policy, "semantics_version", SEMANTICS_LEGACY)
    try:
        version = int(raw_version)
    except (TypeError, ValueError):
        return "invalid"
    raw_conditions = getattr(policy, "conditions", None)
    if isinstance(raw_conditions, str) and raw_conditions.strip() in {"", "[]", "null"}:
        raw_conditions = []
    empty = raw_conditions is None or raw_conditions == []
    if version == SEMANTICS_LEGACY and empty:
        return "legacy"
    if version == SEMANTICS_CONDITIONAL and isinstance(raw_conditions, list):
        return "conditional"
    return "invalid"


def _schema_rejects(tool: str, action: str, arguments: dict) -> bool:
    try:
        prepare(tool, action, arguments)
    except ToolNotRegistered:
        return False
    except InvalidToolArguments:
        return True
    return False


def _blocked(reason: str, reason_code: str) -> PolicyDecision:
    return PolicyDecision(
        decision=Decision.BLOCK,
        reason=reason,
        matched_policy_id=None,
        reason_code=reason_code,
    )
