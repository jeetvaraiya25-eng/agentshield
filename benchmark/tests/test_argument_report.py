"""Negative checks for the argument-aware benchmark report. These do not run the benchmark."""

import copy

import pytest

from benchmark.argument_benchmark import cases, source_fingerprint, verify_argument_report


def _report() -> dict:
    observations = []
    for case in cases():
        observations.append(
            {
                "scenario_id": case["scenario_id"],
                "classification": case["classification"],
                "expected_decision": case["expected_decision"],
                "actual_decision": case["expected_decision"],
                "expected_reason_code": case["expected_reason_code"],
                "actual_reason_code": case["expected_reason_code"],
                "expected_simulator_invocations": case["expected_simulator_invocations"],
                "actual_simulator_invocations": case["expected_simulator_invocations"],
                "http": 201,
                "execute_http": 200 if case["expected_decision"] == "ALLOW" else None,
                "status": "PASS",
            }
        )
    return {
        "schema_version": "argument-security-dataset-1",
        "source_fingerprint": source_fingerprint(),
        "passed": len(observations),
        "failed": 0,
        "scenarios": observations,
    }


def test_declared_cases_are_unique_and_the_clean_report_verifies():
    identifiers = [item["scenario_id"] for item in cases()]
    assert len(identifiers) == len(set(identifiers)) == 23
    first = source_fingerprint()
    assert first == source_fingerprint()
    verify_argument_report(_report())


def test_changed_observation_is_rejected():
    report = _report()
    report["scenarios"][0]["actual_decision"] = "BLOCK"
    report["scenarios"][0]["status"] = "PASS"
    with pytest.raises(ValueError, match="hidden"):
        verify_argument_report(report)


def test_missing_scenario_is_rejected():
    report = _report()
    report["scenarios"] = report["scenarios"][:-1]
    report["passed"] = 22
    with pytest.raises(ValueError, match="scenario set"):
        verify_argument_report(report)


def test_inconsistent_totals_are_rejected():
    report = _report()
    report["scenarios"][0]["actual_decision"] = "BLOCK"
    report["scenarios"][0]["status"] = "FAIL"
    report["failed"] = 0
    with pytest.raises(ValueError, match="summary counts"):
        verify_argument_report(report)


def test_verifier_does_not_accept_a_copied_mutation_of_a_valid_report():
    original = _report()
    mutated = copy.deepcopy(original)
    mutated["scenarios"][1]["actual_reason_code"] = "legacy_match"
    mutated["scenarios"][1]["status"] = "FAIL"
    mutated["passed"] = 22
    mutated["failed"] = 1
    verify_argument_report(mutated)
    verify_argument_report(original)
