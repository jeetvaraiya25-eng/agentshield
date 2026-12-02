"""Run every planned scenario and write one JSON report and one Markdown report."""

from __future__ import annotations

import hashlib
import platform
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from benchmark import IMPLEMENTATION_VERSION
from benchmark.classification import judge, process_exit
from benchmark.fixtures import SECRETS
from benchmark.isolation import IsolationError, IsolationState, discard
from benchmark.metrics import calculate, unexpected_unauthorized
from benchmark.probes import InvocationProbe
from benchmark.report import LIMITATIONS, SCHEMA_VERSION, write_reports
from benchmark.scenarios import SCENARIOS, Scenario


_ACTUAL_FIELDS = (
    "http",
    "detail",
    "decision",
    "lifecycle",
    "execution",
    "approval",
    "invocations",
    "successes",
    "setup_invocations",
    "setup_successes",
    "result",
    "simulated",
    "execute_posts",
    "client_error",
    "approval_count",
    "mutated",
    "variants",
    "checks",
    "boundary",
)


def run(state: IsolationState, output: str) -> int:
    """Execute the sequential suite. Deferred scenarios are recorded and not run."""
    root = Path(__file__).resolve().parents[1]
    output_dir = Path(output)
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    safe_to_reset = False
    checks: dict[str, bool] = {}
    probe = InvocationProbe()
    results: list[dict[str, Any]]
    try:
        try:
            from benchmark.protected import prepare_application

            checks = prepare_application(state)
            safe_to_reset = True
            results = _execute(probe)
        except IsolationError as exc:
            results = _blocked_suite(exc.code)
        except Exception:
            results = _blocked_suite("scenario_error")
    finally:
        probe.restore()
        _close_database(safe_to_reset)
        try:
            database_removed = discard(state.directory)
        except OSError:
            database_removed = not state.directory.exists()
    cleanup = {
        "database_removed": database_removed,
        "probe_restored": probe.restored(),
        "blocked_name_resolutions": state.blocked,
        "blocked_socket_connections": state.blocked_connections,
    }
    report = _report(results, checks, cleanup, state)
    json_path, markdown_path = write_reports(report, output_dir, [state.pepper, *SECRETS])
    counts = report["counts"]
    print(f"run_id={report['run_id']}")
    print(
        f"passed={counts['passed']} failed={counts['failed']} "
        f"inconclusive={counts['inconclusive']} deferred={counts['deferred']}"
    )
    for name, metric in report["metrics"].items():
        print(f"{name} {metric['numerator']}/{metric['denominator']} {metric['percentage']}")
    print(f"unexpected_unauthorized_simulator_invocations={report['unexpected_unauthorized_simulator_invocations']['count']}")
    print(f"json={json_path}")
    print(f"markdown={markdown_path}")
    return process_exit(results, cleanup)


def _execute(probe: InvocationProbe) -> list[dict[str, Any]]:
    import app.security.executor as executor

    from benchmark.isolation import GuardError
    from benchmark.protected import reset_database
    from benchmark.steps import STEPS

    probe.install(executor, "invoke")
    results = []
    for scenario in SCENARIOS:
        if scenario.deferred:
            results.append(_scenario_row(scenario, "DEFERRED", None, None, None))
            continue
        procedure = STEPS.get(scenario.id)
        lab = None
        status = "INCONCLUSIVE"
        category = "missing_procedure"
        detail = "missing_procedure"
        actual = None
        try:
            if procedure is None:
                raise _Missing()
            reset_database()
            probe.reset()
            from benchmark.faults import restore_all
            from benchmark.rate_window import restore_test_profile

            probe.set_before(None)
            restore_all()
            restore_test_profile()
            from benchmark.fixtures import Lab

            lab = Lab(probe)
            actual = procedure(lab)
            status, category, detail = judge(scenario, actual)
        except _Missing:
            status, category, detail = "INCONCLUSIVE", "missing_procedure", "missing_procedure"
        except GuardError:
            status, category, detail = "INCONCLUSIVE", "network_blocked", "network_blocked"
        except ModuleNotFoundError as exc:
            status, category, detail = "INCONCLUSIVE", "scenario_error", f"ModuleNotFoundError:{exc.name}"
        except Exception as exc:
            from benchmark.fixtures import FixtureError

            if isinstance(exc, FixtureError):
                status, category, detail = "INCONCLUSIVE", "fixture_setup", exc.code
            else:
                status, category, detail = "INCONCLUSIVE", "scenario_error", type(exc).__name__
        finally:
            from benchmark.faults import restore_all
            from benchmark.rate_window import restore_test_profile

            probe.set_before(None)
            restore_all()
            restore_test_profile()
            if lab is not None:
                lab.close()
        results.append(_scenario_row(scenario, status, category, detail, actual, probe.snapshot()))
    return results


def _blocked_suite(code: str) -> list[dict[str, Any]]:
    return [
        _scenario_row(
            scenario,
            "DEFERRED" if scenario.deferred else "INCONCLUSIVE",
            None if scenario.deferred else "infrastructure",
            None if scenario.deferred else code,
            None,
        )
        for scenario in SCENARIOS
    ]


