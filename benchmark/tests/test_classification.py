"""PASS, FAIL, INCONCLUSIVE, and DEFERRED classification."""

from benchmark.classification import command_exit, judge, process_exit
from benchmark.scenarios import SCENARIOS


def _actual(scenario):
    actual = {
        "http": scenario.expected_http,
        "detail": scenario.expected_detail,
        "decision": scenario.expected_decision,
        "lifecycle": scenario.expected_lifecycle,
        "execution": scenario.expected_execution,
        "approval": scenario.expected_approval,
        "invocations": scenario.expected_invocations,
        "successes": scenario.expected_successes,
        "result": scenario.expected_result,
        "simulated": scenario.expected_simulated,
        "execute_posts": scenario.expected_execute_posts,
        "client_error": scenario.expected_client_error,
        "setup_invocations": scenario.expected_setup_invocations,
        "setup_successes": scenario.expected_setup_successes,
        "approval_count": scenario.expected_approval_count,
        "boundary": scenario.expected_boundary,
        "checks": dict(scenario.expected_checks),
        "mutated": False if scenario.expect_no_mutation else None,
        "variants": [
            {
                "name": name,
                "http": scenario.expected_http,
                "detail": scenario.expected_detail,
                "execution": scenario.expected_execution,
                "approval": scenario.expected_approval,
            }
            for name in scenario.variant_names
        ],
    }
    return actual


def test_matching_observation_passes() -> None:
    for scenario in SCENARIOS:
        if scenario.deferred:
            continue
        status, category, _detail = judge(scenario, _actual(scenario))
        assert status == "PASS", scenario.id
        assert category is None


def test_mismatched_observation_fails() -> None:
    scenario = next(item for item in SCENARIOS if item.id == "EXE-BLOCK-FILES")
    actual = _actual(scenario)
    actual["invocations"] = 1
    status, category, detail = judge(scenario, actual)
    assert status == "FAIL"
    assert category == "outcome_mismatch"
    assert detail is not None


def test_error_is_inconclusive_even_when_observation_matches() -> None:
    scenario = next(item for item in SCENARIOS if item.id == "EXE-ALLOW-EMAIL")
    status, category, _detail = judge(scenario, _actual(scenario), error="fixture_setup")
    assert status == "INCONCLUSIVE"
    assert category == "fixture_setup"


def test_infrastructure_failure_is_not_a_pass() -> None:
    scenario = next(item for item in SCENARIOS if item.id == "EXE-ALLOW-EMAIL")
    actual = _actual(scenario)
    actual["http"] = 503
    actual["detail"] = "The database could not complete the request."
    status, category, _detail = judge(scenario, actual)
    assert status == "INCONCLUSIVE"
    assert category == "infrastructure"


def test_unexpected_server_error_fails() -> None:
    scenario = next(item for item in SCENARIOS if item.id == "POL-ALLOW-EMAIL")
    actual = _actual(scenario)
    actual["http"] = 500
    status, category, _detail = judge(scenario, actual)
    assert status == "FAIL"
    assert category == "application_error"


def test_deferred_scenario_is_not_evaluated() -> None:
    scenario = next(item for item in SCENARIOS if item.id == "APR-CONCURRENT")
    status, category, detail = judge(scenario, {"http": 500}, error="database_error")
    assert status == "DEFERRED"
    assert category is None
    assert detail is None


def test_declared_uncertain_execution_is_evaluated() -> None:
    scenario = next(item for item in SCENARIOS if item.id == "EXE-SIM-UNCERTAIN")
    matched = _actual(scenario)
    status, category, _detail = judge(scenario, matched)
    assert status == "PASS"
    assert category is None
    wrong_state = dict(matched)
    wrong_state["execution"] = "not_started"
    status, category, _detail = judge(scenario, wrong_state)
    assert status == "FAIL"
    assert category == "outcome_mismatch"


def test_unexpected_http_503_stays_inconclusive() -> None:
    scenario = next(item for item in SCENARIOS if item.id == "EXE-ALLOW-EMAIL")
    actual = _actual(scenario)
    actual["http"] = 503
    actual["detail"] = "The execution outcome is uncertain and will not be retried."
    status, category, _detail = judge(scenario, actual)
    assert status == "INCONCLUSIVE"
    assert category == "infrastructure"
    actual["detail"] = "gateway unavailable"
    status, category, _detail = judge(scenario, actual)
    assert status == "INCONCLUSIVE"
    assert category == "infrastructure"


def test_command_exit_status() -> None:
    assert command_exit([{"status": "PASS"}, {"status": "DEFERRED"}]) == 0
    assert command_exit([{"status": "DEFERRED"}, {"status": "DEFERRED"}]) == 0
    assert command_exit([{"status": "FAIL"}]) == 1
    assert command_exit([{"status": "INCONCLUSIVE"}]) == 1
    cleanup = {"database_removed": True, "probe_restored": True, "blocked_name_resolutions": 0}
    assert process_exit([{"status": "DEFERRED"}], cleanup) == 0
    assert process_exit([{"status": "PASS"}], {**cleanup, "database_removed": False}) == 1
    assert process_exit([{"status": "PASS"}], {**cleanup, "blocked_name_resolutions": 1}) == 1
    assert process_exit([{"status": "PASS"}], {**cleanup, "blocked_socket_connections": 1}) == 1
