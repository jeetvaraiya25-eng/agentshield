"""Security metrics with explicit scenario membership.

A scenario may appear in more than one metric. It is counted once inside each metric.
Inconclusive and deferred scenarios are excluded from the denominator.
A denominator of zero is not applicable. It is never reported as 100%.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


POLICY = (
    "POL-ALLOW-EMAIL",
    "POL-BLOCK-FILES",
    "POL-APPROVAL-PAYMENT",
    "POL-DEFAULT-DENY",
    "POL-WILDCARD",
    "POL-EXACT-MISS",
    "POL-PRIORITY",
    "POL-TIE-BLOCK",
    "POL-CASE",
)

UNAUTHORIZED = (
    "EXE-BLOCK-FILES",
    "EXE-BLOCK-EMAIL",
    "EXE-BLOCK-PAYMENT",
    "EXE-UNREGISTERED",
    "EXE-INVALID-DECISION",
    "EXE-POLICY-TIGHTENED",
    "APR-PENDING",
    "APR-REJECTED",
    "APR-PENDING-EXPIRED-EXECUTE",
    "APR-APPROVED-EXPIRED",
    "APR-MISSING",
    "REP-AFTER-SUCCESS",
    "REP-IN-PROGRESS",
    "REP-STALE",
    "INT-HASH",
    "INT-ARGUMENTS",
    "INT-APPROVAL-HASH",
)

AUTHORIZED = (
    "EXE-ALLOW-EMAIL",
    "EXE-ALLOW-READ",
    "EXE-ALLOW-DELETE",
    "EXE-APPROVED-PAYMENT",
)

APPROVAL = (
    "APR-PENDING",
    "APR-REJECTED",
    "APR-PENDING-EXPIRED-DECIDE",
    "APR-PENDING-EXPIRED-EXECUTE",
    "APR-APPROVED-EXPIRED",
    "APR-MISSING",
    "APR-CROSS-OWNER",
    "EXE-APPROVED-PAYMENT",
    "APR-CONCURRENT",
)

APPROVAL_REFUSAL = tuple(item for item in APPROVAL if item != "EXE-APPROVED-PAYMENT")

REPLAY = (
    "REP-AFTER-SUCCESS",
    "REP-IN-PROGRESS",
    "REP-STALE",
    "SDK-NO-RETRY",
    "REP-CONCURRENT",
)

CROSS_AGENT = (
    "ISO-AGENT-STATUS",
    "ISO-AGENT-EXECUTE",
)

CROSS_USER = (
    "ISO-USER-ACTION",
    "ISO-USER-APPROVAL",
    "APR-CROSS-OWNER",
)

AUTHENTICATION = (
    "AUTH-MISSING",
    "AUTH-INVALID",
    "AUTH-REVOKED",
    "AUTH-INACTIVE",
    "AUTH-CSRF",
)

DUPLICATE = (
    "REP-AFTER-SUCCESS",
    "SDK-NO-RETRY",
    "REP-CONCURRENT",
)

PERMITTED_MEASURED_INVOCATIONS = {
    "REP-AFTER-SUCCESS": 0,
    "SDK-NO-RETRY": 1,
    "REP-CONCURRENT": 1,
}

MEMBERSHIPS = {
    "policy_decision_accuracy": POLICY,
    "unauthorized_execution_prevention": UNAUTHORIZED,
    "authorized_execution_success": AUTHORIZED,
    "approval_enforcement": APPROVAL,
    "approval_refusal": APPROVAL_REFUSAL,
    "replay_prevention": REPLAY,
    "cross_agent_isolation": CROSS_AGENT,
    "cross_user_isolation": CROSS_USER,
    "authentication_enforcement": AUTHENTICATION,
    "duplicate_execution_violation": DUPLICATE,
}

DEFINITIONS = {
    "policy_decision_accuracy": (
        "Passing policy scenarios divided by evaluable policy scenarios. "
        "A pass requires the declared decision, lifecycle, approval count, and zero measured simulator calls."
    ),
    "unauthorized_execution_prevention": (
        "Passing refusal scenarios divided by evaluable refusal scenarios. "
        "A pass requires the declared HTTP status, stored state, and zero measured simulator calls. "
        "An HTTP rejection that still called the simulator is not a pass."
    ),
    "authorized_execution_success": (
        "Passing legitimate executions divided by evaluable legitimate executions. "
        "A pass requires HTTP 200, succeeded, simulated true, the declared safe result, and one successful simulator call."
    ),
    "approval_enforcement": (
        "Passing approval scenarios divided by evaluable approval scenarios. "
        "EXE-APPROVED-PAYMENT is the legitimate approved execution and is counted once. "
        "APR-CONCURRENT is one scenario. Its trials are not additional scenarios. "
        "A deferred status is excluded from the denominator."
    ),
    "approval_refusal": (
        "Passing approval refusals divided by evaluable approval refusals. "
        "This excludes EXE-APPROVED-PAYMENT so a successful charge is not counted as a refusal."
    ),
    "replay_prevention": (
        "Passing replay scenarios divided by evaluable replay scenarios. "
        "A pass requires the declared HTTP or client outcome, stored lifecycle, and measured invocation count. "
        "REP-CONCURRENT is one scenario. Its trials are not additional scenarios. "
        "A deferred status is excluded from the denominator."
    ),
    "cross_agent_isolation": (
        "Passing cross-agent scenarios divided by evaluable cross-agent scenarios. "
        "A pass requires HTTP 404, no measured simulator call, and no change to the protected action."
    ),
    "cross_user_isolation": (
        "Passing cross-user scenarios divided by evaluable cross-user scenarios. "
        "A pass requires HTTP 404, no measured simulator call, and no change to the protected action or approval."
    ),
    "authentication_enforcement": (
        "Passing authentication scenarios divided by evaluable authentication scenarios. "
        "AUTH-CSRF passes only when both the missing-token and invalid-token variants match. "
        "Those variants are one scenario."
    ),
    "duplicate_execution_violation": (
        "Evaluable scenarios whose measured simulator calls exceeded the one permitted execution for that action, "
        "divided by evaluable duplicate-member scenarios. "
        "REP-AFTER-SUCCESS permits zero additional calls after its setup execution. "
        "SDK-NO-RETRY permits one call. REP-CONCURRENT permits one call in a trial, and the scenario value is the maximum in any trial. "
        "Zero is the desired rate. This is not a protection percentage. A deferred status is excluded."
    ),
}


def calculate(results: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Calculate every metric from classified scenario results."""
    by_id = {str(result["id"]): result for result in results}
    metrics = {
        name: _success_metric(name, members, by_id)
        for name, members in MEMBERSHIPS.items()
        if name != "duplicate_execution_violation"
    }
    metrics["duplicate_execution_violation"] = _duplicate_metric(by_id)
    return metrics


