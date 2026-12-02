"""PostgreSQL concurrency contracts that do not open a database connection."""

import json
import threading
from pathlib import Path

import pytest

from benchmark.isolation import IsolationError
from benchmark.postgres_url import APPLICATION_TABLES, explicit_postgres_url, require_empty_counts, validate_postgres_url
from benchmark.report import render_markdown, write_reports
from benchmark.trials import (
    REQUIRED_TRIALS,
    EntryCounter,
    classify_approval_trial,
    classify_execution_trial,
    classify_trials,
    trial_metrics,
    workers_terminated,
)


_LOCAL = "postgresql://agentshield:fictional-password@127.0.0.1:5433/agentshield_test"


def test_local_postgres_url_is_rewritten_without_opening_it() -> None:
    rewritten = validate_postgres_url(_LOCAL)
    assert rewritten.startswith("postgresql+psycopg://")
    assert validate_postgres_url(rewritten) == rewritten


def test_cloud_and_redirecting_urls_are_rejected() -> None:
    samples = {
        "postgresql://agentshield:fictional-password@db.example.supabase.co:5433/agentshield_test": "supabase_url",
        "postgresql://agentshield:fictional-password@8.8.8.8:5433/agentshield_test": "remote_host",
        "postgresql://agentshield:fictional-password@127.0.0.1:5432/agentshield_test": "unexpected_port",
        "postgresql://agentshield:fictional-password@127.0.0.1:5433/postgres": "unexpected_database",
        "postgresql://other:fictional-password@127.0.0.1:5433/agentshield_test": "unexpected_user",
        "postgresql://agentshield@127.0.0.1:5433/agentshield_test": "missing_password",
        _LOCAL + "?hostaddr=8.8.8.8": "unrecognized_option",
        _LOCAL + "#redirect": "unrecognized_option",
        "": "missing_postgres_url",
    }
    for url, code in samples.items():
        with pytest.raises(IsolationError) as caught:
            validate_postgres_url(url)
        assert caught.value.code == code
        assert "8.8.8.8" not in str(caught.value)
        assert "supabase.co" not in str(caught.value)
        assert "fictional-password" not in str(caught.value)


def test_postgres_url_does_not_fall_back_to_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BENCHMARK_POSTGRES_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", _LOCAL)
    with pytest.raises(IsolationError) as caught:
        explicit_postgres_url()
    assert caught.value.code == "missing_postgres_url"


def test_nonempty_database_is_rejected_without_a_connection() -> None:
    empty = {name: 0 for name in APPLICATION_TABLES}
    require_empty_counts(empty)
    occupied = dict(empty)
    occupied["users"] = 2
    with pytest.raises(IsolationError) as caught:
        require_empty_counts(occupied)
    assert caught.value.code == "nonempty_database"
    assert caught.value.details["table_counts"]["users"] == 2


