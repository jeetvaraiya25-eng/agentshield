"""Retained PostgreSQL performance failures.

These figures are transcribed from the saved reports. A later passing run does
not remove them. The cause was not established.
"""

from __future__ import annotations

from typing import Any


HISTORICAL_POSTGRES_PERFORMANCE_FAILURES: list[dict[str, Any]] = [
    {
        "run_id": "a714fa8b-1880-4581-bb56-0c3909a6a606",
        "generated_at": "2026-12-02T08:40:56Z",
        "database": "postgresql",
        "workload_id": "protected_execution_approved_payment",
        "concurrency": 2,
        "attempted": 100,
        "successful": 18,
        "http_500": 1,
        "http_503": 81,
        "simulator_measured_successes": 18,
        "cleanup_succeeded": False,
        "concurrency_8_started": False,
        "operational_error_recorded": False,
    },
    {
        "run_id": "aed7270a-8f40-43ce-b0fc-b4208bd360cf",
        "generated_at": "2026-12-02T08:45:19Z",
        "database": "postgresql",
        "workload_id": "protected_execution_approved_payment",
        "concurrency": 2,
        "attempted": 100,
        "successful": 4,
        "http_500": 2,
        "http_503": 94,
        "simulator_measured_successes": 5,
        "cleanup_succeeded": False,
        "concurrency_8_started": False,
        "operational_error_recorded": True,
    },
    {
        "run_id": "2392ba70-7490-4e30-b110-fb4271392994",
        "generated_at": "2026-12-02T08:48:28Z",
        "database": "postgresql",
        "workload_id": "protected_execution_approved_payment",
        "concurrency": 2,
        "attempted": 100,
        "successful": 24,
        "http_500": 1,
        "http_503": 75,
        "simulator_measured_successes": 24,
        "cleanup_succeeded": False,
        "concurrency_8_started": False,
        "operational_error_recorded": True,
    },
]


def historical_failure_summary() -> dict[str, Any]:
    """Return the disclosure copied into regenerated reports."""
    attempted = sum(row["attempted"] for row in HISTORICAL_POSTGRES_PERFORMANCE_FAILURES)
    successful = sum(row["successful"] for row in HISTORICAL_POSTGRES_PERFORMANCE_FAILURES)
    http_500 = sum(row["http_500"] for row in HISTORICAL_POSTGRES_PERFORMANCE_FAILURES)
    http_503 = sum(row["http_503"] for row in HISTORICAL_POSTGRES_PERFORMANCE_FAILURES)
    return {
        "title": "Historical PostgreSQL approved-payment performance failures",
        "separate_from_security_metrics": True,
        "later_success_does_not_invalidate_these_runs": True,
        "runs": HISTORICAL_POSTGRES_PERFORMANCE_FAILURES,
        "combined": {
            "attempted": attempted,
            "successful": successful,
            "http_500": http_500,
            "http_503": http_503,
            "unsuccessful_requests": http_500 + http_503,
        },
        "classification_note": (
            "The harness classified HTTP 503 as inconclusive infrastructure. "
            "Those responses are still unsuccessful requests."
        ),
        "findings": [
            "OperationalError was observed while investigating these runs. It was recorded for aed7270a and 2392ba70. It was not stored on a714fa8b.",
            "The SQLSTATE was not captured.",
            "The exact root cause remains unknown.",
            "A later successful run does not invalidate these failures.",
            "Closing clients between batches was not established as the fix.",
            "Final stored execution states from the affected runs are unknown.",
            "Run aed7270a completed 5 simulator invocations and returned 4 HTTP 200 responses. One invocation had no successful HTTP response.",
            "Batch-level evidence cannot establish whether one action was invoked twice during these failed runs.",
            "Benchmark-owned rows were deleted later by the existing user cleanup.",
            "The approved-payment concurrency-8 measurement did not start in these runs.",
        ],
    }