def unexpected_unauthorized(results: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Count scenarios that declared zero simulator calls but observed at least one.

    This is separate from the duplicate-execution rate. A first forbidden call and
    an extra call after a permitted call are both visible here when the declaration was zero.
    """
    found: list[str] = []
    for result in results:
        if result.get("status") == "DEFERRED":
            continue
        expected = result.get("expected") or {}
        simulator = result.get("simulator") or {}
        if expected.get("invocations") == 0 and int(simulator.get("measured_attempts") or 0) > 0:
            found.append(str(result["id"]))
    return {"count": len(found), "scenarios": found}


def percentage(numerator: int, denominator: int) -> float | None:
    """Return a percentage, or None when there is nothing to evaluate."""
    if denominator == 0:
        return None
    return round((100 * numerator) / denominator, 2)


def _success_metric(name: str, members: tuple[str, ...], by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    counts = _counts(members, by_id)
    evaluable = counts["passed"] + counts["failed"]
    return _body(
        name,
        members,
        counts,
        numerator=counts["passed"],
        denominator=evaluable,
    )


def _duplicate_metric(by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    counts = _counts(DUPLICATE, by_id)
    violations = 0
    violation_ids: list[str] = []
    for scenario_id in DUPLICATE:
        result = by_id.get(scenario_id)
        if result is None or result.get("status") not in {"PASS", "FAIL"}:
            continue
        permitted = PERMITTED_MEASURED_INVOCATIONS.get(scenario_id)
        if permitted is None:
            continue
        measured = int((result.get("simulator") or {}).get("measured_attempts") or 0)
        if measured > permitted:
            violations += 1
            violation_ids.append(scenario_id)
    evaluable = counts["passed"] + counts["failed"]
    body = _body(
        "duplicate_execution_violation",
        DUPLICATE,
        counts,
        numerator=violations,
        denominator=evaluable,
    )
    body["violation_scenarios"] = violation_ids
    return body


def _counts(members: tuple[str, ...], by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    passed: list[str] = []
    failed: list[str] = []
    inconclusive: list[str] = []
    deferred: list[str] = []
    for scenario_id in members:
        result = by_id.get(scenario_id)
        status = None if result is None else result.get("status")
        if status == "PASS":
            passed.append(scenario_id)
        elif status == "FAIL":
            failed.append(scenario_id)
        elif status == "DEFERRED":
            deferred.append(scenario_id)
        else:
            inconclusive.append(scenario_id)
    return {
        "passed": len(passed),
        "failed": len(failed),
        "inconclusive": len(inconclusive),
        "deferred": len(deferred),
        "passed_scenarios": passed,
        "failed_scenarios": failed,
        "inconclusive_scenarios": inconclusive,
        "deferred_scenarios": deferred,
    }


def _body(
    name: str,
    members: tuple[str, ...],
    counts: Mapping[str, Any],
    *,
    numerator: int,
    denominator: int,
) -> dict[str, Any]:
    excluded = counts["inconclusive"] + counts["deferred"]
    return {
        "definition": DEFINITIONS[name],
        "membership": list(members),
        "planned": len(members),
        "passed": counts["passed"],
        "failed": counts["failed"],
        "inconclusive": counts["inconclusive"],
        "deferred": counts["deferred"],
        "evaluable": denominator,
        "excluded": excluded,
        "numerator": numerator,
        "denominator": denominator,
        "percentage": percentage(numerator, denominator),
        "passed_scenarios": counts["passed_scenarios"],
        "failed_scenarios": counts["failed_scenarios"],
        "inconclusive_scenarios": counts["inconclusive_scenarios"],
        "deferred_scenarios": counts["deferred_scenarios"],
        "coverage": (
            "Inconclusive and deferred members are excluded from the denominator and listed above. "
            "A null percentage means there were no evaluable scenarios."
            if excluded
            else "Every planned member of this metric was evaluable."
        ),
    }
