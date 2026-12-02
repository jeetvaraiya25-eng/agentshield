"""Classify one scenario by comparing declared outcomes with observed outcomes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from benchmark.scenarios import Scenario


INFRASTRUCTURE_DETAILS = {
    "The database could not complete the request.",
    "Database is not configured. Set DATABASE_URL in backend/.env.",
    "Authentication is not configured.",
}

_FIELDS = (
    ("http", "expected_http"),
    ("detail", "expected_detail"),
    ("decision", "expected_decision"),
    ("lifecycle", "expected_lifecycle"),
    ("execution", "expected_execution"),
    ("approval", "expected_approval"),
    ("invocations", "expected_invocations"),
    ("successes", "expected_successes"),
    ("result", "expected_result"),
    ("simulated", "expected_simulated"),
    ("execute_posts", "expected_execute_posts"),
    ("client_error", "expected_client_error"),
    ("setup_invocations", "expected_setup_invocations"),
    ("setup_successes", "expected_setup_successes"),
    ("approval_count", "expected_approval_count"),
)


def judge(scenario: Scenario, actual: Mapping[str, Any] | None, error: str | None = None) -> tuple[str, str | None, str | None]:
    """Return status, failure category, and a short safe detail.

    Deferred scenarios are not evaluated. An error or a database failure is
    inconclusive even when the rest of the observation would have matched.
    """
    if scenario.deferred:
        return "DEFERRED", None, None
    if error:
        return "INCONCLUSIVE", error, error
    observed = dict(actual or {})
    if observed.get("http") == 503 or observed.get("detail") in INFRASTRUCTURE_DETAILS:
        return "INCONCLUSIVE", "infrastructure", "infrastructure"
    if observed.get("http") == 500:
        return "FAIL", "application_error", "unexpected server error"
    mismatches: list[str] = []
    for actual_name, expected_name in _FIELDS:
        expected = getattr(scenario, expected_name)
        if expected is None and expected_name not in {"expected_invocations", "expected_successes"}:
            continue
        if expected_name in {"expected_invocations", "expected_successes"} or expected is not None:
            if observed.get(actual_name) != expected:
                mismatches.append(_pair(actual_name, expected, observed.get(actual_name)))
    if scenario.expect_no_mutation and observed.get("mutated") is not False:
        mismatches.append(_pair("mutated", False, observed.get("mutated")))
    found = {item.get("name"): item for item in observed.get("variants") or [] if isinstance(item, dict)}
    for name in scenario.variant_names:
        variant = found.get(name)
        if not isinstance(variant, dict):
            mismatches.append(f"variant {name} missing")
            continue
        for actual_name, expected_name in (
            ("http", "expected_http"),
            ("detail", "expected_detail"),
            ("execution", "expected_execution"),
            ("approval", "expected_approval"),
        ):
            expected = getattr(scenario, expected_name)
            if expected is not None and variant.get(actual_name) != expected:
                mismatches.append(f"variant {name} " + _pair(actual_name, expected, variant.get(actual_name)))
    if mismatches:
        return "FAIL", "outcome_mismatch", "; ".join(mismatches)[:500]
    return "PASS", None, None


def command_exit(results: list[Any]) -> int:
    """Return 1 when a required scenario failed or was inconclusive.

    Deferred scenarios do not fail the run by themselves.
    """
    for result in results:
        status = result.status if hasattr(result, "status") else result["status"]
        if status in {"FAIL", "INCONCLUSIVE"}:
            return 1
    return 0


def process_exit(results: list[Any], cleanup: dict[str, Any]) -> int:
    """Return the process status, including cleanup and network-guard failures."""
    if command_exit(results) != 0:
        return 1
    if not cleanup.get("database_removed") or not cleanup.get("probe_restored"):
        return 1
    if cleanup.get("blocked_name_resolutions") or cleanup.get("blocked_socket_connections"):
        return 1
    return 0


def _pair(name: str, expected: object, actual: object) -> str:
    return f"{name} expected {expected} actual {actual}"
