"""Allowlisted shapes for published benchmark evidence.

Unknown keys are rejected. Strings are length-capped and scanned for secret
shapes. Nothing is truncated or silently dropped.
"""

from __future__ import annotations

import math
import re
from typing import Any, Callable

Handler = Callable[[Any, str], Any]

MAX_STRING = 4000

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"postgres(?:ql)?://", re.IGNORECASE), "database connection string"),
    (re.compile(r"\bash_(?:agent|user)_"), "credential prefix"),
    (re.compile(r"Bearer\s+\S", re.IGNORECASE), "bearer token"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE"), "private key"),
    (re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\Users\\)"), "private filesystem path"),
    (re.compile(r"supabase\.co", re.IGNORECASE), "hosted database host"),
    (re.compile(r"(?i)(?:password|secret|api[_-]?key|token)\s*="), "secret assignment"),
)

_LOCAL_HOSTS = {"127.0.0.1", "localhost"}
_DATABASES = {"sqlite", "postgresql"}
_LOCAL_DATABASE_NAMES = {"agentshield_test"}
_TABLES = {
    "action_requests",
    "agent_credentials",
    "agents",
    "approvals",
    "audit_logs",
    "benchmark_results",
    "policies",
    "user_sessions",
    "users",
}
_DEPENDENCIES = {"fastapi", "httpx", "psycopg", "pydantic", "pytest", "sqlalchemy"}
_HTTP_KEY = re.compile(r"^(?:none|[1-5][0-9]{2})$")
_HTTP_PAIR_KEY = re.compile(r"^[1-5][0-9]{2}\+[1-5][0-9]{2}$")
_SCENARIO_STATUS = {"PASS", "FAIL", "INCONCLUSIVE", "DEFERRED"}
_WORKLOAD_STATUS = {"passed", "failed", "inconclusive", "skipped"}


class ExportError(ValueError):
    """A source value is outside the publication allowlist."""


def _fail(path: str, message: str) -> None:
    raise ExportError(f"{path}: {message}")


