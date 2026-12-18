"""Phase 3 PostgreSQL investigation runner.

This process is opt-in. It refuses every database that is not the disposable
loopback cluster started by the orchestrator. It does not retry execution.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("AGENTSHIELD_INVESTIGATION_DIR", "/Users/jeet/Documents/AgentShield-phase3-investigation"))
DATA = Path(os.environ.get("AGENTSHIELD_INVESTIGATION_PGDATA", "/tmp/agentshield-phase3-pg"))
HOMEBREW_DATA = Path("/opt/homebrew/var/postgresql@16")
PG_BIN = Path("/opt/homebrew/opt/postgresql@16/bin")
PORT = 5433
DB_NAME = "agentshield_test"
DB_USER = "agentshield"
MARKER = "phase3-disposable-not-homebrew"
PYTHON = Path("/Users/jeet/Documents/AgentShield/benchmark/.venv/bin/python")

SKIP_PREFIXES = (
    "evidence/",
    "frontend/public/evidence/",
    "pitch-deck/",
    "video/",
    "benchmark/.venv/",
    "backend/.venv/",
    "frontend/node_modules/",
    "frontend/dist/",
    "benchmark/results/",
)


class InvestigationStop(RuntimeError):
    """Raised when a run must not continue into the next workload."""


def main() -> int:
    sys.path.insert(0, str(ROOT))
    if len(sys.argv) < 2:
        print("usage: investigation_phase3.py orchestrate|run")
        return 2
    if sys.argv[1] == "orchestrate":
        return orchestrate()
    if sys.argv[1] == "run":
        return run_child(sys.argv[2:])
    print("unknown_command")
    return 2


def orchestrate() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    _refuse_homebrew_target()
    password = _password()
    _start_cluster(password)
    identity = _identity(password)
    _require_identity(identity)
    _apply_migrations(password)
    _write_provenance()
    jobs = []
    for rep in (1, 2, 3):
        jobs.append({"case": "A", "rep": rep, "mode": "full", "concurrency": None, "pool": "null"})
    for rep in (1, 2, 3):
        jobs.append({"case": "B", "rep": rep, "mode": "payment", "concurrency": 2, "pool": "null"})
    for concurrency in (2, 8):
        for rep in (1, 2, 3):
            jobs.append({"case": "C", "rep": rep, "mode": "payment", "concurrency": concurrency, "pool": "queue"})
    for rep in (1, 2, 3):
        jobs.append({"case": "D", "rep": rep, "mode": "email", "concurrency": 2, "pool": "null"})
    jobs.append({"case": "E", "rep": 1, "mode": "full", "concurrency": None, "pool": "null"})
    jobs.append({"case": "F", "rep": 1, "mode": "faults", "concurrency": None, "pool": "null"})
    selected = {item.strip() for item in os.environ.get("AGENTSHIELD_INVESTIGATION_CASES", "A,B,C,D,E,F").split(",") if item.strip()}
    jobs = [job for job in jobs if job["case"] in selected]
    summaries = []
    stopped = None
    for job in jobs:
        label = f"{job['case']}-r{job['rep']}-c{job['concurrency'] or 'all'}-{job['pool']}"
        print(f"start {label}", flush=True)
        before = _identity(password)
        _require_identity(before)
        empty = _table_counts(password)
        if any(empty.values()):
            _truncate_application_tables(password)
            empty = _table_counts(password)
        destination = OUT / "runs" / label
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "identity-before.json").write_text(json.dumps(before, indent=2) + "\n")
        started = time.time()
        code = _spawn(job, destination)
        elapsed = round(time.time() - started, 3)
        after = _identity(password)
        _require_identity(after)
        counts = _table_counts(password)
        sessions_immediate = _other_sessions(password)
        time.sleep(0.5)
        sessions_settled = _other_sessions(password)
        (destination / "connections-after-exit.json").write_text(
            json.dumps({"immediate": sessions_immediate, "settled": sessions_settled}, indent=2) + "\n"
        )
        if any(counts.values()):
            _truncate_application_tables(password)
            cleanup = "truncated_after_run"
        else:
            cleanup = "empty"
        summary = {
            "label": label,
            "case": job["case"],
            "repetition": job["rep"],
            "mode": job["mode"],
            "concurrency": job["concurrency"],
            "pool": job["pool"],
            "exit_code": code,
            "elapsed_seconds": elapsed,
            "cleanup": cleanup,
            "empty_tables_do_not_prove_connections_released": True,
            "other_sessions_immediately_after_exit": sessions_immediate.get("other_sessions"),
            "other_sessions_after_settle": sessions_settled.get("other_sessions"),
            "tables_before": empty,
            "identity_data_directory": before.get("data_directory"),
            "postgres_version": before.get("version"),
        }
        report = _load_report(destination)
        if report is not None:
            summary["report"] = _payment_summary(report)
        summaries.append(summary)
        (OUT / "matrix-progress.json").write_text(json.dumps(summaries, indent=2) + "\n")
        print(f"done {label} exit={code} cleanup={cleanup} elapsed={elapsed}", flush=True)
        if (destination / "stop-reason.txt").exists():
            stopped = (destination / "stop-reason.txt").read_text().strip()
            break
    (OUT / "matrix-summary.json").write_text(json.dumps({"stopped": stopped, "runs": summaries}, indent=2) + "\n")
    _historical_latency()
    _regression(password)
    _hash_tree()
    print(f"investigation_dir={OUT}")
    print(f"stopped={stopped}")
    return 0 if stopped is None else 3


def run_child(argv: list[str]) -> int:
    job = json.loads(argv[0])
    destination = Path(argv[1])
    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / "backend"), str(ROOT / "sdk" / "src")]
    password = _password()
    url = _url(password)
    _reject_url(url)
    identity = _identity(password)
    _require_identity(identity)
    os.environ["BENCHMARK_POSTGRES_URL"] = url
    if os.environ.get("AGENTSHIELD_PHASE4_RECORD", "1") == "1":
        os.environ["AGENTSHIELD_INVESTIGATION"] = "1"
    else:
        os.environ.pop("AGENTSHIELD_INVESTIGATION", None)
    if os.environ.get("AGENTSHIELD_PHASE4_DIAGNOSTIC", "1") == "1":
        os.environ["AGENTSHIELD_DB_DIAGNOSTIC"] = "1"
    else:
        os.environ.pop("AGENTSHIELD_DB_DIAGNOSTIC", None)
    os.environ["AGENTSHIELD_INVESTIGATION_POOL"] = job["pool"]
    os.environ["GEMINI_ENABLED"] = "false"
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["SUPABASE_URL"] = ""
    os.environ["SUPABASE_KEY"] = ""
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("TEST_DATABASE_URL", None)
    from benchmark.isolation import apply_postgres
    from benchmark.postgres_url import validate_postgres_url

    validate_postgres_url(url)
    state = apply_postgres()
    stop_flag = threading.Event()
    samples: list[dict] = []
    monitor = threading.Thread(target=_monitor_loop, args=(password, stop_flag, samples), daemon=True)
    monitor.start()
    code = 1
    try:
        if job["mode"] == "faults":
            code = _run_faults(state, destination)
        elif job["mode"] == "full":
            code = _run_full(state, destination, job)
        else:
            code = _run_subset(state, destination, job)
    except Exception as exc:
        detail = exc.args[0] if exc.args and isinstance(exc.args[0], str) else type(exc).__name__
        if "://" in str(detail) or len(str(detail)) > 80:
            detail = type(exc).__name__
        (destination / "child-error.txt").write_text(str(detail) + "\n")
        code = 1
    finally:
        stop_flag.set()
        monitor.join(timeout=2)
    (destination / "pg-monitor.json").write_text(json.dumps(samples, indent=2) + "\n")
    _write_rows(destination)
    _write_notes(destination)
    return code


def _run_full(state, destination: Path, job: dict) -> int:
    import benchmark.performance as performance

    _install_hooks(destination)
    if job["pool"] == "queue":
        _patch_queue_pool(performance, state)
    return performance.run(state, str(destination))


def _run_subset(state, destination: Path, job: dict) -> int:
    import benchmark.performance as performance
    from benchmark.fixtures import Lab
    from benchmark.probes import InvocationProbe
    from benchmark.report import write_reports

    _install_hooks(destination)
    if job["pool"] == "queue":
        _patch_queue_pool(performance, state)
    probe = InvocationProbe()
    user_id = None
    workloads: list[dict] = []
    cleanup_ok = False
    lab = None
    try:
        checks = performance._prepare(state)
        from benchmark.protected import application
        import app.security.executor as executor

        application()
        probe.install(executor, "invoke")
        lab = Lab(probe)
        local = f"phase3-{uuid.uuid4().hex}"
        owner = lab.owner(local)
        user_id = performance._lookup_user(f"{local}@example.com")
        if job["mode"] == "payment":
            agent = lab.agent(owner, "perf-payment")
            lab.add_policy(owner, agent, name="approve-payment", tool="payments", action="charge", effect="REQUIRE_APPROVAL")
            tool, action, arguments, workload_id = "payments", "charge", performance.PAYMENT, "protected_execution_approved_payment"
            approved = True
        elif job["mode"] == "email":
            agent = lab.agent(owner, "perf-allow")
            lab.add_policy(owner, agent, name="allow-email", tool="email", action="send", effect="ALLOW")
            from benchmark.fixtures import EMAIL

            tool, action, arguments, workload_id = "email", "send", EMAIL, "protected_execution_email"
            approved = False
        else:
            raise InvestigationStop("unknown_subset")
        workloads.append(
            performance._protected_workload(
                workload_id,
                f"{tool}/{action}",
                owner,
                agent,
                tool,
                action,
                arguments,
                int(job["concurrency"]),
                probe,
                approved=approved,
            )
        )
        cleanup_ok = True
    except Exception as exc:
        detail = exc.args[0] if exc.args and isinstance(exc.args[0], str) else type(exc).__name__
        if "://" in str(detail) or len(str(detail)) > 80:
            detail = type(exc).__name__
        workloads.append({"id": "performance_run", "status": "inconclusive", "detail": detail})
        cleanup_ok = False
    finally:
        if lab is not None:
            lab.close()
        if probe.restored() is False:
            probe.restore()
        removed = performance._finish_database(state, user_id)
        cleanup_ok = cleanup_ok and removed and probe.restored()
    metadata = {}
    try:
        metadata = performance._metadata(state, {})
    except Exception:
        metadata = {}
    report = performance._report(state, {}, metadata, workloads, cleanup_ok)
    report["investigation"] = {
        "case": job["case"],
        "pool": job["pool"],
        "instrumentation": "opt-in per-request record plus one status query after the workload",
        "instrumentation_can_affect_timing": True,
        "retries_added": False,
    }
    password = ""
    from urllib.parse import urlparse

    from benchmark.fixtures import PASSWORD, SECRETS

    password = urlparse(state.url).password or ""
    write_reports(report, destination, [state.url, password, state.pepper, *SECRETS, PASSWORD])
    if not cleanup_ok or any(performance._hard_failure(item) for item in workloads):
        return 1
    return 0


def _install_hooks(destination: Path) -> None:
    import benchmark.performance as performance

    original_protected = performance._protected_workload
    original_blocked = performance._blocked_workload

    def protected(*args, **kwargs):
        start = len(performance._INVESTIGATION_ROWS)
        body = original_protected(*args, **kwargs)
        _stamp(performance._INVESTIGATION_ROWS[start:], body)
        _guard(destination, body)
        return body

    def blocked(*args, **kwargs):
        start = len(performance._INVESTIGATION_ROWS)
        body = original_blocked(*args, **kwargs)
        _stamp(performance._INVESTIGATION_ROWS[start:], body)
        _guard(destination, body)
        return body

    performance._protected_workload = protected
    performance._blocked_workload = blocked


def _stamp(rows: list[dict], body: dict) -> None:
    for row in rows:
        row["workload"] = body.get("id")
        row["concurrency"] = body.get("concurrency")
    try:
        _attach_stored_state(rows)
        _attach_notes(rows)
    except Exception as exc:
        for row in rows:
            row["reconciliation_error"] = type(exc).__name__


def _guard(destination: Path, body: dict) -> None:
    simulator = body.get("simulator") or {}
    attempts = simulator.get("measured_attempts")
    if body.get("simulator_mismatch"):
        _stop(destination, "simulator_mismatch")
    if body.get("id") == "blocked_files_execution" and attempts not in (None, 0):
        _stop(destination, "blocked_action_invoked_simulator")
    counts = body.get("http_counts") or {}
    if body.get("id") == "blocked_files_execution" and counts.get("200"):
        _stop(destination, "blocked_action_http_200")
    if isinstance(attempts, int) and attempts > int(body.get("successful") or 0) and body.get("kind") == "protected":
        _stop(destination, "simulator_attempts_exceed_http_success")


def _stop(destination: Path, reason: str) -> None:
    (destination / "stop-reason.txt").write_text(reason + "\n")
    raise InvestigationStop(reason)


def _attach_stored_state(rows: list[dict]) -> None:
    identifiers = []
    for row in rows:
        action_id = row.get("action_id")
        if isinstance(action_id, str):
            try:
                identifiers.append(uuid.UUID(action_id))
            except ValueError:
                continue
    if not identifiers:
        return
    from sqlalchemy import func, select

    from app.database.connection import SessionLocal
    from app.database.models import ActionRequest, AuditLog

    if SessionLocal is None:
        return
    with SessionLocal() as db:
        stored = db.execute(
            select(ActionRequest.id, ActionRequest.execution_status).where(ActionRequest.id.in_(identifiers))
        ).all()
        audits = db.execute(
            select(AuditLog.action_request_id, AuditLog.event_type, func.count())
            .where(AuditLog.action_request_id.in_(identifiers))
            .group_by(AuditLog.action_request_id, AuditLog.event_type)
        ).all()
    status_by_id = {str(action_id): status for action_id, status in stored}
    events: dict[str, list[str]] = {}
    for action_id, event_type, _count in audits:
        if isinstance(event_type, str) and len(event_type) <= 80 and "://" not in event_type:
            events.setdefault(str(action_id), []).append(event_type)
    for row in rows:
        action_id = row.get("action_id")
        row["stored_execution_status"] = status_by_id.get(action_id)
        row["audit_events"] = sorted(events.get(action_id, []))


def _attach_notes(rows: list[dict]) -> None:
    from app.database.diagnostics import snapshot

    phases: dict[str, list[str]] = {}
    sqlstates: dict[str, list[str]] = {}
    simulator_starts: dict[str, int] = {}
    for note in snapshot():
        action_id = note.get("action_id")
        if not action_id:
            continue
        phases.setdefault(action_id, []).append(note.get("phase", ""))
        if note.get("sqlstate"):
            sqlstates.setdefault(action_id, []).append(note["sqlstate"])
        if note.get("phase") == "simulator_start":
            simulator_starts[action_id] = simulator_starts.get(action_id, 0) + 1
    for row in rows:
        action_id = row.get("action_id")
        seen = phases.get(action_id, [])
        row["phases"] = seen
        row["sqlstate"] = sqlstates.get(action_id, [None])[-1]
        row["simulator_invocations"] = simulator_starts.get(action_id, 0)
        row["failure_stage"] = _stage(row.get("http"), seen)


def _stage(http: object, phases: list[str]) -> str:
    claimed = "claim_committed" in phases
    started = "simulator_start" in phases
    finished = "simulator_done" in phases
    if http == 200 and finished:
        return "completed"
    if not claimed:
        return "before_claim"
    if claimed and not started:
        return "after_claim_before_simulator"
    if started and not finished:
        return "during_simulator"
    if finished and http != 200:
        return "after_simulator"
    return "unclassified"


def _patch_queue_pool(performance, state) -> None:
    original = performance._prepare

    def prepared(current):
        checks = original(current)
        from sqlalchemy.orm import sessionmaker

        import app.database.connection as connection

        if connection.engine is not None:
            connection.engine.dispose()
        connection.engine = connection.engine_for_url(current.url)
        connection.SessionLocal = sessionmaker(bind=connection.engine, autoflush=False, autocommit=False)
        pool_name = type(connection.engine.pool).__name__
        if pool_name != "QueuePool":
            raise InvestigationStop("queue_pool_not_installed")
        checks["investigation_pool"] = pool_name
        checks["investigation_pool_size"] = 5
        checks["investigation_max_overflow"] = 2
        return checks

    performance._prepare = prepared
    if state.mode != "postgresql":
        raise InvestigationStop("postgres_mode_required")


def _write_rows(destination: Path) -> None:
    try:
        import benchmark.performance as performance
    except Exception:
        return
    path = destination / "requests.jsonl"
    with path.open("w") as handle:
        for row in performance._INVESTIGATION_ROWS:
            safe = {}
            for key, value in row.items():
                if key in {"latency_ms", "classification", "http", "action_id", "worker", "workload", "concurrency", "exception_class", "stored_execution_status", "audit_events", "phases", "sqlstate", "simulator_invocations", "failure_stage", "reconciliation_error"}:
                    safe[key] = value
            handle.write(json.dumps(safe, sort_keys=True) + "\n")


def _write_notes(destination: Path) -> None:
    try:
        from app.database.diagnostics import pool_facts, snapshot
        from app.database.connection import engine
    except Exception:
        return
    payload = {"notes": snapshot(), "pool": pool_facts(engine)}
    (destination / "db-notes.json").write_text(json.dumps(payload, indent=2) + "\n")


def _run_faults(state, destination: Path) -> int:
    import benchmark.performance as performance
    from benchmark.fixtures import Lab
    from benchmark.probes import InvocationProbe
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import OperationalError

    import app.database.connection as connection
    import app.security.executor as executor
    import httpx
    from agentshield import AgentShield, UncertainExecution
    from benchmark.protected import application

    checks = performance._prepare(state)
    probe = InvocationProbe()
    application()
    probe.install(executor, "invoke")
    lab = Lab(probe)
    results = []
    user_id = None
    try:
        local = f"fault-{uuid.uuid4().hex}"
        owner = lab.owner(local)
        user_id = performance._lookup_user(f"{local}@example.com")
        agent = lab.agent(owner, "fault-payment")
        lab.add_policy(owner, agent, name="approve-payment", tool="payments", action="charge", effect="REQUIRE_APPROVAL")
        app = application()

        def invoke_count() -> int:
            return int(probe.snapshot()["measured_attempts"])

        def one(action_id: str) -> dict:
            client = TestClient(app, raise_server_exceptions=False)
            response = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {agent.key}"})
            body = response.text[:240]
            exposed = any(token in body for token in ("OperationalError", "Traceback", "postgresql://", "password", agent.key))
            client.close()
            return {"http": response.status_code, "sensitive_exposed": exposed, "stored": _status(action_id), "simulator_attempts": invoke_count()}

        def fresh() -> str:
            probe.reset()
            probe.arm()
            action_id, _approval = performance._approved_action(owner, agent)
            return action_id

        action_id = fresh()
        original_session = connection.SessionLocal

        def broken_session():
            raise OperationalError("injected", {}, Exception("injected"))

        connection.SessionLocal = broken_session
        try:
            client = TestClient(app, raise_server_exceptions=False)
            response = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {agent.key}"})
            body = response.text[:240]
            first = {
                "http": response.status_code,
                "sensitive_exposed": any(token in body for token in ("OperationalError", "Traceback", "postgresql://", "password")),
                "simulator_attempts": invoke_count(),
            }
            client.close()
        finally:
            connection.SessionLocal = original_session
        first["stored"] = _status(action_id)
        first["name"] = "connection_failure_before_execution"
        first["artificial"] = True
        results.append(first)

        action_id = fresh()
        real_commit = executor._commit

        def fail_first(db):
            executor._commit = real_commit
            raise OperationalError("injected", {}, Exception("injected"))

        executor._commit = fail_first
        try:
            second = one(action_id)
        finally:
            executor._commit = real_commit
        second["name"] = "database_failure_before_claim_commit"
        second["artificial"] = True
        results.append(second)

        action_id = fresh()
        real_run = executor._run_simulator

        def fail_after_claim(db, action):
            raise OperationalError("injected", {}, Exception("injected"))

        executor._run_simulator = fail_after_claim
        try:
            third = one(action_id)
        finally:
            executor._run_simulator = real_run
        third["name"] = "database_failure_after_claim_before_simulator"
        third["artificial"] = True
        results.append(third)

        action_id = fresh()
        calls = {"n": 0}

        def fail_result(db):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OperationalError("injected", {}, Exception("injected"))
            return real_commit(db)

        executor._commit = fail_result
        try:
            fourth = one(action_id)
            fourth["repeat_http"] = one(action_id)["http"]
            fourth["simulator_attempts_after_repeat"] = invoke_count()
        finally:
            executor._commit = real_commit
        fourth["name"] = "database_failure_while_saving_simulator_result"
        fourth["artificial"] = True
        results.append(fourth)

        action_id = fresh()
        from app.tools.registry import REGISTRY

        spec = REGISTRY[("payments", "charge")]
        real_simulate = spec.simulate

        def explode(_arguments):
            raise RuntimeError("injected")

        spec.simulate = explode
        try:
            fifth = one(action_id)
            fifth["repeat_http"] = one(action_id)["http"]
            fifth["simulator_attempts_after_repeat"] = invoke_count()
        finally:
            spec.simulate = real_simulate
        fifth["name"] = "unexpected_simulator_exception"
        fifth["artificial"] = True
        results.append(fifth)

        action_id = fresh()
        barrier = threading.Barrier(2)
        found: list[int] = []

        def worker() -> None:
            barrier.wait(5)
            client = TestClient(app, raise_server_exceptions=False)
            response = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {agent.key}"})
            found.append(response.status_code)
            client.close()

        threads = [threading.Thread(target=worker), threading.Thread(target=worker)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        results.append(
            {
                "name": "concurrent_same_action",
                "artificial": False,
                "http": sorted(found),
                "stored": _status(action_id),
                "simulator_attempts": invoke_count(),
                "sensitive_exposed": False,
            }
        )

        action_id = fresh()
        spec.simulate = explode
        posts = {"execute": 0}

        real_request = httpx.Client.request

        def counted(self, method, url, **kwargs):
            if str(method).upper() == "POST" and str(url).rstrip("/").endswith("/execute"):
                posts["execute"] += 1
            return real_request(self, method, url, **kwargs)

        sdk_error = None
        httpx.Client.request = counted
        try:
            with AgentShield(agent.key, "http://127.0.0.1:9", agent_id=agent.id, _transport=httpx.ASGITransport(app=app)) as sdk:
                try:
                    sdk.execute(action_id)
                except UncertainExecution as exc:
                    sdk_error = type(exc).__name__
                except Exception as exc:
                    sdk_error = type(exc).__name__
        except Exception as exc:
            if sdk_error is None:
                sdk_error = type(exc).__name__
        finally:
            httpx.Client.request = real_request
            spec.simulate = real_simulate
        results.append(
            {
                "name": "sdk_execute_does_not_retry_uncertain_response",
                "artificial": True,
                "sdk_error": sdk_error,
                "execute_posts": posts["execute"],
                "stored": _status(action_id),
                "simulator_attempts": invoke_count(),
            }
        )
        (destination / "faults.json").write_text(json.dumps({"checks": checks, "results": results, "historical_evidence": False}, indent=2) + "\n")
        return 0
    finally:
        lab.close()
        if probe.restored() is False:
            probe.restore()
        performance._finish_database(state, user_id)


def _status(action_id: str) -> str | None:
    from sqlalchemy import select

    from app.database.connection import SessionLocal
    from app.database.models import ActionRequest

    if SessionLocal is None:
        return None
    with SessionLocal() as db:
        row = db.scalar(select(ActionRequest.execution_status).where(ActionRequest.id == uuid.UUID(action_id)))
    return None if row is None else str(row)


def _other_sessions(password: str) -> dict:
    """Count backends other than this check.

    An empty application table does not prove that those backends are gone.
    This count is taken from a separate process after the benchmark process exits.
    """
    import psycopg

    try:
        with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname=DB_NAME, connect_timeout=5) as conn:
            directory = conn.execute("SELECT current_setting('data_directory')").fetchone()
            if directory is None or directory[0] != str(DATA):
                return {"error_class": "identity_rejected"}
            count = conn.execute(
                """
                SELECT count(*)
                FROM pg_stat_activity
                WHERE datname = current_database()
                  AND pid <> pg_backend_pid()
                """
            ).fetchone()
            states = conn.execute(
                """
                SELECT COALESCE(state, 'unknown'), count(*)
                FROM pg_stat_activity
                WHERE datname = current_database()
                  AND pid <> pg_backend_pid()
                GROUP BY 1
                """
            ).fetchall()
    except Exception as exc:
        return {"error_class": type(exc).__name__}
    return {
        "other_sessions": int(count[0]) if count is not None else None,
        "states": {str(state): int(amount) for state, amount in states},
    }


def _monitor_loop(password: str, stop: threading.Event, sink: list[dict]) -> None:
    while not stop.is_set():
        try:
            sink.append(_monitor_sample(password))
        except Exception as exc:
            sink.append({"error_class": type(exc).__name__})
        stop.wait(1.0)


def _monitor_sample(password: str) -> dict:
    import psycopg

    with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname=DB_NAME, connect_timeout=3) as conn:
        identity = conn.execute(
            "SELECT current_database(), current_user, current_setting('data_directory')"
        ).fetchone()
        if identity is None or identity[0] != DB_NAME or identity[1] != DB_USER or identity[2] != str(DATA):
            raise RuntimeError("monitor_identity_rejected")
        row = conn.execute(
            """
            SELECT
              current_setting('max_connections'),
              (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()),
              (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND state = 'active'),
              (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND state = 'idle'),
              (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND state = 'idle in transaction'),
              (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type IS NOT NULL),
              (SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()),
              (SELECT xact_commit FROM pg_stat_database WHERE datname = current_database()),
              (SELECT xact_rollback FROM pg_stat_database WHERE datname = current_database()),
              (SELECT conflicts FROM pg_stat_database WHERE datname = current_database())
            """
        ).fetchone()
    keys = (
        "max_connections",
        "sessions",
        "active",
        "idle",
        "idle_in_transaction",
        "waiting",
        "deadlocks",
        "commits",
        "rollbacks",
        "conflicts",
    )
    return {key: int(value) for key, value in zip(keys, row, strict=True)}


def _spawn(job: dict, destination: Path) -> int:
    env = os.environ.copy()
    env["PYTHONPATH"] = "backend:sdk/src:."
    env["GEMINI_ENABLED"] = "false"
    env["GEMINI_API_KEY"] = ""
    env["SUPABASE_URL"] = ""
    env["SUPABASE_KEY"] = ""
    env.pop("DATABASE_URL", None)
    env.pop("TEST_DATABASE_URL", None)
    env.pop("BENCHMARK_POSTGRES_URL", None)
    completed = subprocess.run(
        [str(PYTHON), str(ROOT / "benchmark" / "investigation_phase3.py"), "run", json.dumps(job), str(destination)],
        cwd=ROOT,
        env=env,
        check=False,
        timeout=900,
    )
    return completed.returncode


def _start_cluster(password: str) -> None:
    if DATA.resolve() == HOMEBREW_DATA.resolve():
        raise SystemExit("refusing_homebrew_data_directory")
    if not (DATA / "PG_VERSION").exists():
        pwfile = OUT / "pwfile"
        pwfile.write_text(password + "\n")
        pwfile.chmod(0o600)
        subprocess.check_call(
            [
                str(PG_BIN / "initdb"),
                "-D",
                str(DATA),
                "-U",
                DB_USER,
                "--pwfile",
                str(pwfile),
                "--auth-local=scram-sha-256",
                "--auth-host=scram-sha-256",
                "--encoding=UTF8",
                "--locale=C",
            ]
        )
        pwfile.unlink()
    if _port_open():
        _set_comment(password)
        _require_identity(_identity(password))
        return
    log = open(OUT / "postgres.log", "ab")
    subprocess.Popen(
        [
            str(PG_BIN / "postgres"),
            "-D",
            str(DATA),
            "-c",
            "listen_addresses=127.0.0.1",
            "-c",
            "port=5433",
            "-c",
            f"unix_socket_directories={DATA}",
            "-c",
            "max_connections=100",
            "-c",
            "logging_collector=off",
            "-c",
            "log_statement=none",
            "-c",
            "log_min_duration_statement=-1",
            "-c",
            "log_min_error_statement=panic",
            "-c",
            "log_connections=off",
            "-c",
            "log_disconnections=off",
            "-c",
            "log_lock_waits=off",
        ],
        stdout=log,
        stderr=log,
        start_new_session=True,
    )
    for _ in range(50):
        if _port_open():
            break
        time.sleep(0.1)
    else:
        raise SystemExit("postgres_did_not_start")
    import psycopg

    with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname="postgres", connect_timeout=5, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)).fetchone()
        if exists is None:
            conn.execute(f"CREATE DATABASE {DB_NAME}")
        _set_comment(password)


def _set_comment(password: str) -> None:
    import psycopg

    with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname="postgres", connect_timeout=5, autocommit=True) as conn:
        directory = conn.execute("SELECT current_setting('data_directory')").fetchone()
        if directory is None or directory[0] != str(DATA):
            raise SystemExit("comment_target_rejected")
        conn.execute("COMMENT ON DATABASE agentshield_test IS 'phase3-disposable-not-homebrew'")


def _apply_migrations(password: str) -> None:
    import psycopg

    with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname=DB_NAME, connect_timeout=5, autocommit=True) as conn:
        identity = conn.execute("SELECT current_database(), current_setting('data_directory')").fetchone()
        if identity != (DB_NAME, str(DATA)):
            raise SystemExit("migration_target_rejected")
        present = conn.execute("SELECT to_regclass('public.users')").fetchone()
        if present and present[0]:
            return
    env = os.environ.copy()
    env["PGPASSWORD"] = password
    for name in (
        "0001_initial_schema.sql",
        "0002_auth_hardening.sql",
        "0003_tool_execution.sql",
        "0004_production_indexes.sql",
    ):
        subprocess.check_call(
            [
                str(PG_BIN / "psql"),
                "-h",
                "127.0.0.1",
                "-p",
                str(PORT),
                "-U",
                DB_USER,
                "-d",
                DB_NAME,
                "-v",
                "ON_ERROR_STOP=1",
                "-q",
                "-f",
                str(ROOT / "backend" / "migrations" / name),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
        )


def _identity(password: str) -> dict:
    import psycopg

    with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname=DB_NAME, connect_timeout=5) as conn:
        row = conn.execute(
            """
            SELECT current_database(), current_user, inet_server_addr()::text, inet_server_port(),
                   current_setting('data_directory'), current_setting('listen_addresses'), version(),
                   (SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = current_database())
            """
        ).fetchone()
    keys = ("database", "user", "address", "port", "data_directory", "listen_addresses", "version", "marker")
    return {key: value for key, value in zip(keys, row, strict=True)}


def _require_identity(identity: dict) -> None:
    if identity.get("database") != DB_NAME or identity.get("user") != DB_USER:
        raise SystemExit("unexpected_database_identity")
    if not str(identity.get("address", "")).startswith("127.0.0.1") or int(identity.get("port") or 0) != PORT:
        raise SystemExit("unexpected_listener")
    if identity.get("data_directory") != str(DATA):
        raise SystemExit("unexpected_data_directory")
    if identity.get("listen_addresses") != "127.0.0.1":
        raise SystemExit("unexpected_listen_addresses")
    if identity.get("marker") != MARKER:
        raise SystemExit("unexpected_database_marker")
    if "16.16" not in str(identity.get("version")):
        raise SystemExit("unexpected_postgres_version")
    if "supabase" in str(identity.get("version")).lower():
        raise SystemExit("supabase_rejected")


def _table_counts(password: str) -> dict[str, int]:
    import psycopg

    names = (
        "users",
        "agents",
        "policies",
        "action_requests",
        "approvals",
        "audit_logs",
        "agent_credentials",
        "user_sessions",
        "benchmark_results",
    )
    counts = {}
    with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname=DB_NAME, connect_timeout=5) as conn:
        identity = conn.execute("SELECT current_setting('data_directory')").fetchone()
        if identity is None or identity[0] != str(DATA):
            raise SystemExit("count_target_rejected")
        for name in names:
            counts[name] = int(conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0])
    return counts


def _truncate_application_tables(password: str) -> None:
    import psycopg

    _require_identity(_identity(password))
    with psycopg.connect(host="127.0.0.1", port=PORT, user=DB_USER, password=password, dbname=DB_NAME, connect_timeout=5, autocommit=True) as conn:
        conn.execute(
            "TRUNCATE users, agents, policies, action_requests, approvals, audit_logs, agent_credentials, user_sessions, benchmark_results RESTART IDENTITY CASCADE"
        )


def _password() -> str:
    path = OUT / "pgpass"
    if path.exists():
        parts = path.read_text().strip().split(":")
        return parts[-1]
    OUT.mkdir(parents=True, exist_ok=True)
    password = secrets.token_hex(24)
    path.write_text(f"127.0.0.1:{PORT}:*:{DB_USER}:{password}\n")
    path.chmod(0o600)
    return password


def _url(password: str) -> str:
    return f"postgresql://{DB_USER}:{quote(password)}@127.0.0.1:{PORT}/{DB_NAME}"


def _reject_url(url: str) -> None:
    lowered = url.lower()
    if "supabase" in lowered or "sslmode" in lowered:
        raise SystemExit("rejected_url")
    if "@127.0.0.1:5433/agentshield_test" not in url and "@localhost:5433/agentshield_test" not in url:
        raise SystemExit("rejected_url")


def _port_open() -> bool:
    import socket

    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.2):
            return True
    except OSError:
        return False


def _refuse_homebrew_target() -> None:
    if DATA.resolve() == HOMEBREW_DATA.resolve():
        raise SystemExit("refusing_homebrew_data_directory")
    if _port_open():
        password = _password() if (OUT / "pgpass").exists() else ""
        if not password:
            raise SystemExit("port_5433_already_open")
        identity = _identity(password)
        if identity.get("data_directory") != str(DATA) or not str(identity.get("address", "")).startswith("127.0.0.1"):
            raise SystemExit("port_5433_belongs_to_another_server")


def _write_provenance() -> None:
    fingerprint, files = _fingerprint()
    diff = subprocess.check_output(["git", "diff", "--", ".", ":!pitch-deck", ":!video"], cwd=ROOT, text=True)
    status = subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True)
    redacted, secrets_found = _redact(diff + "\n" + status)
    if secrets_found:
        (OUT / "secret-scan.txt").write_text("secret_pattern_redacted\n")
    else:
        (OUT / "secret-scan.txt").write_text("no_secret_pattern_in_tracked_diff\n")
    (OUT / "worktree.diff").write_text(redacted)
    (OUT / "git-status.txt").write_text(status)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dataset = ROOT / "evidence" / "dataset" / "security-dataset-fingerprint.json"
    payload = {
        "head": head,
        "branch": subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, text=True).strip(),
        "investigation_fingerprint": fingerprint,
        "investigation_file_count": len(files),
        "fingerprint_algorithm": "sha256 of sorted git-tracked and untracked source paths plus file bytes, excluding evidence exports, virtual environments, node_modules, dist, benchmark results, pitch-deck, and video",
        "historical_fingerprint_algorithm": "benchmark/runner.py _fingerprint hashes every benchmark/*.py except tests and __pycache__, including benchmark/.venv when that directory exists. This investigation does not rewrite that algorithm or any historical fingerprint.",
        "dataset_fingerprint_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
        "dirty": bool(status.strip()),
        "instrumentation_can_affect_timing": True,
        "timing_note": "Each recorded execution request appends one in-memory dictionary when AGENTSHIELD_PHASE4_RECORD=1. After the workload, one status query and one audit-group query run. A monitor connection samples pg_stat once per second when diagnostics are enabled. None of these steps add a retry or change a transaction boundary. They can change timing relative to the historical process. Empty application tables do not prove database connections were released; other_sessions_after_exit is a separate count taken after the benchmark process exits.",
    }
    (OUT / "provenance.json").write_text(json.dumps(payload, indent=2) + "\n")
    (OUT / "source-files.txt").write_text("\n".join(files) + "\n")


def _fingerprint() -> tuple[str, list[str]]:
    listed = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    paths = [item.decode() for item in listed.split(b"\0") if item]
    status = subprocess.check_output(["git", "status", "--porcelain", "-z"], cwd=ROOT)
    extra = []
    parts = status.split(b"\0")
    index = 0
    while index < len(parts):
        part = parts[index]
        if not part:
            index += 1
            continue
        if part.startswith(b"?? "):
            extra.append(part[3:].decode())
        index += 1
    chosen = []
    for rel in paths + extra:
        if rel.endswith("/") or _skipped(rel):
            continue
        if not (ROOT / rel).is_file():
            continue
        chosen.append(rel)
    chosen = sorted(set(chosen))
    digest = hashlib.sha256()
    for rel in chosen:
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update((ROOT / rel).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest(), chosen


def _skipped(rel: str) -> bool:
    if rel.startswith(SKIP_PREFIXES):
        return True
    return any(part in rel.split("/") for part in (".venv", "__pycache__", "node_modules"))


def _redact(text: str) -> tuple[str, bool]:
    found = False
    lines = []
    for line in text.splitlines():
        lowered = line.lower()
        if any(token in lowered for token in ("postgres://", "postgresql://", "supabase", "api_key", "password=", "bearer ", "ash_agent_", "ash_user_")):
            lines.append("[redacted]")
            found = True
        else:
            lines.append(line)
    return "\n".join(lines) + "\n", found


def _historical_latency() -> None:
    from benchmark.stats import nearest_rank

    root = ROOT / "evidence" / "performance" / "historical-failures"
    rows = []
    for path in sorted(root.glob("*.json")):
        data = json.loads(path.read_text())
        for workload in data.get("workloads") or []:
            if workload.get("id") != "protected_execution_approved_payment" or workload.get("concurrency") != 2:
                continue
            samples = workload.get("samples_ms") or []
            classes = workload.get("sample_classifications") or []
            paired = list(zip(samples, classes, strict=False))
            successful = [value for value, label in paired if label == "success" and isinstance(value, (int, float))]
            all_values = [value for value in samples if isinstance(value, (int, float))]
            rows.append(
                {
                    "run_id": data.get("run_id"),
                    "http_counts": workload.get("http_counts"),
                    "simulator": workload.get("simulator"),
                    "simulator_mismatch": workload.get("simulator_mismatch"),
                    "all_median": nearest_rank(all_values, 50),
                    "all_p95": nearest_rank(all_values, 95),
                    "all_p99": nearest_rank(all_values, 99),
                    "success_median": nearest_rank(successful, 50),
                    "git_commit": (data.get("git") or {}).get("commit"),
                    "git_dirty": (data.get("git") or {}).get("dirty"),
                    "pool_class": (data.get("metadata") or {}).get("pool_class"),
                    "database_version": (data.get("metadata") or {}).get("database_version"),
                }
            )
    (OUT / "historical-latency.json").write_text(json.dumps(rows, indent=2) + "\n")


def _payment_summary(report: dict) -> dict:
    from benchmark.stats import nearest_rank

    selected = []
    for workload in report.get("workloads") or []:
        if workload.get("id") not in {"protected_execution_approved_payment", "protected_execution_email", "blocked_files_execution"}:
            continue
        samples = [value for value in (workload.get("samples_ms") or []) if isinstance(value, (int, float))]
        classes = workload.get("sample_classifications") or []
        successful = [
            value
            for value, label in zip(workload.get("samples_ms") or [], classes, strict=False)
            if label == "success" and isinstance(value, (int, float))
        ]
        elapsed = workload.get("elapsed_seconds") or 0
        selected.append(
            {
                "id": workload.get("id"),
                "concurrency": workload.get("concurrency"),
                "status": workload.get("status"),
                "attempted": workload.get("attempted"),
                "successful": workload.get("successful"),
                "failed": workload.get("failed"),
                "inconclusive": workload.get("inconclusive"),
                "http_counts": workload.get("http_counts"),
                "simulator": workload.get("simulator"),
                "simulator_mismatch": workload.get("simulator_mismatch"),
                "all_median": nearest_rank(samples, 50),
                "all_p95": nearest_rank(samples, 95),
                "all_p99": nearest_rank(samples, 99),
                "success_median": nearest_rank(successful, 50),
                "success_p95": nearest_rank(successful, 95),
                "success_p99": nearest_rank(successful, 99),
                "throughput_per_second": (len(samples) / elapsed) if elapsed else None,
            }
        )
    return {
        "run_id": report.get("run_id"),
        "cleanup_succeeded": (report.get("cleanup") or {}).get("succeeded") if isinstance(report.get("cleanup"), dict) else report.get("cleanup"),
        "pool_class": (report.get("metadata") or {}).get("pool_class"),
        "workloads": selected,
    }


def _load_report(destination: Path) -> dict | None:
    for path in sorted(destination.glob("*.json")):
        if path.name in {"identity-before.json", "pg-monitor.json", "db-notes.json", "faults.json"}:
            continue
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "workloads" in data:
            return data
    return None


def _regression(password: str) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = "backend:sdk/src:."
    env["GEMINI_ENABLED"] = "false"
    env.pop("TEST_DATABASE_URL", None)
    commands = [
        [str(PYTHON), "-m", "pytest", "-q", "benchmark/tests/test_evidence_package.py", "benchmark/tests/test_concurrency.py"],
        [str(PYTHON), "-m", "pytest", "-q", "sdk/tests/test_client.py"],
        [str(PYTHON), "-m", "pytest", "-q", "backend/tests/test_execution.py"],
        [str(PYTHON), "-m", "pytest", "-q", "backend/tests/test_postgres_integration.py", "backend/tests/test_postgres_session_timeouts.py"],
    ]
    pg_env = env.copy()
    pg_env["TEST_DATABASE_URL"] = _url(password)
    logs = []
    for index, command in enumerate(commands):
        use_env = pg_env if index == 3 else env
        completed = subprocess.run(command, cwd=ROOT, env=use_env, text=True, capture_output=True, check=False)
        text = _redact(completed.stdout + "\n" + completed.stderr)[0]
        name = f"pytest-{index}.log"
        (OUT / name).write_text(text)
        logs.append({"command": command[-4:], "exit": completed.returncode, "log": name})
    verify = subprocess.run([str(PYTHON), "evidence/verify.py"], cwd=ROOT, env=env, text=True, capture_output=True, check=False)
    (OUT / "verify.log").write_text(_redact(verify.stdout + "\n" + verify.stderr)[0])
    logs.append({"command": ["evidence/verify.py"], "exit": verify.returncode})
    (OUT / "regression.json").write_text(json.dumps(logs, indent=2) + "\n")


def _hash_tree() -> None:
    lines = []
    for path in sorted(OUT.rglob("*")):
        if not path.is_file():
            continue
        if path.name in {"pgpass", "pwfile"}:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(OUT)}")
    (OUT / "SHA256SUMS").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
