"""Combine one SQLite sequential report with one PostgreSQL concurrency report."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from benchmark import IMPLEMENTATION_VERSION
from benchmark.classification import process_exit
from benchmark.metrics import calculate, unexpected_unauthorized
from benchmark.report import LIMITATIONS, SCHEMA_VERSION, write_reports
from benchmark.runner import _fingerprint, _git
from benchmark.scenarios import SCENARIOS


class CombineError(RuntimeError):
    """Raised when two reports cannot be combined."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def combine(sqlite_report: dict[str, Any], postgres_report: dict[str, Any], output: str) -> int:
    """Write one combined report from two compatible result objects."""
    _compatible(sqlite_report, postgres_report)
    postgres_rows = {row["id"]: row for row in postgres_report["scenarios"]}
    merged = []
    for row in sqlite_report["scenarios"]:
        if row["id"] in postgres_rows:
            merged.append(postgres_rows[row["id"]])
        else:
            merged.append(row)
    root = Path(__file__).resolve().parents[1]
    output_dir = Path(output)
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    cleanup = _cleanup(sqlite_report, postgres_report)
    report = {
        "schema_version": SCHEMA_VERSION,
        "suite": "combined",
        "run_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": _git(root),
        "implementation_version": IMPLEMENTATION_VERSION,
        "source_fingerprint": sqlite_report["source_fingerprint"],
        "runtime": sqlite_report["runtime"],
        "component_runs": {
            "sqlite_sequential": _component(sqlite_report),
            "postgresql_concurrency": _component(postgres_report),
        },
        "environment": {
            "sequential_database": "sqlite",
            "concurrency_database": "postgresql",
            "concurrency_database_name": "agentshield_test",
            "concurrency_host": "127.0.0.1",
            "concurrency_port": 5433,
            "transport": "in-process ASGI",
            "combined_suite_is_not_fully_postgresql": True,
            "gemini_disabled": bool((sqlite_report.get("environment") or {}).get("gemini_disabled")),
        },
        "counts": _counts(merged, postgres_report),
        "scenarios": merged,
        "metrics": calculate(merged),
        "metrics_scope": "combined_scenario_metrics",
        "trial_metrics": postgres_report.get("trial_metrics"),
        "unexpected_unauthorized_simulator_invocations": unexpected_unauthorized(merged),
        "failed": [row for row in merged if row["status"] == "FAIL"],
        "inconclusive": [row for row in merged if row["status"] == "INCONCLUSIVE"],
        "deferred": [row["id"] for row in merged if row["status"] == "DEFERRED"],
        "cleanup": cleanup,
        "limitations": LIMITATIONS,
    }
    json_path, markdown_path = write_reports(report, output_dir, [])
    print(f"run_id={report['run_id']}")
    counts = report["counts"]
    print(
        f"passed={counts['passed']} failed={counts['failed']} "
        f"inconclusive={counts['inconclusive']} deferred={counts['deferred']}"
    )
    print(f"json={json_path}")
    print(f"markdown={markdown_path}")
    return process_exit(merged, cleanup)


def _compatible(sqlite_report: dict[str, Any], postgres_report: dict[str, Any]) -> None:
    if sqlite_report.get("schema_version") != SCHEMA_VERSION or postgres_report.get("schema_version") != SCHEMA_VERSION:
        raise CombineError("schema_mismatch")
    if sqlite_report.get("suite") != "sqlite_sequential" or postgres_report.get("suite") != "postgresql_concurrency":
        raise CombineError("suite_mismatch")
    if sqlite_report.get("source_fingerprint") != postgres_report.get("source_fingerprint"):
        raise CombineError("fingerprint_mismatch")
    if sqlite_report.get("source_fingerprint") != _fingerprint():
        raise CombineError("fingerprint_mismatch")
    if sqlite_report.get("implementation_version") != IMPLEMENTATION_VERSION:
        raise CombineError("version_mismatch")
    if postgres_report.get("implementation_version") != IMPLEMENTATION_VERSION:
        raise CombineError("version_mismatch")
    sqlite_ids = [row.get("id") for row in sqlite_report.get("scenarios", [])]
    if sqlite_ids != [scenario.id for scenario in SCENARIOS]:
        raise CombineError("scenario_registry_mismatch")
    expected = [scenario.id for scenario in SCENARIOS if scenario.postgres_only]
    postgres_ids = [row.get("id") for row in postgres_report.get("scenarios", [])]
    if postgres_ids != expected:
        raise CombineError("concurrency_registry_mismatch")
    if sqlite_report.get("git", {}).get("commit") != postgres_report.get("git", {}).get("commit"):
        raise CombineError("commit_mismatch")


def _component(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": report.get("run_id"),
        "generated_at": report.get("generated_at"),
        "source_fingerprint": report.get("source_fingerprint"),
        "suite": report.get("suite"),
        "database": (report.get("environment") or {}).get("database"),
    }


def _cleanup(sqlite_report: dict[str, Any], postgres_report: dict[str, Any]) -> dict[str, Any]:
    sqlite_cleanup = sqlite_report.get("cleanup") or {}
    postgres_cleanup = postgres_report.get("cleanup") or {}
    names = int(sqlite_cleanup.get("blocked_name_resolutions") or 0) + int(
        postgres_cleanup.get("blocked_name_resolutions") or 0
    )
    sockets = int(sqlite_cleanup.get("blocked_socket_connections") or 0) + int(
        postgres_cleanup.get("blocked_socket_connections") or 0
    )
    sqlite_removed = bool(sqlite_cleanup.get("database_removed"))
    postgres_empty = bool(postgres_cleanup.get("tables_empty_after"))
    probe_restored = bool(sqlite_cleanup.get("probe_restored")) and bool(postgres_cleanup.get("probe_restored"))
    return {
        "database_removed": sqlite_removed and postgres_empty,
        "sqlite_database_removed": sqlite_removed,
        "postgres_tables_empty_before": postgres_cleanup.get("tables_empty_before"),
        "postgres_tables_empty_after": postgres_empty,
        "postgres_schema_preserved": postgres_cleanup.get("schema_preserved"),
        "probe_restored": probe_restored,
        "blocked_name_resolutions": names,
        "blocked_socket_connections": sockets,
    }


def _counts(results: list[dict[str, Any]], postgres_report: dict[str, Any]) -> dict[str, Any]:
    postgres_counts = postgres_report.get("counts") or {}
    concurrency_ids = {scenario.id for scenario in SCENARIOS if scenario.postgres_only}
    return {
        "planned": len(results),
        "sequential": sum(1 for row in results if row["id"] not in concurrency_ids),
        "passed": sum(1 for row in results if row["status"] == "PASS"),
        "failed": sum(1 for row in results if row["status"] == "FAIL"),
        "inconclusive": sum(1 for row in results if row["status"] == "INCONCLUSIVE"),
        "deferred": sum(1 for row in results if row["status"] == "DEFERRED"),
        "concurrency_scenarios": len(concurrency_ids),
        "concurrency_trials_planned": postgres_counts.get("concurrency_trials_planned", 0),
        "concurrency_trials_attempted": postgres_counts.get("concurrency_trials_attempted", 0),
        "concurrency_trials_completed": postgres_counts.get("concurrency_trials_completed", 0),
        "concurrency_trials_passed": postgres_counts.get("concurrency_trials_passed", 0),
        "concurrency_trials_failed": postgres_counts.get("concurrency_trials_failed", 0),
        "concurrency_trials_inconclusive": postgres_counts.get("concurrency_trials_inconclusive", 0),
    }
