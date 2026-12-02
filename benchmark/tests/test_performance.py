"""Statistical and accounting tests. Timings here are synthetic."""

import json

import pytest

from benchmark.performance import _hard_failure, _run_batch
from benchmark.report import redact
from benchmark.stats import (
    TIMER_RESOLUTION_MS,
    distribution,
    expected_invocations,
    nearest_rank,
    overhead,
    require_fresh_ids,
    split_warmup,
    summarize_samples,
    throughput,
)


def test_nearest_rank_median_and_percentiles() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert nearest_rank(values, 50) == 2.0
    assert nearest_rank(values, 95) == 4.0
    assert nearest_rank(values, 99) == 4.0
    assert nearest_rank([7.5], 99) == 7.5
    assert nearest_rank([], 50) is None
    with pytest.raises(ValueError):
        nearest_rank([1.0], 0)


def test_distribution_empty_and_single() -> None:
    empty = distribution([])
    assert empty["median"] is None
    assert empty["minimum"] is None
    single = distribution([4.25])
    assert single["minimum"] == single["maximum"] == single["mean"] == single["median"] == 4.25


def test_failed_samples_are_not_in_the_success_distribution() -> None:
    summary = summarize_samples(
        [
            {"classification": "success", "latency_ms": 10},
            {"classification": "failed", "latency_ms": 80},
            {"classification": "inconclusive", "latency_ms": 5},
        ],
        planned=3,
        warmup=10,
        concurrency=1,
        elapsed_seconds=2,
    )
    assert summary["successful"] == 1
    assert summary["failed"] == 1
    assert summary["inconclusive"] == 1
    assert summary["latency_ms"]["median"] == 10
    assert summary["failed_latency_ms"]["median"] == 80
    assert summary["successful_operations_per_second"] == 0.5
    assert summary["attempted_operations_per_second"] == 1.5


def test_throughput_and_overhead() -> None:
    assert throughput(10, 2) == 5
    assert throughput(1, 0) is None
    compared = overhead(30, 10)
    assert compared["absolute_ms"] == 20
    assert compared["relative_percent"] == 200
    assert compared["ratio"] == 3
    negative = overhead(4, 6)
    assert negative["absolute_ms"] == -2
    unstable = overhead(1, TIMER_RESOLUTION_MS / 10)
    assert unstable["absolute_ms"] == pytest.approx(1 - TIMER_RESOLUTION_MS / 10)
    assert unstable["relative_percent"] is None
    assert unstable["reason"] == "direct_median_below_timer_resolution"
    assert overhead(None, 1)["reason"] == "missing_median"


def test_warmup_fresh_ids_and_invocation_expectations() -> None:
    warmup, measured = split_warmup(list(range(12)), 10)
    assert warmup == list(range(10))
    assert measured == [10, 11]
    require_fresh_ids(["a", "b"])
    with pytest.raises(ValueError):
        require_fresh_ids(["a", "a"])
    assert expected_invocations("blocked", 4) == 0
    assert expected_invocations("protected", 4) == 4
    assert expected_invocations("direct", 4) == 4
    assert expected_invocations("none", 4) == 0


def test_concurrent_batch_accounts_for_every_item() -> None:
    samples, elapsed = _run_batch(4, list(range(8)), lambda item: {"classification": "success", "latency_ms": item, "http": 200})
    assert len(samples) == 8
    assert {sample["latency_ms"] for sample in samples} == set(range(8))
    assert elapsed >= 0
    failed = _run_batch(2, [1, 2], lambda _item: (_ for _ in ()).throw(RuntimeError("synthetic")))
    assert len(failed[0]) == 2
    assert all(sample["classification"] == "inconclusive" for sample in failed[0])


def test_sqlite_lock_is_not_a_hidden_failure() -> None:
    assert _hard_failure({"status": "failed"}) is True
    assert _hard_failure({"status": "inconclusive", "concurrency": 1, "infrastructure_only": True}) is True
    assert _hard_failure({"status": "inconclusive", "concurrency": 8, "infrastructure_only": True}) is False
    assert _hard_failure({"status": "passed", "concurrency": 1}) is False


def test_snapshot_is_static_and_omits_raw_samples() -> None:
    from benchmark.final_report import AssembleError, _require_compatible
    from benchmark.snapshot import build_snapshot

    final = {
        "schema_version": "3",
        "suite": "final",
        "run_id": "final-1",
        "generated_at": "2026-12-02T00:00:00Z",
        "security_summary": {"planned": 44, "passed": 44, "failed": 0, "inconclusive": 0, "deferred": 0},
        "security_metrics": {"duplicate_execution_violation": {"numerator": 0, "denominator": 3, "percentage": 0, "direction": "lower-is-better"}},
        "scenarios": [{"id": "POL-ALLOW-EMAIL", "status": "PASS", "category": "policy", "expected": {"secret": "hidden"}}],
        "performance": {
            "sqlite": {
                "environment": {"database": "sqlite"},
                "workloads": [{"id": "direct_email_send", "concurrency": 1, "latency_ms": {"median": 1.2}, "samples_ms": [1, 2, 3]}],
                "overhead": [{"tool": "email/send", "concurrency": 1, "absolute_ms": 4.5, "relative_percent": 10}],
            }
        },
        "limitations": ["Gemini stayed disabled."],
    }
    snapshot = build_snapshot(final)
    assert snapshot["static_snapshot"] is True
    assert snapshot["live_monitoring"] is False
    assert "samples_ms" not in json.dumps(snapshot)
    assert snapshot["scenarios"] == [{"id": "POL-ALLOW-EMAIL", "status": "PASS", "category": "policy"}]
    with pytest.raises(AssembleError):
        _require_compatible({"schema_version": "1"}, {}, {})


