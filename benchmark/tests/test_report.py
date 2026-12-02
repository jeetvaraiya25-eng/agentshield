"""Report rendering and secret redaction."""

import json
from pathlib import Path

from benchmark.report import compare_runs, redact, render_markdown, write_reports


def _report() -> dict:
    return {
        "schema_version": "1",
        "run_id": "example-run",
        "generated_at": "2026-12-02T00:00:00Z",
        "git": {"commit": "abc", "dirty": False},
        "implementation_version": "17B.1",
        "source_fingerprint": "abc",
        "runtime": {"python": "3", "operating_system": "Darwin", "os_release": "25", "architecture": "arm64"},
        "environment": {"database": "sqlite", "transport": "in-process ASGI", "gemini_disabled": True, "checks": {}},
        "counts": {
            "planned": 2,
            "sequential": 1,
            "passed": 1,
            "failed": 0,
            "inconclusive": 0,
            "deferred": 1,
        },
        "scenarios": [
            {
                "id": "EXE-ALLOW-EMAIL",
                "category": "authorized_execution",
                "security_property": "One simulated send.",
                "setup": "api",
                "status": "PASS",
                "notes": "",
                "expected": {"http": 200, "invocations": 1},
                "actual": {"http": 200, "result": {"outcome": "sent"}},
                "simulator": {
                    "setup_attempts": 0,
                    "setup_successes": 0,
                    "measured_attempts": 1,
                    "measured_successes": 1,
                },
                "unexpected_response_fields": [],
                "result_field_difference": [],
                "failure_category": None,
                "detail": None,
            },
            {
                "id": "APR-CONCURRENT",
                "category": "approval",
                "security_property": "Deferred.",
                "setup": "api",
                "status": "DEFERRED",
                "notes": "Phase 17C",
                "expected": {"deferred": True},
                "actual": None,
                "simulator": {},
                "unexpected_response_fields": [],
                "result_field_difference": [],
                "failure_category": None,
                "detail": None,
            },
        ],
        "metrics": {
            "authorized_execution_success": {
                "definition": "Passing legitimate executions.",
                "numerator": 1,
                "denominator": 1,
                "percentage": 100.0,
                "passed": 1,
                "failed": 0,
                "inconclusive": 0,
                "deferred": 0,
                "coverage": "Every planned member of this metric was evaluable.",
            }
        },
        "unexpected_unauthorized_simulator_invocations": {"count": 0, "scenarios": []},
        "failed": [],
        "inconclusive": [],
        "deferred": ["APR-CONCURRENT"],
        "cleanup": {"database_removed": True, "probe_restored": True, "blocked_name_resolutions": 0},
        "limitations": ["SQLite sequential execution is not PostgreSQL concurrency verification."],
    }


def test_json_and_markdown_use_the_same_counts(tmp_path: Path) -> None:
    report = _report()
    json_path, markdown_path = write_reports(report, tmp_path, ["benchmark-password"])
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    text = markdown_path.read_text(encoding="utf-8")
    assert loaded["counts"]["passed"] == 1
    assert "Passed: 1" in text
    assert "Deferred: 1" in text
    assert "authorized_execution_success" in text
    assert loaded["scenarios"][0]["status"] == "PASS"


def test_reports_do_not_keep_secrets(tmp_path: Path) -> None:
    report = _report()
    report["scenarios"][0]["actual"] = {
        "api_key": "ash_agent_abcdef12345678.secretvalue",
        "note": "Bearer secret-token",
        "password": "benchmark-password",
        "database_url": "sqlite+pysqlite:////tmp/private.db",
    }
    cleaned = redact(report, ["benchmark-password"])
    encoded = json.dumps(cleaned)
    assert "ash_agent_" not in encoded
    assert "secretvalue" not in encoded
    assert "Bearer " not in encoded
    assert "benchmark-password" not in encoded
    assert "sqlite+" not in encoded
    report["scenarios"][0]["notes"] = "postgresql+psycopg://agentshield:secret-password@127.0.0.1:5433/agentshield_test ash_user_example.token"
    cleaned = redact(report, ["secret-password"])
    encoded = json.dumps(cleaned)
    assert "secret-password" not in encoded
    assert "postgresql+psycopg://" not in encoded
    assert "ash_user_" not in encoded
    text = render_markdown(cleaned)
    assert "secretvalue" not in text
    assert "benchmark-password" not in text


def test_reproducibility_ignores_run_identity() -> None:
    first = _report()
    second = _report()
    second["run_id"] = "other-run"
    second["generated_at"] = "2026-12-02T01:00:00Z"
    assert compare_runs(first, second)["equivalent_security_outcomes"] is True
    second["scenarios"][0]["status"] = "FAIL"
    compared = compare_runs(first, second)
    assert compared["equivalent_security_outcomes"] is False
    assert compared["status_changes"][0]["id"] == "EXE-ALLOW-EMAIL"
