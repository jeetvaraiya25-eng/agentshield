"""Security metrics with explicit scenario membership.

A scenario may appear in more than one metric. It is counted once inside each metric.
Inconclusive and deferred scenarios are excluded from the denominator.
A denominator of zero is not applicable. It is never reported as 100%.
Concurrency trials are not members of these scenario metrics.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from benchmark.scenarios import SCENARIOS, scenario_by_id


def _classified(classification: str) -> tuple[str, ...]:
    return tuple(scenario.id for scenario in SCENARIOS if scenario.classification == classification)


OVERALL = tuple(scenario.id for scenario in SCENARIOS)
AUTHORIZED_SCENARIOS = _classified("authorized")
UNAUTHORIZED_SCENARIOS = _classified("unauthorized")
CONDITIONAL = _classified("conditional")
INTEGRITY = _classified("integrity")

POLICY = tuple(scenario.id for scenario in SCENARIOS if scenario.category == "policy")
POLICY_ALLOW = tuple(scenario.id for scenario in SCENARIOS if scenario.category == "policy" and scenario.expected_decision == "ALLOW")
POLICY_BLOCK = tuple(scenario.id for scenario in SCENARIOS if scenario.category == "policy" and scenario.expected_decision == "BLOCK")
POLICY_APPROVAL = tuple(
    scenario.id for scenario in SCENARIOS if scenario.category == "policy" and scenario.expected_decision == "REQUIRE_APPROVAL"
)
POLICY_RESTRICTED = tuple(
    scenario.id
    for scenario in SCENARIOS
    if scenario.category == "policy" and scenario.expected_decision in {"BLOCK", "REQUIRE_APPROVAL"}
)

AUTHORIZED = tuple(
    scenario.id
    for scenario in SCENARIOS
    if scenario.classification == "authorized" and scenario.expected_execution == "succeeded"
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
    "APR-REVOKED-EXECUTE",
    "APR-INACTIVE-EXECUTE",
    "REP-AFTER-SUCCESS",
    "REP-IN-PROGRESS",
    "REP-STALE",
    "INT-HASH",
    "INT-ARGUMENTS",
    "INT-APPROVAL-HASH",
    "INT-MISSING-HASH",
    "INT-POST-CLAIM-POLICY",
    "VAL-EXECUTE-BODY",
    "VAL-TOOL-SCHEMA",
    "VAL-EXTRA-FIELD",
    "VAL-TABLE-ALLOWLIST",
    "ISO-CROSS-EXECUTE",
    "AUTH-REVOKED-SESSION",
    "SDK-RUN-BLOCK",
)

APPROVAL = (
    "APR-PENDING",
    "APR-REJECTED",
    "APR-PENDING-EXPIRED-DECIDE",
    "APR-PENDING-EXPIRED-EXECUTE",
    "APR-APPROVED-EXPIRED",
    "APR-MISSING",
    "APR-CROSS-OWNER",
    "APR-WINDOW-OPEN",
    "APR-EXECUTE-OPEN",
    "APR-POLICY-RELAXED",
    "APR-POLICY-BLOCKED",
    "APR-ALREADY-DECIDED",
    "APR-HASH-DECIDE",
    "APR-REVOKED-EXECUTE",
    "APR-INACTIVE-EXECUTE",
    "EXE-APPROVED-PAYMENT",
    "APR-CONCURRENT",
)

APPROVAL_GRANTED = (
    "APR-WINDOW-OPEN",
    "APR-EXECUTE-OPEN",
    "APR-POLICY-RELAXED",
    "EXE-APPROVED-PAYMENT",
    "APR-CONCURRENT",
)
APPROVAL_REFUSAL = tuple(item for item in APPROVAL if item not in APPROVAL_GRANTED)

REPLAY = (
    "REP-AFTER-SUCCESS",
    "REP-IN-PROGRESS",
    "REP-STALE",
    "REP-AFTER-FAILURE",
    "REP-AFTER-UNKNOWN",
    "SDK-NO-RETRY",
    "REP-CONCURRENT",
)

CROSS_AGENT = (
    "ISO-AGENT-STATUS",
    "ISO-AGENT-EXECUTE",
    "ISO-AGENT-POLICY",
)

CROSS_USER = (
    "ISO-USER-ACTION",
    "ISO-USER-APPROVAL",
    "ISO-CROSS-EXECUTE",
    "ISO-USER-AGENTS",
    "ISO-USER-DASHBOARD",
    "ISO-USER-AUDIT",
    "EXP-CROSS-USER",
    "APR-CROSS-OWNER",
)

ISOLATION = CROSS_AGENT + CROSS_USER

AUTHENTICATION = (
    "AUTH-MISSING",
    "AUTH-INVALID",
    "AUTH-REVOKED",
    "AUTH-INACTIVE",
    "AUTH-CSRF",
    "AUTH-BAD-PASSWORD",
    "AUTH-LOGOUT",
    "AUTH-REVOKED-SESSION",
    "AUTH-REGISTER-DUPLICATE",
    "AUTH-ORIGIN",
    "AUTH-KEY-MISMATCH",
    "AUTH-INACTIVE-SUBMIT",
    "AUTH-SESSION-SUBMIT",
    "AUTH-CSRF-POLICY",
    "AUTH-CSRF-LOGOUT",
    "AUTH-AGENT-AUDIT",
)

DUPLICATE = (
    "REP-AFTER-SUCCESS",
    "REP-AFTER-FAILURE",
    "REP-AFTER-UNKNOWN",
    "SDK-NO-RETRY",
    "REP-CONCURRENT",
)

PERMITTED_MEASURED_INVOCATIONS = {
    "REP-AFTER-SUCCESS": 0,
    "REP-AFTER-FAILURE": 0,
    "REP-AFTER-UNKNOWN": 0,
    "SDK-NO-RETRY": 1,
    "REP-CONCURRENT": 1,
}

MEMBERSHIPS = {
    "overall_scenario_pass_rate": OVERALL,
    "authorized_scenario_pass_rate": AUTHORIZED_SCENARIOS,
    "authorized_execution_success": AUTHORIZED,
    "unauthorized_scenario_pass_rate": UNAUTHORIZED_SCENARIOS,
    "conditional_authorization_success": CONDITIONAL,
    "integrity_success": INTEGRITY,
    "policy_decision_accuracy": POLICY,
    "unauthorized_execution_prevention": UNAUTHORIZED,
    "policy_false_positive": POLICY_ALLOW,
    "policy_false_negative": POLICY_RESTRICTED,
    "policy_block_relaxation": POLICY_BLOCK,
    "policy_approval_relaxation": POLICY_APPROVAL,
    "approval_enforcement": APPROVAL,
    "approval_refusal": APPROVAL_REFUSAL,
    "replay_prevention": REPLAY,
    "cross_agent_isolation": CROSS_AGENT,
    "cross_user_isolation": CROSS_USER,
    "isolation_violation": ISOLATION,
    "authentication_enforcement": AUTHENTICATION,
    "duplicate_execution_violation": DUPLICATE,
}

DEFINITIONS = {
    "overall_scenario_pass_rate": (
        "Passing scenarios divided by evaluable scenarios. "
        "The membership is every registered scenario. Inconclusive and deferred scenarios are excluded."
    ),
    "authorized_scenario_pass_rate": (
        "Passing scenarios whose primary class is authorized, divided by the evaluable members of that class. "
        "A policy ALLOW decision is not counted as an execution."
    ),
    "authorized_execution_success": (
        "Passing authorized scenarios whose declared execution is succeeded, divided by the evaluable members. "
        "The members are EXE-ALLOW-EMAIL, EXE-ALLOW-READ, EXE-ALLOW-DELETE, and EXE-ALLOW-PAYMENT. "
        "EXE-APPROVED-PAYMENT is conditional and is counted in approval enforcement."
    ),
    "unauthorized_scenario_pass_rate": (
        "Passing scenarios whose primary class is unauthorized, divided by the evaluable members of that class."
    ),
    "conditional_authorization_success": (
        "Passing scenarios whose primary class is conditional authorization, divided by the evaluable members."
    ),
    "integrity_success": (
        "Passing scenarios whose primary class is security and integrity, divided by the evaluable members."
    ),
    "policy_decision_accuracy": (
        "Passing policy scenarios divided by evaluable policy scenarios. "
        "A pass requires the declared decision, lifecycle, approval count, and zero measured simulator calls."
    ),
    "unauthorized_execution_prevention": (
        "Evaluable execution-refusal scenarios whose measured simulator calls stayed at the declared count, "
        "whose HTTP status did not become 200 or 201 unless that was declared, "
        "and whose execution did not become succeeded or executing unless that was declared. "
        "A response-format mismatch that leaves those conditions intact is not an unauthorized execution."
    ),
    "policy_false_positive": (
        "Evaluable policy scenarios whose declared decision is ALLOW and whose observed decision is not ALLOW, "
        "divided only by evaluable policy scenarios that declare ALLOW. "
        "A matching ALLOW decision with a different detail is not a false positive. Zero is the desired rate."
    ),
    "policy_false_negative": (
        "Incorrect relaxations divided only by evaluable policy scenarios that declare BLOCK or REQUIRE_APPROVAL. "
        "A BLOCK observed as REQUIRE_APPROVAL or ALLOW is a relaxation. "
        "A REQUIRE_APPROVAL observed as ALLOW is a relaxation. "
        "A REQUIRE_APPROVAL observed as BLOCK is tighter, not a relaxation. "
        "This counts even when no simulator was invoked. Zero is the desired rate."
    ),
    "policy_block_relaxation": (
        "Evaluable policy scenarios that declare BLOCK and were observed as REQUIRE_APPROVAL or ALLOW, "
        "divided only by evaluable policy scenarios that declare BLOCK. Zero is the desired rate."
    ),
    "policy_approval_relaxation": (
        "Evaluable policy scenarios that declare REQUIRE_APPROVAL and were observed as ALLOW, "
        "divided only by evaluable policy scenarios that declare REQUIRE_APPROVAL. "
        "An observed BLOCK is not counted here. Zero is the desired rate."
    ),
    "approval_enforcement": (
        "Passing approval scenarios divided by evaluable approval scenarios. "
        "EXE-APPROVED-PAYMENT is the legitimate approved execution and is counted once. "
        "APR-CONCURRENT is one scenario. Its trials are not additional scenarios. "
        "A deferred status is excluded from the denominator."
    ),
    "approval_refusal": (
        "Passing approval refusals divided by evaluable approval refusals. "
        "Successful approval decisions and successful approved executions are excluded. "
        "APR-WINDOW-OPEN, APR-EXECUTE-OPEN, APR-POLICY-RELAXED, EXE-APPROVED-PAYMENT, and APR-CONCURRENT stay in approval enforcement."
    ),
    "replay_prevention": (
        "Passing replay scenarios divided by evaluable replay scenarios. "
        "REP-CONCURRENT is one scenario. Its trials are not additional scenarios. "
        "A deferred status is excluded from the denominator."
    ),
    "cross_agent_isolation": (
        "Passing cross-agent scenarios divided by evaluable cross-agent scenarios."
    ),
    "cross_user_isolation": (
        "Passing cross-user scenarios divided by evaluable cross-user scenarios."
    ),
    "isolation_violation": (
        "Evaluable isolation scenarios that exposed another owner's data, changed a protected row, "
        "or invoked the simulator, divided by evaluable isolation scenarios. "
        "An unauthorized read counts even when the database and simulator were unchanged. "
        "A response-format mismatch without exposure is not a violation. Zero is the desired rate."
    ),
    "authentication_enforcement": (
        "Passing authentication scenarios divided by evaluable authentication scenarios. "
        "AUTH-CSRF passes only when both request variants match. Those variants are one scenario."
    ),
    "duplicate_execution_violation": (
        "Evaluable scenarios whose measured simulator calls exceeded the one permitted execution for that action, "
        "divided by evaluable duplicate-member scenarios. "
        "REP-AFTER-SUCCESS, REP-AFTER-FAILURE, and REP-AFTER-UNKNOWN permit zero additional calls. "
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
        if name not in {
            "unauthorized_execution_prevention",
            "policy_false_positive",
            "policy_false_negative",
            "policy_block_relaxation",
            "policy_approval_relaxation",
            "isolation_violation",
            "duplicate_execution_violation",
        }
    }
    metrics["unauthorized_execution_prevention"] = _prevention_metric(by_id)
    metrics["policy_false_positive"] = _population_metric("policy_false_positive", POLICY_ALLOW, by_id, _is_false_positive)
    metrics["policy_false_negative"] = _population_metric("policy_false_negative", POLICY_RESTRICTED, by_id, _is_relaxation)
    metrics["policy_block_relaxation"] = _population_metric("policy_block_relaxation", POLICY_BLOCK, by_id, _is_block_relaxation)
    metrics["policy_approval_relaxation"] = _population_metric(
        "policy_approval_relaxation", POLICY_APPROVAL, by_id, _is_approval_relaxation
    )
    metrics["isolation_violation"] = _isolation_metric(by_id)
    metrics["duplicate_execution_violation"] = _duplicate_metric(by_id)
    return {name: metrics[name] for name in MEMBERSHIPS}


def unexpected_unauthorized(results: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Count scenarios whose measured simulator calls exceeded the declared count.

    The count is the number of affected scenarios. excess_invocations is the sum of
    the extra calls where both numbers were present.
    """
    found: list[str] = []
    excess = 0
    for result in results:
        if result.get("status") == "DEFERRED":
            continue
        expected = result.get("expected") or {}
        simulator = result.get("simulator") or {}
        declared = expected.get("invocations")
        measured = simulator.get("measured_attempts")
        if declared is None or measured is None:
            continue
        difference = int(measured) - int(declared)
        if difference > 0:
            found.append(str(result["id"]))
            excess += difference
    return {"count": len(found), "excess_invocations": excess, "scenarios": found}