def test_report_redaction_removes_urls_and_secrets() -> None:
    cleaned = redact(
        {
            "schema_version": "performance-1",
            "suite": "performance",
            "note": "postgresql://agentshield:secret@127.0.0.1:5433/agentshield_test",
            "api_key": "ash_agent_secret",
            "latency_ms": 1.5,
        },
        ["secret"],
    )
    assert cleaned["api_key"] == "[redacted]"
    assert "secret" not in cleaned["note"]
    assert "postgresql://" not in cleaned["note"]
    assert cleaned["latency_ms"] == 1.5


def _scenario_rows() -> list[dict]:
    rows = [{"id": f"S{index}", "status": "PASS", "category": "synthetic"} for index in range(42)]
    rows.append({"id": "APR-CONCURRENT", "status": "PASS", "category": "approval"})
    rows.append({"id": "REP-CONCURRENT", "status": "PASS", "category": "replay"})
    return rows


def _allow_report(database: str, fingerprint: str) -> dict:
    workloads = []
    for concurrency in (1, 2, 8):
        workloads.append(
            {
                "id": "protected_execution_allow_payment",
                "concurrency": concurrency,
                "policy_effect": "ALLOW",
                "approval_required": False,
                "status": "passed",
                "latency_ms": {"median": 5.0 + concurrency},
                "successful_operations_per_second": 100,
                "failed": 0,
                "inconclusive": 0,
            }
        )
    return {
        "schema_version": "performance-1",
        "suite": "performance_supplemental",
        "run_id": f"allow-{database}",
        "generated_at": "2026-12-02T09:00:00Z",
        "source_fingerprint": fingerprint,
        "environment": {"database": database},
        "workloads": workloads,
    }


def test_allow_payment_is_distinct_and_history_is_retained() -> None:
    from benchmark.history import historical_failure_summary

    summary = historical_failure_summary()
    assert summary["combined"] == {
        "attempted": 300,
        "successful": 46,
        "http_500": 4,
        "http_503": 250,
        "unsuccessful_requests": 254,
    }
    assert summary["later_success_does_not_invalidate_these_runs"] is True
    assert "protected_execution_allow_payment" != "protected_execution_approved_payment"


def test_multi_run_keeps_separate_fingerprints_and_failures(monkeypatch) -> None:
    from benchmark.final_report import AssembleError, _multi_run, _require_multi_run
    from benchmark.snapshot import build_snapshot, hackathon_summary

    security = {
        "schema_version": "2",
        "suite": "combined",
        "run_id": "security-new",
        "generated_at": "2026-12-02T10:00:00Z",
        "source_fingerprint": "current-fingerprint",
        "implementation_version": "17F.1",
        "counts": {"planned": 44, "passed": 44, "failed": 0, "inconclusive": 0, "deferred": 0},
        "scenarios": _scenario_rows(),
        "metrics": {},
        "trial_metrics": {},
        "limitations": [],
    }
    sqlite_perf = {
        "schema_version": "performance-1",
        "suite": "performance",
        "run_id": "8d99cb96-ae9a-4c20-8893-9f5b70d716bc",
        "generated_at": "2026-12-02T08:00:00Z",
        "source_fingerprint": "official-fingerprint",
        "environment": {"database": "sqlite"},
        "workloads": [
            {"id": "direct_payments_charge", "concurrency": level, "latency_ms": {"median": 0.002}, "tool": "payments/charge"}
            for level in (1, 2, 8)
        ],
        "overhead": [{"tool": "payments/charge", "concurrency": 1, "absolute_ms": 4.6, "relative_percent": 999999}],
        "limitations": [],
    }
    postgres_perf = {
        **sqlite_perf,
        "run_id": "6c8ccad3-a1db-48b3-931f-87456729ffe0",
        "environment": {"database": "postgresql"},
    }
    sqlite_allow = _allow_report("sqlite", "current-fingerprint")
    postgres_allow = _allow_report("postgresql", "current-fingerprint")
    monkeypatch.setattr("benchmark.final_report._production_paths_changed", lambda: False)
    _require_multi_run(security, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow)
    monkeypatch.setattr("benchmark.final_report._production_paths_changed", lambda: True)
    with pytest.raises(AssembleError, match="production_tree_changed"):
        _require_multi_run(security, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow)
    monkeypatch.setattr("benchmark.final_report._production_paths_changed", lambda: False)
    report = _multi_run(security, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow)
    assert report["assembly"] == "multi_run"
    assert report["provenance"]["official_performance_fingerprint"] == "official-fingerprint"
    assert report["provenance"]["current_fingerprint"] == "current-fingerprint"
    assert report["component_runs"]["sqlite_performance"] == "8d99cb96-ae9a-4c20-8893-9f5b70d716bc"
    assert report["historical_performance_failures"]["combined"]["unsuccessful_requests"] == 254
    overhead = report["performance"]["sqlite"]["supplemental_allow_payment"]["allow_payment_overhead"]
    assert overhead[0]["comparison_basis"] == "cross_run"
    assert overhead[0]["policy_effect"] == "ALLOW"
    assert overhead[0]["absolute_ms"] == pytest.approx(6.0 - 0.002)
    snapshot = build_snapshot(report)
    assert snapshot["historical_performance_failures"]["combined"]["http_503"] == 250
    assert snapshot["performance"]["sqlite"]["supplemental_allow_payment"][0]["id"] == "protected_execution_allow_payment"
    text = hackathon_summary(report)
    assert "999999" not in text
    assert "absolute median overhead" in text
    assert "HTTP 503" in text
    assert "postgresql://" not in text
    relabeled = {**security, "source_fingerprint": "official-fingerprint"}
    with pytest.raises(AssembleError):
        _require_multi_run(relabeled, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow)
