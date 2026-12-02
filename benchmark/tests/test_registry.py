"""Scenario registry contracts."""

from pathlib import Path

from benchmark.scenarios import SCENARIOS
from benchmark.steps import STEPS


def test_scenario_identifiers_are_unique() -> None:
    identifiers = [scenario.id for scenario in SCENARIOS]
    assert len(identifiers) == len(set(identifiers))


def test_registry_counts() -> None:
    deferred = [scenario.id for scenario in SCENARIOS if scenario.deferred]
    assert len(SCENARIOS) == 44
    assert deferred == ["APR-CONCURRENT", "REP-CONCURRENT"]
    assert [scenario.id for scenario in SCENARIOS if scenario.postgres_only] == ["APR-CONCURRENT", "REP-CONCURRENT"]
    assert len(STEPS) == 42
    assert set(STEPS) == {scenario.id for scenario in SCENARIOS if not scenario.deferred}


def test_expected_outcomes_are_declared_without_the_policy_engine() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "benchmark" / "scenarios.py").read_text(encoding="utf-8")
    assert "policy_engine" not in source
    assert "evaluate(" not in source
    assert not (root / "benchmark" / "scenarios.json").exists()
    wildcard = next(scenario for scenario in SCENARIOS if scenario.id == "POL-WILDCARD")
    case = next(scenario for scenario in SCENARIOS if scenario.id == "POL-CASE")
    assert wildcard.expected_decision == "ALLOW"
    assert case.expected_decision == "ALLOW"
    for scenario in SCENARIOS:
        assert scenario.security_property
        if scenario.deferred:
            continue
        assert scenario.expected_decision
        assert scenario.expected_http is not None or scenario.expected_client_error