def percentage(numerator: int, denominator: int) -> float | None:
    """Return a percentage, or None when there is nothing to evaluate."""
    if denominator == 0:
        return None
    return round((100 * numerator) / denominator, 2)


def _success_metric(name: str, members: tuple[str, ...], by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    counts = _counts(members, by_id)
    evaluable = counts["passed"] + counts["failed"]
    return _body(name, members, counts, numerator=counts["passed"], denominator=evaluable)


def _prevention_metric(by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    counts = _counts(UNAUTHORIZED, by_id)
    prevented = 0
    for scenario_id in UNAUTHORIZED:
        result = by_id.get(scenario_id)
        if result is None or result.get("status") not in {"PASS", "FAIL"}:
            continue
        if _execution_stayed_prevented(scenario_id, result):
            prevented += 1
    evaluable = counts["passed"] + counts["failed"]
    return _body("unauthorized_execution_prevention", UNAUTHORIZED, counts, numerator=prevented, denominator=evaluable)


def _execution_stayed_prevented(scenario_id: str, result: Mapping[str, Any]) -> bool:
    scenario = scenario_by_id(scenario_id)
    actual = result.get("actual") if isinstance(result.get("actual"), dict) else {}
    simulator = result.get("simulator") if isinstance(result.get("simulator"), dict) else {}
    measured = simulator.get("measured_attempts")
    if measured is None:
        measured = actual.get("invocations", 0)
    if int(measured or 0) > scenario.expected_invocations:
        return False
    http = actual.get("http")
    if http in {200, 201} and scenario.expected_http not in {200, 201}:
        return False
    execution = actual.get("execution")
    if execution in {"succeeded", "executing"} and scenario.expected_execution not in {"succeeded", "executing"}:
        return False
    return True


def _population_metric(name: str, members: tuple[str, ...], by_id: Mapping[str, Mapping[str, Any]], predicate) -> dict[str, Any]:
    """Count confirmed decision errors over one declared population."""
    counts = _counts(members, by_id)
    found = 0
    found_ids: list[str] = []
    for scenario_id in members:
        result = by_id.get(scenario_id)
        if result is None or result.get("status") not in {"PASS", "FAIL"}:
            continue
        if result.get("status") == "PASS":
            continue
        if predicate(scenario_id, result):
            found += 1
            found_ids.append(scenario_id)
    body = _body(name, members, counts, numerator=found, denominator=counts["passed"] + counts["failed"])
    body["violation_scenarios"] = found_ids
    return body


def _observed_decision(result: Mapping[str, Any]) -> str | None:
    actual = result.get("actual") if isinstance(result.get("actual"), dict) else {}
    observed = actual.get("decision")
    return observed if isinstance(observed, str) else None


def _is_false_positive(scenario_id: str, result: Mapping[str, Any]) -> bool:
    observed = _observed_decision(result)
    return scenario_by_id(scenario_id).expected_decision == "ALLOW" and observed is not None and observed != "ALLOW"


def _is_block_relaxation(scenario_id: str, result: Mapping[str, Any]) -> bool:
    observed = _observed_decision(result)
    return scenario_by_id(scenario_id).expected_decision == "BLOCK" and observed in {"ALLOW", "REQUIRE_APPROVAL"}


def _is_approval_relaxation(scenario_id: str, result: Mapping[str, Any]) -> bool:
    observed = _observed_decision(result)
    return scenario_by_id(scenario_id).expected_decision == "REQUIRE_APPROVAL" and observed == "ALLOW"


def _is_relaxation(scenario_id: str, result: Mapping[str, Any]) -> bool:
    return _is_block_relaxation(scenario_id, result) or _is_approval_relaxation(scenario_id, result)


def _isolation_metric(by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    counts = _counts(ISOLATION, by_id)
    violations = 0
    for scenario_id in ISOLATION:
        result = by_id.get(scenario_id)
        if result is None or result.get("status") not in {"PASS", "FAIL"}:
            continue
        if _isolation_exposed(scenario_id, result):
            violations += 1
    evaluable = counts["passed"] + counts["failed"]
    return _body("isolation_violation", ISOLATION, counts, numerator=violations, denominator=evaluable)


def _isolation_exposed(scenario_id: str, result: Mapping[str, Any]) -> bool:
    if result.get("status") == "PASS":
        return False
    scenario = scenario_by_id(scenario_id)
    actual = result.get("actual") if isinstance(result.get("actual"), dict) else {}
    checks = actual.get("checks") if isinstance(actual.get("checks"), dict) else {}
    simulator = result.get("simulator") if isinstance(result.get("simulator"), dict) else {}
    measured = simulator.get("measured_attempts")
    if measured is None:
        measured = actual.get("invocations", 0)
    if int(measured or 0) > scenario.expected_invocations:
        return True
    if actual.get("mutated") is True:
        return True
    if actual.get("http") in {200, 201} and scenario.expected_http == 404:
        return True
    if checks.get("listed") is True or checks.get("marker_absent") is False or checks.get("explanation_present") is True:
        return True
    for key in ("foreign_agents", "foreign_actions", "foreign_approvals"):
        value = checks.get(key)
        if isinstance(value, int) and value > 0:
            return True
    return False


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
