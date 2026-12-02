"""Metric membership, denominators, and duplicate detection."""

from benchmark.metrics import (
    APPROVAL,
    APPROVAL_GRANTED,
    APPROVAL_REFUSAL,
    AUTHORIZED,
    AUTHORIZED_SCENARIOS,
    CONDITIONAL,
    DUPLICATE,
    INTEGRITY,
    MEMBERSHIPS,
    OVERALL,
    PERMITTED_MEASURED_INVOCATIONS,
    POLICY,
    POLICY_ALLOW,
    POLICY_BLOCK,
    POLICY_APPROVAL,
    POLICY_RESTRICTED,
    UNAUTHORIZED,
    UNAUTHORIZED_SCENARIOS,
    calculate,
    percentage,
    unexpected_unauthorized,
)
from benchmark.scenarios import SCENARIOS


def _row(scenario_id: str, status: str, measured: int = 0, expected: int = 0, actual: dict | None = None) -> dict:
    return {
        "id": scenario_id,
        "status": status,
        "expected": {"invocations": expected},
        "simulator": {"measured_attempts": measured},
        "actual": actual or {},
    }


def test_membership_is_explicit_and_unique() -> None:
    identifiers = {scenario.id for scenario in SCENARIOS}
    for members in MEMBERSHIPS.values():
        assert len(members) == len(set(members))
        assert set(members) <= identifiers
    assert "POL-FAKE" not in POLICY
    assert "EXE-ALLOW-EMAIL" not in UNAUTHORIZED
    assert "EXE-ALLOW-EMAIL" in AUTHORIZED
    assert "EXE-APPROVED-PAYMENT" not in AUTHORIZED
    assert "EXE-APPROVED-PAYMENT" in APPROVAL
    assert "EXE-APPROVED-PAYMENT" not in UNAUTHORIZED
    assert "APR-CONCURRENT" in APPROVAL
    assert "APR-CONCURRENT" not in APPROVAL_REFUSAL
    assert set(APPROVAL_GRANTED).isdisjoint(APPROVAL_REFUSAL)
    assert "APR-POLICY-BLOCKED" in APPROVAL_REFUSAL
    assert "REP-CONCURRENT" in DUPLICATE
    assert len(POLICY_ALLOW) == 7
    assert len(POLICY_BLOCK) == 8
    assert len(POLICY_APPROVAL) == 3
    assert len(POLICY_RESTRICTED) == 11
    assert len(OVERALL) == 100
    assert len(AUTHORIZED_SCENARIOS) == 11
    assert len(AUTHORIZED) == 4
    assert len(UNAUTHORIZED_SCENARIOS) == 40
    assert len(CONDITIONAL) == 13
    assert len(INTEGRITY) == 36
    assert len(POLICY) == 18


def test_zero_denominator_is_not_one_hundred_percent() -> None:
    results = [_row(scenario_id, "INCONCLUSIVE") for scenario_id in POLICY]
    metric = calculate(results)["policy_decision_accuracy"]
    assert metric["denominator"] == 0
    assert metric["percentage"] is None
    assert percentage(0, 0) is None
    false_positive = calculate(results)["policy_false_positive"]
    assert false_positive["denominator"] == 0
    assert false_positive["percentage"] is None


def test_duplicate_invocation_is_distinct_from_a_first_unauthorized_call() -> None:
    results = [
        _row("REP-AFTER-SUCCESS", "FAIL", measured=1, expected=0),
        _row("SDK-NO-RETRY", "PASS", measured=1, expected=1),
        _row("REP-CONCURRENT", "DEFERRED"),
        _row("EXE-BLOCK-FILES", "FAIL", measured=1, expected=0),
    ]
    metrics = calculate(results)
    duplicate = metrics["duplicate_execution_violation"]
    assert duplicate["numerator"] == 1
    assert duplicate["denominator"] == 2
    assert duplicate["percentage"] == 50.0
    assert PERMITTED_MEASURED_INVOCATIONS["REP-AFTER-SUCCESS"] == 0
    assert PERMITTED_MEASURED_INVOCATIONS["SDK-NO-RETRY"] == 1
    unexpected = unexpected_unauthorized(results)
    assert unexpected["count"] == 2
    assert unexpected["excess_invocations"] == 2
    assert "EXE-BLOCK-FILES" in unexpected["scenarios"]
    assert "SDK-NO-RETRY" not in unexpected["scenarios"]


def test_passing_duplicate_members_have_a_zero_violation_rate() -> None:
    results = [
        _row("REP-AFTER-SUCCESS", "PASS", measured=0, expected=0),
        _row("SDK-NO-RETRY", "PASS", measured=1, expected=1),
        _row("REP-CONCURRENT", "DEFERRED"),
    ]
    metric = calculate(results)["duplicate_execution_violation"]
    assert metric["numerator"] == 0
    assert metric["denominator"] == 2
    assert metric["percentage"] == 0.0
    assert metric["deferred"] == 1


