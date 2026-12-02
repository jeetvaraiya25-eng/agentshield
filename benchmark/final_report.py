"""Assemble one final report from a security report and two performance reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmark.fixtures import PASSWORD, SECRETS
from benchmark.report import write_reports


FINAL_SCHEMA = "3"


class AssembleError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def assemble(security: dict[str, Any], sqlite_perf: dict[str, Any], postgres_perf: dict[str, Any], output: str) -> int:
    """Write the final report. Return 1 when the inputs disagree or a security scenario did not pass."""
    _require_compatible(security, sqlite_perf, postgres_perf)
    report = _final(security, sqlite_perf, postgres_perf)
    root = Path(__file__).resolve().parents[1]
    output_dir = Path(output)
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    json_path, markdown_path = write_reports(report, output_dir, [*SECRETS, PASSWORD])
    print(f"run_id={report['run_id']}")
    print(f"json={json_path}")
    print(f"markdown={markdown_path}")
    failed = report["security_summary"]["failed"] or report["security_summary"]["inconclusive"]
    return 1 if failed else 0


def _require_compatible(security: dict[str, Any], sqlite_perf: dict[str, Any], postgres_perf: dict[str, Any]) -> None:
    if security.get("schema_version") != "2" or security.get("suite") != "combined":
        raise AssembleError("security_report_incompatible")
    for report, database in ((sqlite_perf, "sqlite"), (postgres_perf, "postgresql")):
        if report.get("schema_version") != "performance-1" or report.get("suite") != "performance":
            raise AssembleError("performance_report_incompatible")
        if (report.get("environment") or {}).get("database") != database:
            raise AssembleError("performance_database_mismatch")
    fingerprints = {
        security.get("source_fingerprint"),
        sqlite_perf.get("source_fingerprint"),
        postgres_perf.get("source_fingerprint"),
    }
    versions = {
        security.get("implementation_version"),
        sqlite_perf.get("implementation_version"),
        postgres_perf.get("implementation_version"),
    }
    if len(fingerprints) != 1 or None in fingerprints or len(versions) != 1 or None in versions:
        raise AssembleError("source_provenance_mismatch")
    identifiers = [row.get("id") for row in security.get("scenarios", [])]
    if len(identifiers) != 44 or len(set(identifiers)) != 44:
        raise AssembleError("scenario_count_mismatch")
    if "APR-CONCURRENT" not in identifiers or "REP-CONCURRENT" not in identifiers:
        raise AssembleError("concurrency_scenarios_missing")


def _final(security: dict[str, Any], sqlite_perf: dict[str, Any], postgres_perf: dict[str, Any]) -> dict[str, Any]:
    from datetime import datetime, timezone
    import uuid

    counts = security.get("counts") or {}
    return {
        "schema_version": FINAL_SCHEMA,
        "suite": "final",
        "run_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_fingerprint": security.get("source_fingerprint"),
        "implementation_version": security.get("implementation_version"),
        "git": security.get("git"),
        "component_runs": {
            "security": security.get("run_id"),
            "sqlite_performance": sqlite_perf.get("run_id"),
            "postgresql_performance": postgres_perf.get("run_id"),
        },
        "security_summary": {
            "planned": counts.get("planned"),
            "passed": counts.get("passed"),
            "failed": counts.get("failed"),
            "inconclusive": counts.get("inconclusive"),
            "deferred": counts.get("deferred"),
            "sequential_database": "sqlite",
            "concurrency_database": "postgresql",
        },
        "security_metrics": _metrics(security.get("metrics") or {}),
        "scenarios": security.get("scenarios") or [],
        "trial_metrics": security.get("trial_metrics") or {},
        "concurrency": security.get("concurrency") or security.get("trial_metrics") or {},
        "unexpected_unauthorized_simulator_invocations": security.get("unexpected_unauthorized_simulator_invocations"),
        "performance": {
            "sqlite": _performance_block(sqlite_perf),
            "postgresql": _performance_block(postgres_perf),
        },
        "cleanup": {
            "security": security.get("cleanup"),
            "sqlite_performance": sqlite_perf.get("cleanup"),
            "postgresql_performance": postgres_perf.get("cleanup"),
        },
        "limitations": _limitations(security, sqlite_perf, postgres_perf),
        "static_snapshot": False,
    }


def _metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    rendered = {}
    for name, metric in metrics.items():
        rendered[name] = {
            "numerator": metric.get("numerator"),
            "denominator": metric.get("denominator"),
            "percentage": metric.get("percentage"),
            "direction": "lower-is-better" if name == "duplicate_execution_violation" else "higher-is-better",
            "definition": metric.get("definition"),
        }
    return rendered


def _performance_block(report: dict[str, Any]) -> dict[str, Any]:
    workloads = []
    for workload in report.get("workloads") or []:
        if workload.get("id") == "performance_run":
            workloads.append(workload)
            continue
        copied = {key: value for key, value in workload.items() if key not in {"samples_ms", "sample_classifications"}}
        workloads.append(copied)
    return {
        "run_id": report.get("run_id"),
        "generated_at": report.get("generated_at"),
        "environment": report.get("environment"),
        "metadata": report.get("metadata"),
        "workloads": workloads,
        "overhead": report.get("overhead") or [],
    }


def _limitations(security: dict[str, Any], sqlite_perf: dict[str, Any], postgres_perf: dict[str, Any]) -> list[str]:
    seen = []
    for report in (security, sqlite_perf, postgres_perf):
        for item in report.get("limitations") or []:
            if item not in seen:
                seen.append(item)
    seen.append("The final report keeps SQLite and PostgreSQL performance separate. It does not average them.")
    seen.append("Sequential security scenarios were measured on SQLite. Concurrency security scenarios were measured on local PostgreSQL.")
    return seen


def load_report(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


OFFICIAL_SQLITE_PERFORMANCE_RUN = "8d99cb96-ae9a-4c20-8893-9f5b70d716bc"
OFFICIAL_POSTGRES_PERFORMANCE_RUN = "6c8ccad3-a1db-48b3-931f-87456729ffe0"


def assemble_multi_run(
    security: dict[str, Any],
    sqlite_perf: dict[str, Any],
    postgres_perf: dict[str, Any],
    sqlite_allow: dict[str, Any],
    postgres_allow: dict[str, Any],
    output: str,
) -> int:
    """Combine historical official measurements with the later ALLOW-payment component.

    The components keep their own run identifiers, fingerprints, and timestamps.
    """
    _require_multi_run(security, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow)
    report = _multi_run(security, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow)
    root = Path(__file__).resolve().parents[1]
    output_dir = Path(output)
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    json_path, markdown_path = write_reports(report, output_dir, [*SECRETS, PASSWORD])
    print(f"run_id={report['run_id']}")
    print(f"json={json_path}")
    print(f"markdown={markdown_path}")
    failed = report["security_summary"]["failed"] or report["security_summary"]["inconclusive"]
    supplemental_failed = any(
        workload.get("status") in {"failed", "inconclusive"}
        for block in report["performance"].values()
        for workload in (block.get("supplemental_allow_payment") or {}).get("workloads") or []
    )
    return 1 if failed or supplemental_failed else 0


def _require_multi_run(security, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow) -> None:
    if security.get("schema_version") != "2" or security.get("suite") != "combined":
        raise AssembleError("security_report_incompatible")
    identifiers = [row.get("id") for row in security.get("scenarios", [])]
    if len(identifiers) != 44 or len(set(identifiers)) != 44:
        raise AssembleError("scenario_count_mismatch")
    if sqlite_perf.get("run_id") != OFFICIAL_SQLITE_PERFORMANCE_RUN:
        raise AssembleError("official_sqlite_run_mismatch")
    if postgres_perf.get("run_id") != OFFICIAL_POSTGRES_PERFORMANCE_RUN:
        raise AssembleError("official_postgresql_run_mismatch")
    if sqlite_perf.get("source_fingerprint") != postgres_perf.get("source_fingerprint"):
        raise AssembleError("official_performance_fingerprint_mismatch")
    if security.get("source_fingerprint") == sqlite_perf.get("source_fingerprint"):
        raise AssembleError("official_measurements_were_relabeled")
    if security.get("source_fingerprint") != sqlite_allow.get("source_fingerprint"):
        raise AssembleError("security_supplemental_fingerprint_mismatch")
    if security.get("source_fingerprint") != postgres_allow.get("source_fingerprint"):
        raise AssembleError("security_supplemental_fingerprint_mismatch")
    _require_allow_component(sqlite_allow, "sqlite")
    _require_allow_component(postgres_allow, "postgresql")
    if _production_paths_changed():
        raise AssembleError("production_tree_changed")


def _require_allow_component(report: dict[str, Any], database: str) -> None:
    if report.get("schema_version") != "performance-1" or report.get("suite") != "performance_supplemental":
        raise AssembleError("supplemental_report_incompatible")
    if (report.get("environment") or {}).get("database") != database:
        raise AssembleError("supplemental_database_mismatch")
    workloads = report.get("workloads") or []
    levels = {workload.get("concurrency") for workload in workloads}
    identifiers = {workload.get("id") for workload in workloads}
    if identifiers != {"protected_execution_allow_payment"} or levels != {1, 2, 8}:
        raise AssembleError("supplemental_workload_mismatch")
    for workload in workloads:
        if workload.get("policy_effect") != "ALLOW" or workload.get("approval_required") is not False:
            raise AssembleError("allow_payment_definition_mismatch")


def _production_paths_changed() -> bool:
    import subprocess

    root = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        ["git", "diff", "--name-only", "HEAD", "--", "backend/app", "sdk/src", "frontend"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    return bool(completed.stdout.strip())


def _multi_run(security, sqlite_perf, postgres_perf, sqlite_allow, postgres_allow) -> dict[str, Any]:
    from datetime import datetime, timezone
    import uuid

    from benchmark.history import historical_failure_summary
    from benchmark.stats import overhead

    counts = security.get("counts") or {}
    return {
        "schema_version": FINAL_SCHEMA,
        "suite": "final_multi_run",
        "assembly": "multi_run",
        "run_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "implementation_version": security.get("implementation_version"),
        "provenance": {
            "official_performance_fingerprint": sqlite_perf.get("source_fingerprint"),
            "official_performance_generated_at": {
                "sqlite": sqlite_perf.get("generated_at"),
                "postgresql": postgres_perf.get("generated_at"),
            },
            "current_fingerprint": security.get("source_fingerprint"),
            "security_generated_at": security.get("generated_at"),
            "supplemental_generated_at": {
                "sqlite": sqlite_allow.get("generated_at"),
                "postgresql": postgres_allow.get("generated_at"),
            },
            "production_paths_differ_from_head": False,
            "single_run": False,
        },
        "git": security.get("git"),
        "component_runs": {
            "security": security.get("run_id"),
            "sqlite_performance": sqlite_perf.get("run_id"),
            "postgresql_performance": postgres_perf.get("run_id"),
            "sqlite_allow_payment": sqlite_allow.get("run_id"),
            "postgresql_allow_payment": postgres_allow.get("run_id"),
        },
        "security_summary": {
            "planned": counts.get("planned"),
            "passed": counts.get("passed"),
            "failed": counts.get("failed"),
            "inconclusive": counts.get("inconclusive"),
            "deferred": counts.get("deferred"),
            "sequential_database": "sqlite",
            "concurrency_database": "postgresql",
        },
        "security_metrics": _metrics(security.get("metrics") or {}),
        "scenarios": security.get("scenarios") or [],
        "trial_metrics": security.get("trial_metrics") or {},
        "concurrency": security.get("trial_metrics") or {},
        "unexpected_unauthorized_simulator_invocations": security.get("unexpected_unauthorized_simulator_invocations"),
        "performance": {
            "sqlite": _official_plus_supplemental(sqlite_perf, sqlite_allow, overhead),
            "postgresql": _official_plus_supplemental(postgres_perf, postgres_allow, overhead),
        },
        "historical_performance_failures": historical_failure_summary(),
        "cleanup": {
            "security": security.get("cleanup"),
            "sqlite_performance": sqlite_perf.get("cleanup"),
            "postgresql_performance": postgres_perf.get("cleanup"),
            "sqlite_allow_payment": sqlite_allow.get("cleanup"),
            "postgresql_allow_payment": postgres_allow.get("cleanup"),
        },
        "limitations": _multi_run_limitations(security, sqlite_perf, postgres_perf),
        "static_snapshot": False,
    }


def _official_plus_supplemental(official: dict[str, Any], supplemental: dict[str, Any], overhead) -> dict[str, Any]:
    block = _performance_block(official)
    block["source_fingerprint"] = official.get("source_fingerprint")
    block["role"] = "official_historical_performance"
    for row in block.get("overhead") or []:
        row["relative_overhead_interpretability"] = "limited_because_direct_median_is_a_few_microseconds"
        row["policy_engine_cost_isolated"] = False
    supplemental_block = _performance_block(supplemental)
    supplemental_block["source_fingerprint"] = supplemental.get("source_fingerprint")
    supplemental_block["role"] = "supplemental_allow_payment"
    supplemental_block["allow_payment_overhead"] = _allow_overhead(official, supplemental, overhead)
    block["supplemental_allow_payment"] = supplemental_block
    return block


def _allow_overhead(official: dict[str, Any], supplemental: dict[str, Any], overhead) -> list[dict[str, Any]]:
    rows = []
    for concurrency in (1, 2, 8):
        direct = _workload(official, "direct_payments_charge", concurrency)
        protected = _workload(supplemental, "protected_execution_allow_payment", concurrency)
        if direct is None or protected is None:
            continue
        compared = overhead((protected.get("latency_ms") or {}).get("median"), (direct.get("latency_ms") or {}).get("median"))
        rows.append(
            {
                "tool": "payments/charge",
                "protected_workload": "protected_execution_allow_payment",
                "direct_workload": "direct_payments_charge",
                "policy_effect": "ALLOW",
                "concurrency": concurrency,
                "comparison_basis": "cross_run",
                "direct_component_run": official.get("run_id"),
                "protected_component_run": supplemental.get("run_id"),
                "direct_generated_at": official.get("generated_at"),
                "protected_generated_at": supplemental.get("generated_at"),
                "relative_overhead_interpretability": "limited_because_direct_median_is_a_few_microseconds",
                "policy_engine_cost_isolated": False,
                "direct_median_ms": (direct.get("latency_ms") or {}).get("median"),
                "protected_median_ms": (protected.get("latency_ms") or {}).get("median"),
                **compared,
            }
        )
    return rows


def _workload(report: dict[str, Any], workload_id: str, concurrency: int) -> dict[str, Any] | None:
    for workload in report.get("workloads") or []:
        if workload.get("id") == workload_id and workload.get("concurrency") == concurrency:
            return workload
    return None


def _multi_run_limitations(*reports: dict[str, Any]) -> list[str]:
    seen: list[str] = []
    for report in reports:
        for item in report.get("limitations") or []:
            if item not in seen:
                seen.append(item)
    seen.extend(
        [
            "This is a multi-run assembly. Official performance measurements and the later ALLOW-payment measurements do not share one source fingerprint.",
            "Ordinary ALLOW payment execution is separate from approved-payment execution.",
            "Absolute overhead in milliseconds is the overhead figure to quote. Relative percentages against a few-microsecond simulator are retained in the machine-readable data and are not a headline.",
            "Three historical PostgreSQL approved-payment concurrency-2 attempts failed. A later pass does not erase them. Their root cause is unknown.",
            "HTTP 503 responses in those attempts are unsuccessful requests. The harness classification inconclusive does not make them successful.",
            "Intermittent PostgreSQL performance reliability remains a Milestone 18 hardening issue.",
        ]
    )
    return seen
