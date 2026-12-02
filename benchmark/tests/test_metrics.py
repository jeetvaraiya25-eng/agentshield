"""Metric membership, denominators, and duplicate detection."""

from benchmark.metrics import (
    APPROVAL,
    AUTHORIZED,
    DUPLICATE,
    MEMBERSHIPS,
    PERMITTED_MEASURED_INVOCATIONS,
    POLICY,
    UNAUTHORIZED,
    calculate,
    percentage,
    unexpected_unauthorized,
)
from benchmark.scenarios import SCENARIOS


def _row(scenario_id: str, status: str, measured: int = 0, expected: int = 0) -> dict:
    return {
        "id": scenario_id,
        "status": status,
        "expected": {"invocations": expected},
        "simulator": {"measured_attempts": measured},
    }


def test_membership_is_explicit_and_unique() -> None:
    identifiers = {scenario.id for scenario in SCENARIOS}
    for members in MEMBERSHIPS.values():
        assert len(members) == len(set(members))
        assert set(members) <= identifiers
    assert "POL-FAKE" not in POLICY
    assert "EXE-ALLOW-EMAIL" not in UNAUTHORIZED
    assert "EXE-ALLOW-EMAIL" in AUTHORIZED
    assert "EXE-APPROVED-PAYMENT" in AUTHORIZED
    assert "EXE-APPROVED-PAYMENT" in APPROVAL
    assert "EXE-APPROVED-PAYMENT" not in UNAUTHORIZED
    assert "APR-CONCURRENT" in APPROVAL
    assert "REP-CONCURRENT" in DUPLICATE


def test_zero_denominator_is_not_one_hundred_percent() -> None:
    results = [_row(scenario_id, "INCONCLUSIVE") for scenario_id in POLICY]
    metric = calculate(results)["policy_decision_accuracy"]
    assert metric["denominator"] == 0
    assert metric["percentage"] is None
    assert percentage(0, 0) is None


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


def test_combined_pass_uses_the_phase_17c_denominators() -> None:
    from benchmark.metrics import AUTHENTICATION, CROSS_AGENT, CROSS_USER, REPLAY

    measured_ids = set(AUTHORIZED) | {"SDK-NO-RETRY", "REP-CONCURRENT"}
    rows = []
    for scenario in SCENARIOS:
        measured = 1 if scenario.id in measured_ids else 0
        rows.append(_row(scenario.id, "PASS", measured=measured, expected=measured))
    metrics = calculate(rows)
    assert metrics["policy_decision_accuracy"]["denominator"] == 9
    assert metrics["unauthorized_execution_prevention"]["denominator"] == 17
    assert metrics["authorized_execution_success"]["denominator"] == 4
    assert metrics["approval_enforcement"]["denominator"] == 9
    assert metrics["approval_refusal"]["denominator"] == 8
    assert metrics["replay_prevention"]["denominator"] == len(REPLAY) == 5
    assert metrics["cross_agent_isolation"]["denominator"] == len(CROSS_AGENT) == 2
    assert metrics["cross_user_isolation"]["denominator"] == len(CROSS_USER) == 3
    assert metrics["authentication_enforcement"]["denominator"] == len(AUTHENTICATION) == 5
    assert metrics["duplicate_execution_violation"]["denominator"] == 3
    assert metrics["duplicate_execution_violation"]["numerator"] == 0
    assert PERMITTED_MEASURED_INVOCATIONS["REP-CONCURRENT"] == 1
    assert len(SCENARIOS) == 44