def test_bounded_rendezvous_times_out_and_releases_two_callers() -> None:
    single = EntryCounter(0.05, release_delay=0)
    assert single.rendezvous(2) is False
    counter = EntryCounter(1, release_delay=0.01)
    results: list[bool] = []

    def enter() -> None:
        results.append(counter.rendezvous(2))

    threads = [threading.Thread(target=enter), threading.Thread(target=enter)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(2)
    assert results == [True, True]
    assert counter.met is True


def test_cleanup_waits_until_workers_finish() -> None:
    event = threading.Event()
    thread = threading.Thread(target=event.wait)
    thread.start()
    assert workers_terminated([thread]) is False
    event.set()
    thread.join(1)
    assert workers_terminated([thread]) is True


def test_trial_classification_covers_pass_fail_and_inconclusive() -> None:
    approval = _approval()
    assert classify_approval_trial(approval) == ("PASS", None)
    approval["overlap"] = False
    assert classify_approval_trial(approval)[0] == "INCONCLUSIVE"
    approval["overlap"] = True
    approval["http_codes"] = [200, 200]
    assert classify_approval_trial(approval) == ("FAIL", "http_pair")
    execution = _execution()
    assert classify_execution_trial(execution) == ("PASS", None)
    execution["invocations"] = 2
    execution["successes"] = 2
    assert classify_execution_trial(execution) == ("FAIL", "simulator_invocation")
    assert classify_trials([{"status": "PASS"} for _ in range(REQUIRED_TRIALS)]) == ("PASS", None)
    partial = [{"status": "PASS"} for _ in range(REQUIRED_TRIALS - 1)]
    assert classify_trials(partial) == ("INCONCLUSIVE", "incomplete_trials")
    failed = partial + [{"status": "FAIL", "failure_category": "simulator_invocation"}]
    assert classify_trials(failed) == ("FAIL", "simulator_invocation")


def test_trial_metrics_stay_separate_from_scenario_counts() -> None:
    approval = [{"status": "PASS", "completed": True, "invocations": 0, "overlap": True} for _ in range(REQUIRED_TRIALS)]
    execution = [{"status": "PASS", "completed": True, "invocations": 1, "overlap": True} for _ in range(REQUIRED_TRIALS)]
    metrics = trial_metrics(approval, execution)
    assert metrics["approval_contention_correctness"]["denominator"] == REQUIRED_TRIALS
    assert metrics["execution_contention_correctness"]["numerator"] == REQUIRED_TRIALS
    assert metrics["duplicate_execution_violations"]["numerator"] == 0
    assert metrics["duplicate_execution_violations"]["denominator"] == REQUIRED_TRIALS
    assert metrics["unexpected_unauthorized_simulator_invocations"]["numerator"] == 0
    assert metrics["trials_with_demonstrated_request_overlap"]["denominator"] == REQUIRED_TRIALS * 2
    execution[0]["invocations"] = 2
    assert trial_metrics(approval, execution)["duplicate_execution_violations"]["numerator"] == 1


def test_markdown_repeats_the_json_trial_count(tmp_path: Path) -> None:
    report = {
        "schema_version": "2",
        "suite": "combined",
        "run_id": "combined-example",
        "generated_at": "2026-12-02T00:00:00Z",
        "git": {"commit": "abc", "dirty": True},
        "counts": {"planned": 44, "sequential": 42, "passed": 44, "failed": 0, "inconclusive": 0, "deferred": 0},
        "metrics": {},
        "unexpected_unauthorized_simulator_invocations": {"count": 0, "scenarios": []},
        "scenarios": [],
        "trial_metrics": {"approval_contention_correctness": {"numerator": 30, "denominator": 30, "percentage": 100.0}},
        "failed": [],
        "inconclusive": [],
        "cleanup": {},
        "limitations": [],
        "environment": {},
    }
    json_path, markdown_path = write_reports(report, tmp_path, ["fictional-password"])
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    text = markdown_path.read_text(encoding="utf-8")
    rendered = render_markdown(loaded)
    assert "approval_contention_correctness: 30/30 (100.0%)" in text
    assert "approval_contention_correctness: 30/30 (100.0%)" in rendered
    assert "Planned scenarios: 44" in text
    assert "not a PostgreSQL test of every scenario" in text


def _approval() -> dict:
    return {
        "completed": True,
        "http_codes": [200, 409],
        "conflict_detail": "This approval has already been decided.",
        "invocations": 0,
        "successes": 0,
        "approval_rows": 1,
        "stored_approval": "approved",
        "stored_lifecycle": "approved",
        "winner_status": "approved",
        "reviewer_consistent": True,
        "audit_decisions": 1,
        "overlap": True,
    }


def _execution() -> dict:
    return {
        "completed": True,
        "http_codes": [200, 409],
        "conflict_detail": "This action cannot be executed again.",
        "invocations": 1,
        "successes": 1,
        "stored_execution": "succeeded",
        "stored_lifecycle": "allowed",
        "stored_decision": "ALLOW",
        "stored_result": {"outcome": "sent"},
        "simulated": True,
        "overlap": True,
    }
