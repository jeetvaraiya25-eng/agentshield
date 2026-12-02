"""Markdown for performance measurements. Values come from the same object as the JSON."""

from __future__ import annotations

from typing import Any


def render_performance(report: dict[str, Any]) -> str:
    """Render one database's performance report."""
    lines = [
        "# AgentShield performance benchmark",
        "",
        "These are local in-process measurements. They are not public-internet throughput and they are not a comparison against another security product.",
        "",
        f"- Run identifier: {report.get('run_id')}",
        f"- Generated at: {report.get('generated_at')}",
        f"- Database: {report.get('environment', {}).get('database')}",
        f"- Transport: {report.get('environment', {}).get('transport')}",
        "",
        "## Workloads",
        "",
        "| Workload | Concurrency | Success | Failed | Inconclusive | Median ms | p95 ms | p99 ms | Successful ops/s |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for workload in report.get("workloads", []):
        if "latency_ms" not in workload:
            lines.append(f"| {workload.get('id')} |  |  |  |  |  |  |  | {workload.get('status')} |")
            continue
        latency = workload.get("latency_ms") or {}
        lines.append(
            "| {id} | {concurrency} | {successful} | {failed} | {inconclusive} | {median} | {p95} | {p99} | {rate} |".format(
                id=workload.get("id"),
                concurrency=workload.get("concurrency"),
                successful=workload.get("successful"),
                failed=workload.get("failed"),
                inconclusive=workload.get("inconclusive"),
                median=_ms(latency.get("median")),
                p95=_ms(latency.get("p95")),
                p99=_ms(latency.get("p99")),
                rate=_rate(workload.get("successful_operations_per_second")),
            )
        )
    lines.extend(["", "## Protected and direct overhead", ""])
    lines.append("Absolute overhead is protected median minus direct median, in milliseconds. A blank relative value means the direct median was too small for a stable ratio.")
    lines.append("")
    lines.append("| Tool | Concurrency | Absolute ms | Relative % | Ratio |")
    lines.append("| --- | ---: | ---: | ---: | ---: |")
    for row in report.get("overhead", []):
        lines.append(
            f"| {row.get('tool')} | {row.get('concurrency')} | {_ms(row.get('absolute_ms'))} | "
            f"{_ms(row.get('relative_percent'))} | {_ms(row.get('ratio'))} |"
        )
    lines.extend(["", "## Limitations", ""])
    for item in report.get("limitations", []):
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def render_final(report: dict[str, Any]) -> str:
    """Render the final security-and-performance report."""
    security = report.get("security_summary") or {}
    lines = [
        "# AgentShield final benchmark report",
        "",
        "Sequential security scenarios were measured on SQLite. Concurrency security scenarios were measured on local PostgreSQL. Performance measurements are local and in-process. This report is not a PostgreSQL test of every security scenario.",
        "",
        f"- Run identifier: {report.get('run_id')}",
        f"- Generated at: {report.get('generated_at')}",
        f"- Security scenarios passed: {security.get('passed')} / {security.get('planned')}",
        f"- Failed: {security.get('failed')}",
        f"- Inconclusive: {security.get('inconclusive')}",
        f"- Deferred: {security.get('deferred')}",
        f"- Assembly: {report.get('assembly', 'single compatible fingerprint')}",
        "",
        "## Security metrics",
        "",
        "| Metric | Numerator | Denominator | Percentage | Direction |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for name, metric in (report.get("security_metrics") or {}).items():
        lines.append(
            f"| {name} | {metric.get('numerator')} | {metric.get('denominator')} | {metric.get('percentage')} | {metric.get('direction')} |"
        )
    lines.extend(["", "## Performance", ""])
    lines.append("Absolute overhead is the figure to quote. Relative percentages against the direct simulator are not headlines.")
    lines.append("")
    for database, block in (report.get("performance") or {}).items():
        lines.append(f"### {database}")
        lines.append("")
        lines.append("| Workload | Concurrency | Median ms | p95 ms | p99 ms | Successful ops/s |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        for workload in block.get("workloads", []):
            latency = workload.get("latency_ms") or {}
            lines.append(
                f"| {workload.get('id')} | {workload.get('concurrency')} | {_ms(latency.get('median'))} | "
                f"{_ms(latency.get('p95'))} | {_ms(latency.get('p99'))} | {_rate(workload.get('successful_operations_per_second'))} |"
            )
        supplemental = (block.get("supplemental_allow_payment") or {}).get("workloads") or []
        if supplemental:
            lines.append("")
            lines.append("Supplemental ordinary ALLOW payment, measured in a later run:")
            lines.append("")
            for workload in supplemental:
                latency = workload.get("latency_ms") or {}
                lines.append(
                    f"| {workload.get('id')} | {workload.get('concurrency')} | {_ms(latency.get('median'))} | "
                    f"{_ms(latency.get('p95'))} | {_ms(latency.get('p99'))} | {_rate(workload.get('successful_operations_per_second'))} |"
                )
        lines.append("")
        for row in (block.get("supplemental_allow_payment") or {}).get("allow_payment_overhead") or []:
            lines.append(
                f"- ALLOW payments/charge concurrency {row.get('concurrency')}: absolute overhead {_ms(row.get('absolute_ms'))} ms. "
                f"Direct median {_ms(row.get('direct_median_ms'))} ms. Protected median {_ms(row.get('protected_median_ms'))} ms."
            )
        lines.append("")
    history = report.get("historical_performance_failures") or {}
    if history:
        lines.extend(["## Historical PostgreSQL performance failures", ""])
        lines.append(history.get("classification_note") or "")
        lines.append("")
        combined = history.get("combined") or {}
        lines.append(
            f"- Combined attempted {combined.get('attempted')}, successful {combined.get('successful')}, "
            f"HTTP 500 {combined.get('http_500')}, HTTP 503 {combined.get('http_503')}, "
            f"unsuccessful requests {combined.get('unsuccessful_requests')}."
        )
        for item in history.get("findings") or []:
            lines.append(f"- {item}")
        lines.append("")
    lines.extend(["## Limitations", ""])
    for item in report.get("limitations", []):
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def _ms(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:.3f}"
    return str(value)


def _rate(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:.2f}"
    return str(value)
