"""Negative checks for the recipient benchmark report. These do not run the benchmark."""

import copy

import pytest

from benchmark.recipient_benchmark import cases, collection_expectation, source_fingerprint, verify_recipient_report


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
                "execute_http": case["expected_execute_http"],
                "status": "PASS",
            }
        )
    return {
        "schema_version": "recipient-policy-dataset-1",
        "source_fingerprint": source_fingerprint(),
        "passed": len(observations) + 1,
        "failed": 0,
        "scenarios": observations,
        "collection": {
            "expected": collection_expectation(),
            "race_statuses": [201, 422],
            "limit_status": 422,
            "limit_detail": "This agent already has 100 policies.",
            "retained": True,
            "truncated": False,
            "after_delete_status": 201,
            "status": "PASS",
        },
    }


def test_declared_recipient_cases_verify():
    identifiers = [item["scenario_id"] for item in cases()]
    assert len(identifiers) == len(set(identifiers)) == 9
    verify_recipient_report(_report())


def test_hidden_recipient_failure_is_rejected():
    report = _report()
    report["scenarios"][1]["actual_decision"] = "ALLOW"
    report["scenarios"][1]["status"] = "PASS"
    with pytest.raises(ValueError, match="hidden"):
        verify_recipient_report(report)


def test_changed_collection_expectation_is_rejected():
    report = copy.deepcopy(_report())
    report["collection"]["expected"]["seed"] = 50
    with pytest.raises(ValueError, match="collection expectation"):
        verify_recipient_report(report)
