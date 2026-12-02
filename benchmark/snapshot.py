"""Static frontend snapshot and judge summary. These are not live measurements."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


FRONTEND_SCHEMA = "frontend-1"

DISPLAY = {
    "PASS": "Show the scenario as passed.",
    "FAIL": "Show the scenario as failed.",
    "INCONCLUSIVE": "Show the scenario as inconclusive. Do not treat it as a pass or as zero.",
    "DEFERRED": "Show the scenario as deferred. Exclude it from the percentage.",
    "unavailable": "Show the value as unavailable. Do not draw it as zero.",
    "zero_denominator": "Show the denominator as zero and the percentage as unavailable.",
    "zero_violation_rate": "A zero duplicate-execution violation count is a desirable result, not a failed metric.",
    "missing_performance": "Show a missing performance workload as unavailable, not as zero.",
    "databases": "Keep SQLite and PostgreSQL measurements in separate groups. Do not average them.",
    "historical_performance_failures": (
        "Show these apart from the security metric cards. A later passing performance run does not erase them. "
        "HTTP 503 is an unsuccessful request even when the harness classified it as inconclusive."
    ),
    "relative_overhead": (
        "Do not headline a relative overhead percentage. Quote absolute overhead in milliseconds. "
        "The direct simulator median is only a few microseconds."
    ),
    "allow_versus_approved_payment": "Ordinary ALLOW payment execution and approved-payment execution are different workloads.",
}


def build_snapshot(final: dict[str, Any]) -> dict[str, Any]:
    """Reduce a final report to the frontend contract. Raw samples are omitted."""
    if final.get("schema_version") != "3" or final.get("suite") not in {"final", "final_multi_run"}:
        raise ValueError("final_report_required")
    return {
        "schema_version": FRONTEND_SCHEMA,
        "static_snapshot": True,
        "live_monitoring": False,
        "benchmark_run_id": final.get("run_id"),
        "generated_at": final.get("generated_at"),
        "source_fingerprint": final.get("source_fingerprint"),
        "security_summary": final.get("security_summary"),
        "metrics": final.get("security_metrics"),
        "concurrency": _concurrency(final),
        "duplicate_execution_violations": (final.get("security_metrics") or {}).get("duplicate_execution_violation"),
        "scenarios": [
            {"id": row.get("id"), "status": row.get("status"), "category": row.get("category")}
            for row in final.get("scenarios") or []
        ],
        "performance": {
            database: {
                "official_workloads": _workloads(block),
                "supplemental_allow_payment": _workloads(block.get("supplemental_allow_payment") or {}),
            }
            for database, block in (final.get("performance") or {}).items()
        },
        "historical_performance_failures": final.get("historical_performance_failures"),
        "provenance": final.get("provenance"),
        "comparisons": _comparisons(final),
        "units": {"latency": "milliseconds", "throughput": "successful_operations_per_second"},
        "display": DISPLAY,
        "limitations": final.get("limitations") or [],
    }


def write_snapshot(final: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = build_snapshot(final)
    path.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def hackathon_summary(final: dict[str, Any]) -> str:
    """Write a short judge summary from measured fields. It does not invent numbers."""
    security = final.get("security_summary") or {}
    metrics = final.get("security_metrics") or {}
    lines = [
        "# AgentShield benchmark summary",
        "",
        "This is a static summary. It is not live monitoring, and it is not a claim that every possible attack is prevented.",
        "Official performance measurements and the later ordinary ALLOW payment measurements come from different runs.",
        "Three earlier PostgreSQL approved-payment attempts failed. Those failures remain part of the record.",
        "",
        "The tested email, file, payment, and database tools are harmless simulators. They do not send email, delete files, charge cards, or read an external database.",
        "",
        f"- Distinct security scenarios: {security.get('planned')}",
        f"- Passed: {security.get('passed')}",
        f"- Failed: {security.get('failed')}",
        f"- Inconclusive: {security.get('inconclusive')}",
        f"- Deferred: {security.get('deferred')}",
        "",
        "Security metrics show the numerator and the denominator. A percentage is omitted when the denominator is zero.",
        "",
    ]
    for name, metric in metrics.items():
        lines.append(
            f"- {name}: {metric.get('numerator')}/{metric.get('denominator')} "
            f"({_percent(metric.get('percentage'))}; {metric.get('direction')})"
        )
    lines.extend(["", "Concurrency security was measured on local PostgreSQL. Sequential security was measured on SQLite.", ""])
    lines.append(_concurrency_line(final))
    lines.extend(["", "## Local performance", ""])
    lines.append("Latency is in milliseconds. Throughput is successful measured operations per second of batch wall-clock time. SQLite and PostgreSQL are separate.")
    lines.append("")
    for database, block in (final.get("performance") or {}).items():
        lines.append(f"### {database}")
        lines.append("")
        for workload in block.get("workloads") or []:
            lines.append(_workload_line(workload))
        supplemental = (block.get("supplemental_allow_payment") or {}).get("workloads") or []
        if supplemental:
            lines.append("")
            lines.append("Supplemental ordinary ALLOW payment:")
            lines.append("")
            for workload in supplemental:
                lines.append(_workload_line(workload))
        lines.append("")
        for row in block.get("overhead") or []:
            if row.get("concurrency") != 1:
                continue
            lines.append(f"- {row.get('tool')} absolute median overhead {_num(row.get('absolute_ms'))} ms.")
        for row in (block.get("supplemental_allow_payment") or {}).get("allow_payment_overhead") or []:
            lines.append(
                f"- ALLOW payments/charge concurrency {row.get('concurrency')}: absolute overhead {_num(row.get('absolute_ms'))} ms. "
                f"Direct median {_num(row.get('direct_median_ms'))} ms. Protected median {_num(row.get('protected_median_ms'))} ms."
            )
        lines.append("")
    history = final.get("historical_performance_failures") or {}
    if history:
        combined = history.get("combined") or {}
        lines.extend(
            [
                "## Historical PostgreSQL performance failures",
                "",
                "These are separate from the security correctness metrics. HTTP 503 is an unsuccessful request even though the harness classified it as inconclusive.",
                "",
                f"- Attempted: {combined.get('attempted')}",
                f"- Successful: {combined.get('successful')}",
                f"- HTTP 500: {combined.get('http_500')}",
                f"- HTTP 503: {combined.get('http_503')}",
                f"- Unsuccessful requests: {combined.get('unsuccessful_requests')}",
                "",
            ]
        )
        for item in history.get("findings") or []:
            lines.append(f"- {item}")
        lines.append("")
    lines.extend(["## Scope", ""])
    lines.append("- Local in-process measurements are not deployed internet performance or production capacity.")
    lines.append("- Passing this benchmark does not by itself make the application production-ready.")
    lines.append("- An agent that bypasses the gateway is outside this measurement.")
    lines.append("- The benchmark does not prove exactly-once delivery to a real external service.")
    lines.append("- Gemini was disabled. No live model request was made.")
    lines.append("")
    return "\n".join(lines)


def _workload_line(workload: dict[str, Any]) -> str:
    latency = workload.get("latency_ms") or {}
    return (
        f"- {workload.get('id')} [{workload.get('timed_interval')}] concurrency {workload.get('concurrency')}: "
        f"median {_num(latency.get('median'))} ms, p95 {_num(latency.get('p95'))} ms, "
        f"p99 {_num(latency.get('p99'))} ms, throughput {_num(workload.get('successful_operations_per_second'))} ops/s, "
        f"failed {workload.get('failed')}, inconclusive {workload.get('inconclusive')}"
    )


def _concurrency(final: dict[str, Any]) -> Any:
    trial = final.get("trial_metrics") or {}
    return trial or final.get("concurrency") or {}


def _concurrency_line(final: dict[str, Any]) -> str:
    counts = {}
    security_summary = final.get("security_summary") or {}
    trial = final.get("trial_metrics") or {}
    if isinstance(trial, dict) and trial:
        return "Concurrency trial metrics are included in the machine-readable report under trial_metrics."
    return f"Concurrency database: {security_summary.get('concurrency_database')}."


def _workloads(block: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for workload in block.get("workloads") or []:
        latency = workload.get("latency_ms") or {}
        rows.append(
            {
                "id": workload.get("id"),
                "database": (block.get("environment") or {}).get("database"),
                "concurrency": workload.get("concurrency"),
                "status": workload.get("status"),
                "planned": workload.get("planned"),
                "successful": workload.get("successful"),
                "failed": workload.get("failed"),
                "inconclusive": workload.get("inconclusive"),
                "latency_ms": {
                    "minimum": latency.get("minimum"),
                    "maximum": latency.get("maximum"),
                    "mean": latency.get("mean"),
                    "median": latency.get("median"),
                    "p95": latency.get("p95"),
                    "p99": latency.get("p99"),
                },
                "successful_operations_per_second": workload.get("successful_operations_per_second"),
                "tool": workload.get("tool"),
                "timed_interval": workload.get("timed_interval"),
            }
        )
    return rows


def _comparisons(final: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for database, block in (final.get("performance") or {}).items():
        for row in block.get("overhead") or []:
            rows.append({"database": database, "headline": "absolute_ms", **row})
        for row in (block.get("supplemental_allow_payment") or {}).get("allow_payment_overhead") or []:
            rows.append({"database": database, "headline": "absolute_ms", **row})
    return rows


def _percent(value: object) -> str:
    if value is None:
        return "unavailable"
    return str(value)


def _num(value: object) -> str:
    if value is None:
        return "unavailable"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)
