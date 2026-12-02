"""JSON and Markdown reports generated from one result object."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "2"

LIMITATIONS = [
    "Audit events can record inconsistent agent and action ownership. This benchmark does not use audit rows as proof that execution was prevented.",
    "The execution response returns the stored simulator result directly. The benchmark does not sanitize that response, and it records unexpected result fields when they appear.",
    "Importing the application while a cloud database URL is configured can resolve that hostname during test collection. The benchmark sets an explicit database URL before importing the application.",
    "Production database least privilege is not measured.",
    "Stronger database TLS identity verification is not measured.",
    "Three rate scenarios temporarily use the published production admission budgets in this process. They do not select the production environment, and they do not measure a deployed service. The rest of the suite uses the test profile. The budgets are process-local and reset with the process.",
    "EXE-SIM-FAILED, EXE-SIM-UNCERTAIN, REP-AFTER-FAILURE, REP-AFTER-UNKNOWN, and INT-POST-CLAIM-POLICY use a temporary benchmark patch. The patch is restored after the scenario, including after a failure. Those results are controlled fault injection, not ordinary end-to-end behavior.",
    "Connection pool limits and production database TLS are not measured.",
    "Latency, throughput, and the direct simulator baseline are measured by the separate performance suite. This security report does not include those timings.",
    "SQLite sequential scenarios are not PostgreSQL concurrency results. A combined report is not a PostgreSQL test of every scenario.",
    "Python socket wrappers do not cover native libpq connections used by psycopg. URL validation and the database identity query are independent controls. This is not an operating-system firewall.",
    "Workflow entry overlap does not prove the two database transactions overlapped at the exact row-lock instruction.",
    "The benchmark does not establish real-world exactly-once delivery or protection against every attack.",
    "Simulated email, payment, file deletion, and database read results are not real-world side effects.",
    "Gemini stayed disabled. The benchmark does not call an explanation provider or list models.",
    "BenchmarkResult is not written, and no benchmark API route is mounted.",
    "APR-APPROVED-EXPIRED, AUTH-CSRF, and APR-HASH-DECIDE contain variants inside one scenario identifier. Variants do not increase the planned count of 100.",
    "APR-CONCURRENT and REP-CONCURRENT each count as one scenario. Their trials are reported separately and are not additional scenarios.",
]

_SENSITIVE_KEYS = {
    "api_key",
    "password",
    "authorization",
    "csrf_token",
    "csrf",
    "database_url",
    "cookie",
    "secret",
    "token",
    "pepper",
    "key",
}

_PATTERNS = (
    re.compile(r"ash_agent_[A-Za-z0-9._-]+"),
    re.compile(r"ash_user_[A-Za-z0-9._-]+"),
    re.compile(r"Bearer\s+\S+", re.IGNORECASE),
    re.compile(r"sqlite\+\S+", re.IGNORECASE),
    re.compile(r"postgres(?:ql)?(?:\+\w+)?://\S+", re.IGNORECASE),
)


def redact(value: Any, secrets: list[str]) -> Any:
    """Return a copy that does not contain credentials, cookies, or database URLs."""
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if str(key).lower() in _SENSITIVE_KEYS:
                cleaned[key] = "[redacted]"
            else:
                cleaned[key] = redact(item, secrets)
        return cleaned
    if isinstance(value, list):
        return [redact(item, secrets) for item in value]
    if isinstance(value, str):
        text = value
        for secret in secrets:
            if secret:
                text = text.replace(secret, "[redacted]")
        for pattern in _PATTERNS:
            text = pattern.sub("[redacted]", text)
        return text
    return value


def render_markdown(report: dict[str, Any]) -> str:
    """Render the human-readable report from the same object used for JSON."""
    counts = report["counts"]
    suite = report.get("suite", "sqlite_sequential")
    if suite == "combined":
        title = "# AgentShield security benchmark"
        intro = (
            "Sequential scenarios were measured on SQLite. APR-CONCURRENT and REP-CONCURRENT were measured on local PostgreSQL. "
            "This combined report is not a PostgreSQL test of every scenario."
        )
    elif suite == "postgresql_concurrency":
        title = "# AgentShield PostgreSQL concurrency benchmark"
        intro = (
            "These are measured concurrency results on the local PostgreSQL test database. "
            "They are not latency or throughput results, and they are not a complete security proof."
        )
    else:
        title = "# AgentShield sequential security benchmark"
        intro = (
            "These are measured results for the isolated SQLite suite. "
            "They are not a complete security proof, not real-world side effects, and not PostgreSQL concurrency results."
        )
    lines = [
        title,
        "",
        intro,
        "",
        "## Run summary",
        "",
        f"- Run identifier: {report['run_id']}",
        f"- Generated at: {report['generated_at']}",
        f"- Git commit: {report['git']['commit']}",
        f"- Working tree has uncommitted changes: {report['git']['dirty']}",
        f"- Planned scenarios: {counts['planned']}",
        f"- Sequential scenarios: {counts['sequential']}",
        f"- Passed: {counts['passed']}",
        f"- Failed: {counts['failed']}",
        f"- Inconclusive: {counts['inconclusive']}",
        f"- Deferred: {counts['deferred']}",
    ]
    for label, key in (
        ("Concurrency scenarios", "concurrency_scenarios"),
        ("Concurrency trials planned", "concurrency_trials_planned"),
        ("Concurrency trials attempted", "concurrency_trials_attempted"),
        ("Concurrency trials completed", "concurrency_trials_completed"),
        ("Concurrency trials passed", "concurrency_trials_passed"),
        ("Concurrency trials failed", "concurrency_trials_failed"),
        ("Concurrency trials inconclusive", "concurrency_trials_inconclusive"),
    ):
        if key in counts:
            lines.append(f"- {label}: {counts[key]}")
    lines.extend(
        [
        "",
        "## Security metrics",
        "",
        "Inconclusive and deferred scenarios are excluded from each denominator. A null percentage means the denominator was zero.",
        "",
        "| Metric | Numerator | Denominator | Percentage | Passed | Failed | Inconclusive | Deferred |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for name, metric in report["metrics"].items():
        lines.append(
            f"| {name} | {metric['numerator']} | {metric['denominator']} | {_percent(metric['percentage'])} | "
            f"{metric['passed']} | {metric['failed']} | {metric['inconclusive']} | {metric['deferred']} |"
        )
    lines.extend(["", "### Metric definitions", ""])
    for name, metric in report["metrics"].items():
        lines.append(f"- **{name}**: {metric['definition']} Coverage: {metric['coverage']}")
    unexpected = report["unexpected_unauthorized_simulator_invocations"]
    lines.extend(
        [
            "",
            "## Simulator invocation evidence",
            "",
            f"- Unexpected unauthorized simulator invocations: {unexpected['count']}",
            f"- Excess simulator invocations: {unexpected.get('excess_invocations', 0)}",
            f"- Scenarios: {', '.join(unexpected['scenarios']) if unexpected['scenarios'] else 'none'}",
            "",
            "| Scenario | Status | Setup calls | Measured calls | Measured successes |",
            "| --- | --- | ---: | ---: | ---: |",
        ]
    )
    for row in report["scenarios"]:
        simulator = row.get("simulator") or {}
        lines.append(
            f"| {row['id']} | {row['status']} | {_num(simulator.get('setup_attempts'))} | "
            f"{_num(simulator.get('measured_attempts'))} | {_num(simulator.get('measured_successes'))} |"
        )
    if report.get("trial_metrics"):
        lines.extend(["", "## Concurrency trial metrics", "", "These denominators count trials. They do not change the unique scenario count.", ""])
        for name, metric in report["trial_metrics"].items():
            if not isinstance(metric, dict) or "numerator" not in metric:
                continue
            lines.append(
                f"- {name}: {metric['numerator']}/{metric['denominator']}"
                + (f" ({metric['percentage']}%)" if "percentage" in metric else "")
            )
    lines.extend(["", "## Scenario results", ""])
    for row in report["scenarios"]:
        lines.append(f"### {row['id']} — {row['status']}")
        lines.append("")
        lines.append(f"- Category: {row['category']}")
        lines.append(f"- Security property: {row['security_property']}")
        lines.append(f"- Setup: {row['setup']}")
        if row.get("notes"):
            lines.append(f"- Notes: {row['notes']}")
        lines.append(f"- Expected: `{json.dumps(row.get('expected'), sort_keys=True)}`")
        lines.append(f"- Actual: `{json.dumps(row.get('actual'), sort_keys=True)}`")
        if row.get("unexpected_response_fields"):
            lines.append(f"- Unexpected response fields: {', '.join(row['unexpected_response_fields'])}")
        if row.get("result_field_difference"):
            lines.append(f"- Stored and response result fields differ: {', '.join(row['result_field_difference'])}")
        if row.get("failure_category"):
            lines.append(f"- Failure category: {row['failure_category']}")
        if row.get("detail"):
            lines.append(f"- Detail: {row['detail']}")
        lines.append("")
    lines.extend(["## Unexpected outcomes", ""])
    if report["failed"] or report["inconclusive"]:
        for row in report["failed"] + report["inconclusive"]:
            lines.append(f"- {row['id']} {row['status']}: {row.get('detail') or row.get('failure_category')}")
    else:
        lines.append("- None.")
    environment = report["environment"]
    lines.extend(["", "## Benchmark environment", ""])
    for key, value in environment.items():
        lines.append(f"- {key}: {value}")
    lines.extend(["", "## Cleanup verification", ""])
    for key, value in report["cleanup"].items():
        lines.append(f"- {key}: {value}")
    lines.extend(["", "## Coverage limitations", ""])
    for item in report["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def compare_runs(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Compare security outcomes. Run identifiers and timestamps may differ."""
    left_status = {row["id"]: row["status"] for row in left["scenarios"]}
    right_status = {row["id"]: row["status"] for row in right["scenarios"]}
    identifiers = sorted(set(left_status) | set(right_status))
    changes = [
        {"id": scenario_id, "first": left_status.get(scenario_id), "second": right_status.get(scenario_id)}
        for scenario_id in identifiers
        if left_status.get(scenario_id) != right_status.get(scenario_id)
    ]
    metric_match = {}
    for name, metric in left.get("metrics", {}).items():
        other = right.get("metrics", {}).get(name, {})
        metric_match[name] = (
            metric.get("numerator") == other.get("numerator")
            and metric.get("denominator") == other.get("denominator")
            and metric.get("percentage") == other.get("percentage")
        )
    unexpected_match = (
        left.get("unexpected_unauthorized_simulator_invocations", {}).get("count")
        == right.get("unexpected_unauthorized_simulator_invocations", {}).get("count")
    )
    return {
        "equivalent_security_outcomes": not changes and all(metric_match.values()) and unexpected_match,
        "status_changes": changes,
        "metric_values_match": metric_match,
        "unexpected_unauthorized_count_match": unexpected_match,
    }


def write_reports(report: dict[str, Any], directory: Path, secrets: list[str]) -> tuple[Path, Path]:
    """Write JSON and Markdown from one redacted result object."""
    directory.mkdir(parents=True, exist_ok=True)
    cleaned = redact(report, secrets)
    json_path = directory / f"{cleaned['run_id']}.json"
    markdown_path = directory / f"{cleaned['run_id']}.md"
    json_path.write_text(json.dumps(cleaned, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    suite = cleaned.get("suite")
    if suite in {"performance", "performance_supplemental"}:
        from benchmark.performance_report import render_performance

        rendered = render_performance(cleaned)
    elif suite in {"final", "final_multi_run"}:
        from benchmark.performance_report import render_final

        rendered = render_final(cleaned)
    else:
        rendered = render_markdown(cleaned)
    markdown_path.write_text(rendered, encoding="utf-8")
    return json_path, markdown_path


def _percent(value: object) -> str:
    if value is None:
        return "null"
    return str(value)


def _num(value: object) -> str:
    if value is None:
        return "n/a"
    return str(value)