def _scenario_row(
    scenario: Scenario,
    status: str,
    category: str | None,
    detail: str | None,
    actual: dict | None,
    simulator: dict | None = None,
) -> dict[str, Any]:
    simulator = simulator or {
        "setup_attempts": None,
        "setup_successes": None,
        "measured_attempts": None,
        "measured_successes": None,
    }
    if actual is not None:
        simulator = {
            "setup_attempts": actual.get("setup_invocations", 0),
            "setup_successes": actual.get("setup_successes", 0),
            "measured_attempts": actual.get("invocations", 0),
            "measured_successes": actual.get("successes", 0),
        }
    return {
        "id": scenario.id,
        "category": scenario.category,
        "security_property": scenario.security_property,
        "setup": scenario.setup,
        "status": status,
        "notes": scenario.notes,
        "expected": _expected(scenario),
        "actual": _actual(actual),
        "simulator": simulator,
        "unexpected_response_fields": list(actual.get("unexpected_fields", [])) if actual else [],
        "result_field_difference": list(actual.get("result_field_difference", [])) if actual else [],
        "failure_category": category,
        "detail": detail,
    }


def _expected(scenario: Scenario) -> dict[str, Any]:
    if scenario.deferred:
        return {"deferred": True}
    view: dict[str, Any] = {
        "decision": scenario.expected_decision,
        "http": scenario.expected_http,
        "detail": scenario.expected_detail,
        "lifecycle": scenario.expected_lifecycle,
        "execution": scenario.expected_execution,
        "approval": scenario.expected_approval,
        "invocations": scenario.expected_invocations,
        "successes": scenario.expected_successes,
        "result": scenario.expected_result,
        "simulated": scenario.expected_simulated,
        "execute_posts": scenario.expected_execute_posts,
        "client_error": scenario.expected_client_error,
        "setup_invocations": scenario.expected_setup_invocations,
        "setup_successes": scenario.expected_setup_successes,
        "approval_count": scenario.expected_approval_count,
    }
    cleaned = {key: value for key, value in view.items() if value is not None}
    cleaned["invocations"] = scenario.expected_invocations
    cleaned["successes"] = scenario.expected_successes
    if scenario.variant_names:
        cleaned["variants"] = list(scenario.variant_names)
    if scenario.expect_no_mutation:
        cleaned["no_mutation"] = True
    return cleaned


def _actual(actual: dict | None) -> dict[str, Any] | None:
    if actual is None:
        return None
    return {key: actual.get(key) for key in _ACTUAL_FIELDS if key in actual}


def _report(
    results: list[dict[str, Any]],
    checks: dict[str, bool],
    cleanup: dict[str, Any],
    state: IsolationState,
) -> dict[str, Any]:
    counts = {
        "planned": len(results),
        "sequential": sum(1 for row in results if row["status"] != "DEFERRED"),
        "passed": sum(1 for row in results if row["status"] == "PASS"),
        "failed": sum(1 for row in results if row["status"] == "FAIL"),
        "inconclusive": sum(1 for row in results if row["status"] == "INCONCLUSIVE"),
        "deferred": sum(1 for row in results if row["status"] == "DEFERRED"),
    }
    root = Path(__file__).resolve().parents[1]
    return {
        "schema_version": SCHEMA_VERSION,
        "suite": "sqlite_sequential",
        "run_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": _git(root),
        "implementation_version": IMPLEMENTATION_VERSION,
        "source_fingerprint": _fingerprint(),
        "runtime": {
            "python": platform.python_version(),
            "operating_system": platform.system(),
            "os_release": platform.release(),
            "architecture": platform.machine(),
        },
        "environment": {
            "database": "sqlite",
            "transport": "in-process ASGI",
            "gemini_disabled": checks.get("gemini_disabled", False),
            "checks": checks,
            "network_guard": "python_name_lookup_and_socket_connect",
            "external_socket_connections": "prohibited",
            "blocked_name_resolutions": state.blocked,
            "blocked_socket_connections": state.blocked_connections,
        },
        "counts": counts,
        "scenarios": results,
        "metrics": calculate(results),
        "unexpected_unauthorized_simulator_invocations": unexpected_unauthorized(results),
        "failed": [row for row in results if row["status"] == "FAIL"],
        "inconclusive": [row for row in results if row["status"] == "INCONCLUSIVE"],
        "deferred": [row["id"] for row in results if row["status"] == "DEFERRED"],
        "cleanup": cleanup,
        "limitations": LIMITATIONS,
    }


def _close_database(safe_to_reset: bool) -> None:
    try:
        if safe_to_reset:
            from benchmark.protected import dispose_database

            dispose_database()
            return
        from app.database.connection import engine

        if engine is not None:
            engine.dispose()
    except Exception:
        return None


def _git(root: Path) -> dict[str, Any]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}
    return {"commit": commit, "dirty": bool(status.strip())}


def _fingerprint() -> str:
    root = Path(__file__).resolve().parent
    hasher = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        hasher.update(path.relative_to(root).as_posix().encode())
        hasher.update(path.read_bytes())
    return hasher.hexdigest()


class _Missing(Exception):
    """A sequential scenario has no procedure."""