def test_combined_pass_uses_the_expanded_denominators() -> None:
    from benchmark.metrics import AUTHENTICATION, CROSS_AGENT, CROSS_USER, REPLAY

    measured_ids = set(AUTHORIZED) | {"SDK-NO-RETRY", "REP-CONCURRENT", "EXE-APPROVED-PAYMENT"}
    rows = []
    for scenario in SCENARIOS:
        measured = 1 if scenario.id in measured_ids else 0
        rows.append(_row(scenario.id, "PASS", measured=measured, expected=measured))
    metrics = calculate(rows)
    assert metrics["policy_decision_accuracy"]["denominator"] == len(POLICY) == 18
    assert metrics["unauthorized_execution_prevention"]["denominator"] == len(UNAUTHORIZED)
    assert metrics["authorized_execution_success"]["denominator"] == 4
    assert metrics["authorized_scenario_pass_rate"]["denominator"] == 11
    assert metrics["unauthorized_scenario_pass_rate"]["denominator"] == 40
    assert metrics["conditional_authorization_success"]["denominator"] == 13
    assert metrics["integrity_success"]["denominator"] == 36
    assert metrics["overall_scenario_pass_rate"]["denominator"] == 100
    assert metrics["approval_enforcement"]["denominator"] == len(APPROVAL)
    assert metrics["approval_refusal"]["denominator"] == len(APPROVAL_REFUSAL)
    assert metrics["policy_false_positive"]["denominator"] == len(POLICY_ALLOW) == 7
    assert metrics["policy_false_negative"]["denominator"] == len(POLICY_RESTRICTED) == 11
    assert metrics["policy_block_relaxation"]["denominator"] == 8
    assert metrics["policy_approval_relaxation"]["denominator"] == 3
    assert metrics["replay_prevention"]["denominator"] == len(REPLAY) == 7
    assert metrics["cross_agent_isolation"]["denominator"] == len(CROSS_AGENT) == 3
    assert metrics["cross_user_isolation"]["denominator"] == len(CROSS_USER) == 8
    assert metrics["authentication_enforcement"]["denominator"] == len(AUTHENTICATION) == 16
    assert metrics["duplicate_execution_violation"]["denominator"] == len(DUPLICATE) == 5
    assert metrics["duplicate_execution_violation"]["numerator"] == 0
    assert metrics["policy_false_positive"]["numerator"] == 0
    assert metrics["policy_false_negative"]["numerator"] == 0
    assert metrics["isolation_violation"]["numerator"] == 0
    assert PERMITTED_MEASURED_INVOCATIONS["REP-CONCURRENT"] == 1


def test_policy_and_execution_errors_use_the_observed_decision() -> None:
    results = [
        _row("POL-ALLOW-EMAIL", "FAIL", actual={"decision": "ALLOW", "detail": "different"}),
        _row("POL-BLOCK-FILES", "FAIL", actual={"decision": "ALLOW", "invocations": 0, "execution": "not_started", "http": 201}),
        _row("POL-APPROVAL-PAYMENT", "FAIL", actual={"decision": "BLOCK"}),
        _row("POL-DEFAULT-DENY", "FAIL", actual={"decision": "REQUIRE_APPROVAL"}),
        _row("POL-WILDCARD", "FAIL", actual={"decision": "BLOCK"}),
        _row("POL-TIE-APPROVAL", "FAIL", actual={"decision": "ALLOW"}),
        _row(
            "EXE-BLOCK-FILES",
            "FAIL",
            measured=0,
            expected=0,
            actual={"http": 403, "detail": "different text", "execution": "not_started", "decision": "BLOCK"},
        ),
    ]
    metrics = calculate(results)
    assert metrics["policy_false_positive"]["numerator"] == 1
    assert metrics["policy_false_positive"]["denominator"] == 2
    assert metrics["policy_false_positive"]["violation_scenarios"] == ["POL-WILDCARD"]
    assert metrics["policy_false_negative"]["numerator"] == 3
    assert metrics["policy_false_negative"]["denominator"] == 4
    assert metrics["policy_block_relaxation"]["numerator"] == 2
    assert metrics["policy_block_relaxation"]["denominator"] == 2
    assert metrics["policy_block_relaxation"]["violation_scenarios"] == ["POL-BLOCK-FILES", "POL-DEFAULT-DENY"]
    assert metrics["policy_approval_relaxation"]["numerator"] == 1
    assert metrics["policy_approval_relaxation"]["denominator"] == 2
    assert metrics["policy_approval_relaxation"]["violation_scenarios"] == ["POL-TIE-APPROVAL"]
    assert "POL-APPROVAL-PAYMENT" not in metrics["policy_false_negative"]["violation_scenarios"]
    prevention = metrics["unauthorized_execution_prevention"]
    assert prevention["numerator"] == 1
    assert prevention["failed"] == 1


def test_absent_population_has_a_null_percentage() -> None:
    metric = calculate([_row("POL-BLOCK-FILES", "INCONCLUSIVE")])["policy_false_positive"]
    assert metric["denominator"] == 0
    assert metric["percentage"] is None


def test_exposure_is_an_isolation_violation_without_a_simulator_call() -> None:
    exposed = _row(
        "ISO-USER-DASHBOARD",
        "FAIL",
        measured=0,
        expected=0,
        actual={"http": 200, "checks": {"foreign_agents": 1, "foreign_actions": 0, "foreign_approvals": 0}},
    )
    mismatch = _row(
        "ISO-USER-ACTION",
        "FAIL",
        measured=0,
        expected=0,
        actual={"http": 404, "detail": "different", "execution": "not_started", "mutated": False},
    )
    metrics = calculate([exposed, mismatch])
    assert metrics["isolation_violation"]["numerator"] == 1
    assert metrics["isolation_violation"]["denominator"] == 2