def _require_dict(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(path, "expected an object")
    return value


def allow(value: Any, handlers: dict[str, Handler], path: str) -> dict[str, Any]:
    """Copy an object through an explicit key allowlist."""
    obj = _require_dict(value, path)
    unknown = sorted(set(obj) - set(handlers))
    if unknown:
        _fail(path, "unknown keys " + ", ".join(unknown))
    published: dict[str, Any] = {}
    for key, handler in handlers.items():
        if key not in obj:
            continue
        published[key] = handler(obj[key], f"{path}.{key}")
    return published


def nullable(handler: Handler) -> Handler:
    def wrapped(value: Any, path: str) -> Any:
        if value is None:
            return None
        return handler(value, path)

    return wrapped


def bounded_string(value: Any, path: str) -> str:
    if not isinstance(value, str):
        _fail(path, "expected a string")
    if len(value) > MAX_STRING:
        _fail(path, f"string length {len(value)} exceeds {MAX_STRING}")
    for pattern, label in _SECRET_PATTERNS:
        if pattern.search(value):
            _fail(path, f"rejected {label}")
    return value


def bounded_int(value: Any, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(path, "expected an integer")
    if value < 0 or value > 10**12:
        _fail(path, "integer out of range")
    return value


def finite_number(value: Any, path: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, "expected a finite number")
    if isinstance(value, float) and not math.isfinite(value):
        _fail(path, "non-finite number")
    return value


def boolean(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        _fail(path, "expected a boolean")
    return value


def string_list(value: Any, path: str) -> list[str]:
    if not isinstance(value, list):
        _fail(path, "expected a list")
    return [bounded_string(item, f"{path}[{index}]") for index, item in enumerate(value)]


def int_list(value: Any, path: str) -> list[int]:
    if not isinstance(value, list):
        _fail(path, "expected a list")
    return [bounded_int(item, f"{path}[{index}]") for index, item in enumerate(value)]


def number_list(value: Any, path: str) -> list[int | float]:
    if not isinstance(value, list):
        _fail(path, "expected a list")
    return [finite_number(item, f"{path}[{index}]") for index, item in enumerate(value)]


def local_host(value: Any, path: str) -> str:
    host = bounded_string(value, path)
    if host not in _LOCAL_HOSTS:
        _fail(path, "host is not a local test address")
    return host


def local_database_name(value: Any, path: str) -> str:
    name = bounded_string(value, path)
    if name not in _LOCAL_DATABASE_NAMES:
        _fail(path, "database name is outside the local test allowlist")
    return name


def database_kind(value: Any, path: str) -> str:
    kind = bounded_string(value, path)
    if kind not in _DATABASES:
        _fail(path, "database kind is outside the allowlist")
    return kind


def scenario_status(value: Any, path: str) -> str:
    status = bounded_string(value, path)
    if status not in _SCENARIO_STATUS:
        _fail(path, "status is outside the allowlist")
    return status


def workload_status(value: Any, path: str) -> str:
    status = bounded_string(value, path)
    if status not in _WORKLOAD_STATUS:
        _fail(path, "status is outside the allowlist")
    return status


def http_code(value: Any, path: str) -> int:
    code = bounded_int(value, path)
    if code < 100 or code > 599:
        _fail(path, "HTTP status out of range")
    return code


def http_code_list(value: Any, path: str) -> list[int]:
    if not isinstance(value, list):
        _fail(path, "expected a list")
    return [http_code(item, f"{path}[{index}]") for index, item in enumerate(value)]


def scalar_or_object(value: Any, path: str) -> Any:
    """A check value is a bool, a small integer, or a short public string."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return bounded_int(value, path)
    if isinstance(value, str):
        return bounded_string(value, path)
    _fail(path, "expected a boolean, integer, or string")
    return None


def _list_of(handler: Handler) -> Handler:
    def wrapped(value: Any, path: str) -> list[Any]:
        if not isinstance(value, list):
            _fail(path, "expected a list")
        return [handler(item, f"{path}[{index}]") for index, item in enumerate(value)]

    return wrapped


def _count_map(value: Any, path: str, key_pattern: re.Pattern[str]) -> dict[str, int]:
    obj = _require_dict(value, path)
    published: dict[str, int] = {}
    for key, item in obj.items():
        if not isinstance(key, str) or key_pattern.fullmatch(key) is None:
            _fail(path, f"rejected key {key!r}")
        published[key] = bounded_int(item, f"{path}.{key}")
    return published


def http_counts(value: Any, path: str) -> dict[str, int]:
    return _count_map(value, path, _HTTP_KEY)


def http_pairs(value: Any, path: str) -> dict[str, int]:
    return _count_map(value, path, _HTTP_PAIR_KEY)


def latency(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "maximum": nullable(finite_number),
            "mean": nullable(finite_number),
            "median": nullable(finite_number),
            "minimum": nullable(finite_number),
            "p95": nullable(finite_number),
            "p99": nullable(finite_number),
        },
        path,
    )


def result_object(value: Any, path: str) -> dict[str, Any]:
    return allow(value, {"outcome": bounded_string, "row_count": bounded_int}, path)


def simulator_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "measured_attempts": nullable(bounded_int),
            "measured_successes": nullable(bounded_int),
            "setup_attempts": nullable(bounded_int),
            "setup_successes": nullable(bounded_int),
        },
        path,
    )


def checks_object(value: Any, path: str) -> dict[str, Any]:
    handlers = {
        key: scalar_or_object
        for key in (
            "action_rows",
            "admitted",
            "dashboard_after_logout",
            "dashboard_after_rejected_logout",
            "expiry_inside_minute",
            "explanation_present",
            "explanation_source",
            "foreign_actions",
            "foreign_agents",
            "foreign_approvals",
            "hidden",
            "invalid_blocked",
            "invalid_rejected",
            "items_present",
            "listed",
            "marker_absent",
            "other_http",
            "policy_effect",
            "policy_rows",
            "provider_calls",
            "request_count",
            "resource_present_is_bool",
            "session_unchanged",
            "submit_posts",
            "user_rows",
            "visible_total",
            "window_inside_minute",
        )
    }
    return allow(value, handlers, path)


def variant_item(value: Any, path: str) -> Any:
    if isinstance(value, str):
        return bounded_string(value, path)
    return variant_object(value, path)


def variant_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "name": bounded_string,
            "http": nullable(http_code),
            "detail": nullable(bounded_string),
            "execution": nullable(bounded_string),
            "approval": nullable(bounded_string),
            "decision": nullable(bounded_string),
        },
        path,
    )


def trial_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "audit_decisions": nullable(bounded_int),
            "both_entered": nullable(boolean),
            "completed": nullable(boolean),
            "conflict_detail": nullable(bounded_string),
            "failure_category": nullable(bounded_string),
            "hold_observed": nullable(boolean),
            "http_codes": nullable(http_code_list),
            "infrastructure": nullable(bounded_string),
            "invocations": nullable(bounded_int),
            "overlap": nullable(boolean),
            "reviewer_consistent": nullable(boolean),
            "scheduling": nullable(bounded_string),
            "simulated": nullable(boolean),
            "status": scenario_status,
            "stored_approval": nullable(bounded_string),
            "stored_decision": nullable(bounded_string),
            "stored_execution": nullable(bounded_string),
            "stored_lifecycle": nullable(bounded_string),
            "stored_result": nullable(result_object),
            "successes": nullable(bounded_int),
            "trial": bounded_int,
            "winner": nullable(bounded_string),
        },
        path,
    )


def trial_counts(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "attempted": bounded_int,
            "completed": bounded_int,
            "failed": bounded_int,
            "inconclusive": bounded_int,
            "passed": bounded_int,
            "planned": bounded_int,
        },
        path,
    )


def actual_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "approval": nullable(bounded_string),
            "approval_count": nullable(bounded_int),
            "approved_winners": nullable(bounded_int),
            "boundary": nullable(bounded_string),
            "checks": nullable(checks_object),
            "client_error": nullable(bounded_string),
            "decision": nullable(bounded_string),
            "detail": nullable(bounded_string),
            "duplicate_invocation_trials": nullable(bounded_int),
            "execute_posts": nullable(bounded_int),
            "execution": nullable(bounded_string),
            "hold_observed_trials": nullable(bounded_int),
            "http": nullable(http_code),
            "http_pairs": nullable(http_pairs),
            "invocations": nullable(bounded_int),
            "invocations_total": nullable(bounded_int),
            "lifecycle": nullable(bounded_string),
            "mutated": nullable(boolean),
            "overlap_trials": nullable(bounded_int),
            "rejected_winners": nullable(bounded_int),
            "result": nullable(result_object),
            "scheduling": nullable(bounded_string),
            "setup_invocations": nullable(bounded_int),
            "setup_successes": nullable(bounded_int),
            "simulated": nullable(boolean),
            "successes": nullable(bounded_int),
            "successes_total": nullable(bounded_int),
            "trial_counts": nullable(trial_counts),
            "trials": nullable(_list_of(trial_object)),
            "variants": nullable(_list_of(variant_item)),
            "winner_note": nullable(bounded_string),
        },
        path,
    )


def expected_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "approval": nullable(bounded_string),
            "approval_count": nullable(bounded_int),
            "client_error": nullable(bounded_string),
            "conflict_detail": nullable(bounded_string),
            "decision": nullable(bounded_string),
            "deferred": nullable(boolean),
            "detail": nullable(bounded_string),
            "execute_posts": nullable(bounded_int),
            "execution": nullable(bounded_string),
            "http": nullable(http_code),
            "http_pair": nullable(http_code_list),
            "invocations": nullable(bounded_int),
            "lifecycle": nullable(bounded_string),
            "no_mutation": nullable(boolean),
            "one_decision": nullable(boolean),
            "overlap_required": nullable(boolean),
            "result": nullable(result_object),
            "setup_invocations": nullable(bounded_int),
            "setup_successes": nullable(bounded_int),
            "simulated": nullable(boolean),
            "successes": nullable(bounded_int),
            "trials": nullable(bounded_int),
            "variants": nullable(_list_of(variant_item)),
        },
        path,
    )


def scenario_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "actual": nullable(actual_object),
            "category": bounded_string,
            "detail": nullable(bounded_string),
            "expected": nullable(expected_object),
            "failure_category": nullable(bounded_string),
            "id": bounded_string,
            "notes": nullable(bounded_string),
            "result_field_difference": nullable(string_list),
            "security_property": nullable(bounded_string),
            "setup": nullable(bounded_string),
            "simulator": nullable(simulator_object),
            "status": scenario_status,
            "unexpected_response_fields": nullable(string_list),
        },
        path,
    )


def metric_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "coverage": bounded_string,
            "deferred": bounded_int,
            "deferred_scenarios": string_list,
            "definition": bounded_string,
            "denominator": bounded_int,
            "evaluable": bounded_int,
            "excluded": bounded_int,
            "failed": bounded_int,
            "failed_scenarios": string_list,
            "inconclusive": bounded_int,
            "inconclusive_scenarios": string_list,
            "membership": string_list,
            "numerator": bounded_int,
            "passed": bounded_int,
            "passed_scenarios": string_list,
            "percentage": nullable(finite_number),
            "planned": bounded_int,
            "violation_scenarios": string_list,
        },
        path,
    )


def rate_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "numerator": bounded_int,
            "denominator": bounded_int,
            "percentage": nullable(finite_number),
            "definition": bounded_string,
        },
        path,
    )


def trial_metrics_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "approval_contention_correctness": rate_object,
            "approval_trials": trial_counts,
            "duplicate_execution_violations": rate_object,
            "execution_contention_correctness": rate_object,
            "execution_trials": trial_counts,
            "trials_with_demonstrated_request_overlap": rate_object,
            "unexpected_unauthorized_simulator_invocations": rate_object,
        },
        path,
    )


def unexpected_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {"count": bounded_int, "excess_invocations": bounded_int, "scenarios": string_list},
        path,
    )


def git_object(value: Any, path: str) -> dict[str, Any]:
    return allow(value, {"commit": nullable(bounded_string), "dirty": nullable(boolean)}, path)


def runtime_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "architecture": bounded_string,
            "operating_system": bounded_string,
            "os_release": bounded_string,
            "python": bounded_string,
        },
        path,
    )


def environment_checks(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "database_postgresql": boolean,
            "database_sqlite": boolean,
            "gemini_disabled": boolean,
            "gemini_key_blank": boolean,
            "identity_confirmed": boolean,
            "network_guard": boolean,
            "pepper_configured": boolean,
            "supabase_blank": boolean,
            "tables_empty_before": boolean,
        },
        path,
    )


def environment_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "blocked_name_resolutions": bounded_int,
            "blocked_socket_connections": bounded_int,
            "checks": environment_checks,
            "combined_suite_is_not_fully_postgresql": boolean,
            "concurrency_database": database_kind,
            "concurrency_database_name": local_database_name,
            "concurrency_host": local_host,
            "concurrency_port": bounded_int,
            "database": database_kind,
            "database_name": local_database_name,
            "external_socket_connections": bounded_string,
            "gemini_disabled": boolean,
            "host": local_host,
            "native_driver_limitation": bounded_string,
            "network_guard": bounded_string,
            "port": bounded_int,
            "sequential_database": database_kind,
            "synchronization": bounded_string,
            "transport": bounded_string,
        },
        path,
    )


def table_counts(value: Any, path: str) -> dict[str, int]:
    obj = _require_dict(value, path)
    unknown = sorted(set(obj) - _TABLES)
    if unknown:
        _fail(path, "unknown tables " + ", ".join(unknown))
    return {key: bounded_int(obj[key], f"{path}.{key}") for key in obj}


def cleanup_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "blocked_name_resolutions": bounded_int,
            "blocked_socket_connections": bounded_int,
            "cleanup_succeeded": boolean,
            "database_removed": boolean,
            "postgres_schema_preserved": boolean,
            "postgres_tables_empty_after": boolean,
            "postgres_tables_empty_before": boolean,
            "probe_restored": boolean,
            "schema_dropped": boolean,
            "schema_preserved": boolean,
            "sqlite_database_removed": boolean,
            "table_counts_after": table_counts,
            "tables_empty_after": boolean,
            "tables_empty_before": boolean,
            "temporary_directory_removed": boolean,
            "workers_terminated": boolean,
        },
        path,
    )


def component_run(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "database": database_kind,
            "generated_at": bounded_string,
            "run_id": bounded_string,
            "source_fingerprint": bounded_string,
            "suite": bounded_string,
        },
        path,
    )


def component_runs(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {"postgresql_concurrency": component_run, "sqlite_sequential": component_run},
        path,
    )


def counts_object(value: Any, path: str) -> dict[str, Any]:
    handlers = {
        key: bounded_int
        for key in (
            "concurrency_scenarios",
            "concurrency_trials_attempted",
            "concurrency_trials_completed",
            "concurrency_trials_failed",
            "concurrency_trials_inconclusive",
            "concurrency_trials_passed",
            "concurrency_trials_planned",
            "deferred",
            "failed",
            "inconclusive",
            "passed",
            "planned",
            "sequential",
        )
    }
    return allow(value, handlers, path)


def metrics_map(value: Any, path: str) -> dict[str, Any]:
    obj = _require_dict(value, path)
    return {key: metric_object(item, f"{path}.{key}") for key, item in obj.items() if bounded_string(key, f"{path} key")}


def security_report(value: Any, path: str = "report") -> dict[str, Any]:
    return allow(
        value,
        {
            "cleanup": cleanup_object,
            "component_runs": component_runs,
            "counts": counts_object,
            "deferred": string_list,
            "environment": environment_object,
            "failed": string_list,
            "generated_at": bounded_string,
            "git": git_object,
            "implementation_version": bounded_string,
            "inconclusive": string_list,
            "limitations": string_list,
            "metrics": metrics_map,
            "metrics_code_fingerprint": bounded_string,
            "metrics_recalculation": lambda item, item_path: allow(
                item,
                {
                    "postgresql_run_id": bounded_string,
                    "reason": bounded_string,
                    "registry_fingerprint_unchanged": boolean,
                    "sqlite_run_id": bounded_string,
                },
                item_path,
            ),
            "metrics_scope": nullable(bounded_string),
            "run_id": bounded_string,
            "runtime": runtime_object,
            "scenarios": _list_of(scenario_object),
            "schema_version": bounded_string,
            "source_fingerprint": bounded_string,
            "suite": nullable(bounded_string),
            "trial_metrics": trial_metrics_object,
            "unexpected_unauthorized_simulator_invocations": unexpected_object,
        },
        path,
    )


def dependencies_object(value: Any, path: str) -> dict[str, str]:
    obj = _require_dict(value, path)
    unknown = sorted(set(obj) - _DEPENDENCIES)
    if unknown:
        _fail(path, "unknown dependency names " + ", ".join(unknown))
    return {key: bounded_string(obj[key], f"{path}.{key}") for key in obj}


def performance_metadata(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "architecture": bounded_string,
            "checks": environment_checks,
            "cpu_count": bounded_int,
            "cpu_model": bounded_string,
            "database_version": bounded_string,
            "dependencies": dependencies_object,
            "gemini_disabled": boolean,
            "operating_system": bounded_string,
            "os_release": bounded_string,
            "percentile_method": bounded_string,
            "pool_class": bounded_string,
            "pool_note": bounded_string,
            "python": bounded_string,
            "samples": bounded_int,
            "timer": bounded_string,
            "warmup": bounded_int,
        },
        path,
    )


def workload_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "approval_wait_included": boolean,
            "attempted": bounded_int,
            "attempted_operations_per_second": finite_number,
            "comparison_group": nullable(bounded_string),
            "completed": bounded_int,
            "concurrency": bounded_int,
            "database_policy_retrieval": boolean,
            "detail": nullable(bounded_string),
            "expected_decision": nullable(bounded_string),
            "failed": bounded_int,
            "failed_latency_ms": nullable(latency),
            "http_counts": http_counts,
            "id": bounded_string,
            "inconclusive": bounded_int,
            "infrastructure_only": boolean,
            "kind": bounded_string,
            "latency_ms": nullable(latency),
            "planned": bounded_int,
            "policies_evaluated": nullable(bounded_int),
            "sample_classifications": string_list,
            "samples_ms": number_list,
            "simulator": nullable(simulator_object),
            "simulator_mismatch": boolean,
            "status": workload_status,
            "success_only_latency": boolean,
            "successful": bounded_int,
            "successful_operations_per_second": finite_number,
            "timed_interval": nullable(bounded_string),
            "tool": nullable(bounded_string),
            "wall_clock_seconds": finite_number,
            "warmup": bounded_int,
        },
        path,
    )


def overhead_object(value: Any, path: str) -> dict[str, Any]:
    return allow(
        value,
        {
            "absolute_ms": nullable(finite_number),
            "concurrency": bounded_int,
            "database": database_kind,
            "ratio": nullable(finite_number),
            "reason": nullable(bounded_string),
            "relative_percent": nullable(finite_number),
            "tool": bounded_string,
        },
        path,
    )


def performance_report(value: Any, path: str = "performance") -> dict[str, Any]:
    return allow(
        value,
        {
            "cleanup": cleanup_object,
            "environment": environment_object,
            "generated_at": bounded_string,
            "git": git_object,
            "implementation_version": bounded_string,
            "limitations": string_list,
            "metadata": performance_metadata,
            "overhead": _list_of(overhead_object),
            "run_id": bounded_string,
            "schema_version": bounded_string,
            "source_fingerprint": bounded_string,
            "suite": bounded_string,
            "workloads": _list_of(workload_object),
        },
        path,
    )


def diagnostic_report(value: Any, path: str = "diagnostic") -> dict[str, Any]:
    return allow(
        value,
        {
            "attempted": bounded_int,
            "cleanup_completed": boolean,
            "concurrency": bounded_int,
            "differences_from_historical_runs": string_list,
            "failed": bounded_int,
            "historical_failure_reproduced": boolean,
            "http_counts": http_counts,
            "inconclusive": bounded_int,
            "live_threads_before_cleanup": bounded_int,
            "measured": bounded_int,
            "notes": lambda item, item_path: allow(
                item,
                {
                    "count": bounded_int,
                    "error_classes": lambda nested, nested_path: allow(nested, {}, nested_path),
                    "phases": lambda nested, nested_path: _count_map(
                        nested, nested_path, re.compile(r"^[a-z_]{1,40}$")
                    ),
                    "sqlstates": lambda nested, nested_path: allow(nested, {}, nested_path),
                },
                item_path,
            ),
            "pool_class": bounded_string,
            "production_pool_used": boolean,
            "production_timeouts_applied": boolean,
            "rate_limit_profile": bounded_string,
            "simulator": simulator_object,
            "status": workload_status,
            "stored_execution_states_before_cleanup": lambda item, item_path: _count_map(
                item, item_path, re.compile(r"^[a-z_]{1,40}$")
            ),
            "successful": bounded_int,
            "warmup": bounded_int,
            "workload": bounded_string,
        },
        path,
    )
