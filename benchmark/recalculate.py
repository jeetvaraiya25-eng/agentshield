"""Recalculate combined metrics from stored observations.

The registry fingerprint on the source reports is copied forward. It is not
replaced with the hash of this metrics code.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from benchmark.combine import _cleanup, _component, _counts
from benchmark.metrics import calculate, unexpected_unauthorized
from benchmark.report import LIMITATIONS, SCHEMA_VERSION, write_reports
from benchmark.runner import _fingerprint, _git
from benchmark.scenarios import SCENARIOS


class RecalculateError(RuntimeError):
    """Raised when stored observations cannot take a corrected metric calculation."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def corrected_report(sqlite_report: dict[str, Any], postgres_report: dict[str, Any]) -> dict[str, Any]:
    """Return one combined report with corrected metrics and the original observations."""
    _compatible(sqlite_report, postgres_report)
    postgres_rows = {row["id"]: row for row in postgres_report["scenarios"]}
    merged = []
    for row in sqlite_report["scenarios"]:
        merged.append(postgres_rows[row["id"]] if row["id"] in postgres_rows else row)
    _observations_match_registry(merged)
    root = Path(__file__).resolve().parents[1]
    return {
        "schema_version": SCHEMA_VERSION,
        "suite": "combined",
        "run_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": _git(root),
        "implementation_version": sqlite_report["implementation_version"],
        "source_fingerprint": sqlite_report["source_fingerprint"],
        "metrics_code_fingerprint": _fingerprint(),
        "metrics_recalculation": {
            "registry_fingerprint_unchanged": True,
            "sqlite_run_id": sqlite_report.get("run_id"),
            "postgresql_run_id": postgres_report.get("run_id"),
            "reason": "Corrected false-rate denominators and approval-refusal membership.",
        },
        "component_runs": {
            "sqlite_sequential": _component(sqlite_report),
            "postgresql_concurrency": _component(postgres_report),
        },
        "environment": sqlite_report.get("environment"),
        "counts": _counts(merged, postgres_report),
        "scenarios": merged,
        "metrics": calculate(merged),
        "metrics_scope": "recalculated_from_stored_observations",
        "trial_metrics": postgres_report.get("trial_metrics"),
        "unexpected_unauthorized_simulator_invocations": unexpected_unauthorized(merged),
        "failed": [row for row in merged if row["status"] == "FAIL"],
        "inconclusive": [row for row in merged if row["status"] == "INCONCLUSIVE"],
        "deferred": [row["id"] for row in merged if row["status"] == "DEFERRED"],
        "cleanup": _cleanup(sqlite_report, postgres_report),
        "limitations": LIMITATIONS,
    }


def write_corrected(sqlite_path: Path, postgres_path: Path, output: Path) -> tuple[Path, Path]:
    """Write a new report. The source files are only read."""
    sqlite_report = json.loads(sqlite_path.read_text(encoding="utf-8"))
    postgres_report = json.loads(postgres_path.read_text(encoding="utf-8"))
    report = corrected_report(sqlite_report, postgres_report)
    return write_reports(report, output, [])


def _compatible(sqlite_report: dict[str, Any], postgres_report: dict[str, Any]) -> None:
    if sqlite_report.get("suite") != "sqlite_sequential" or postgres_report.get("suite") != "postgresql_concurrency":
        raise RecalculateError("suite_mismatch")
    if sqlite_report.get("schema_version") != SCHEMA_VERSION or postgres_report.get("schema_version") != SCHEMA_VERSION:
        raise RecalculateError("schema_mismatch")
    if sqlite_report.get("source_fingerprint") != postgres_report.get("source_fingerprint"):
        raise RecalculateError("fingerprint_mismatch")
    if sqlite_report.get("implementation_version") != postgres_report.get("implementation_version"):
        raise RecalculateError("version_mismatch")
    if sqlite_report.get("git", {}).get("commit") != postgres_report.get("git", {}).get("commit"):
        raise RecalculateError("commit_mismatch")
    sqlite_ids = [row.get("id") for row in sqlite_report.get("scenarios", [])]
    if sqlite_ids != [scenario.id for scenario in SCENARIOS]:
        raise RecalculateError("scenario_registry_mismatch")
    expected = [scenario.id for scenario in SCENARIOS if scenario.postgres_only]
    postgres_ids = [row.get("id") for row in postgres_report.get("scenarios", [])]
    if postgres_ids != expected:
        raise RecalculateError("concurrency_registry_mismatch")


def _observations_match_registry(rows: list[dict[str, Any]]) -> None:
    """Refuse stored expectations that no longer match the scenario registry."""
    by_id = {scenario.id: scenario for scenario in SCENARIOS}
    for row in rows:
        scenario = by_id[row["id"]]
        if scenario.postgres_only:
            if (row.get("expected") or {}).get("trials") != 30:
                raise RecalculateError("observation_registry_mismatch")
            continue
        if scenario.deferred and row.get("status") == "DEFERRED":
            continue
        expected = row.get("expected") or {}
        if expected.get("deferred") is True:
            raise RecalculateError("deferred_observation_retained")
        checks = (
            ("decision", scenario.expected_decision),
            ("http", scenario.expected_http),
            ("detail", scenario.expected_detail),
            ("execution", scenario.expected_execution),
            ("invocations", scenario.expected_invocations),
        )
        for key, declared in checks:
            if declared is None and key not in {"invocations"}:
                continue
            if key not in expected and declared is None:
                continue
            if expected.get(key) != declared:
                raise RecalculateError("observation_registry_mismatch")
