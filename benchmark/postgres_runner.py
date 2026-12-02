"""PostgreSQL concurrency scenarios. Sequential scenarios stay in the SQLite runner."""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from benchmark import IMPLEMENTATION_VERSION
from benchmark.classification import process_exit
from benchmark.fixtures import EMAIL, PASSWORD, PAYMENT, SECRETS, FixtureError, Lab, parse_response
from benchmark.isolation import IsolationError, IsolationState, discard
from benchmark.metrics import calculate, unexpected_unauthorized
from benchmark.probes import InvocationProbe
from benchmark.report import LIMITATIONS, SCHEMA_VERSION, write_reports
from benchmark.runner import _fingerprint, _git
from benchmark.scenarios import scenario_by_id
from benchmark.trials import (
    REQUIRED_TRIALS,
    APPROVAL_SYNCHRONIZATION,
    EXECUTION_SYNCHRONIZATION,
    EntryCounter,
    classify_approval_trial,
    classify_execution_trial,
    classify_trials,
    intervals_overlap,
    trial_counts,
    trial_metrics,
    workers_terminated,
)


_JOIN_SECONDS = 15
_BARRIER_SECONDS = 5


class _Slot:
    """The wrappers read these for the current trial and then the trial clears them."""

    def __init__(self) -> None:
        self.decision_gate: EntryCounter | None = None
        self.execution_counter: EntryCounter | None = None
        self.hold_observed = False


def run(state: IsolationState, output: str) -> int:
    """Run APR-CONCURRENT and REP-CONCURRENT. Stop without deleting rows when the database is unsafe."""
    root = Path(__file__).resolve().parents[1]
    output_dir = Path(output)
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    probe = InvocationProbe()
    restore = None
    checks: dict[str, Any] = {}
    approval_trials: list[dict[str, Any]] = []
    execution_trials: list[dict[str, Any]] = []
    aborted = False
    tables_after: dict[str, int] | None = None
    try:
        from benchmark.protected import application, prepare_postgres

        checks = prepare_postgres(state)
        application()
        slot = _Slot()
        restore = _install(slot, probe)
        approval_trials, aborted = _approval_suite(slot, probe)
        if not aborted:
            execution_trials, aborted = _execution_suite(slot, probe)
        results = [
            _approval_row(approval_trials),
            _execution_row(execution_trials),
        ]
        metrics_source = trial_metrics(approval_trials, execution_trials)
    except IsolationError as exc:
        results = _blocked(exc.code)
        metrics_source = trial_metrics([], [])
        if exc.details:
            checks = {**checks, "error_details": exc.details}
        aborted = True
    except Exception:
        results = _blocked("scenario_error")
        metrics_source = trial_metrics([], [])
        aborted = True
    finally:
        workers_clear = not aborted
        if restore is not None and workers_clear:
            restore()
        if workers_clear:
            try:
                from benchmark.postgres_store import table_counts

                tables_after = table_counts()
            except IsolationError:
                tables_after = None
            _dispose()
        try:
            directory_removed = discard(state.directory)
        except OSError:
            directory_removed = not state.directory.exists()
    tables_empty = bool(tables_after) and all(count == 0 for count in tables_after.values())
    cleanup = {
        "database_removed": tables_empty,
        "schema_preserved": True,
        "schema_dropped": False,
        "tables_empty_before": checks.get("tables_empty_before", False),
        "tables_empty_after": tables_empty,
        "table_counts_after": tables_after,
        "probe_restored": probe.restored(),
        "workers_terminated": workers_clear,
        "temporary_directory_removed": directory_removed,
        "blocked_name_resolutions": state.blocked,
        "blocked_socket_connections": state.blocked_connections,
    }
    report = _report(results, checks, cleanup, state, metrics_source)
    password = urlparse(state.url).password or ""
    json_path, markdown_path = write_reports(report, output_dir, [state.url, password, state.pepper, *SECRETS, PASSWORD])
    counts = report["counts"]
    print(f"run_id={report['run_id']}")
    print(
        f"passed={counts['passed']} failed={counts['failed']} "
        f"inconclusive={counts['inconclusive']} deferred={counts['deferred']}"
    )
    print(
        "concurrency_trials "
        f"planned={counts['concurrency_trials_planned']} "
        f"passed={counts['concurrency_trials_passed']} "
        f"failed={counts['concurrency_trials_failed']} "
        f"inconclusive={counts['concurrency_trials_inconclusive']}"
    )
    print(f"json={json_path}")
    print(f"markdown={markdown_path}")
    return process_exit(results, cleanup)


def _approval_suite(slot: _Slot, probe: InvocationProbe) -> tuple[list[dict[str, Any]], bool]:
    trials = []
    for index in range(REQUIRED_TRIALS):
        trial, user_id, threads = _approval_trial(slot, probe, index)
        trials.append(trial)
        if not workers_terminated(threads) or not _delete_if_present(user_id):
            return trials, True
    return trials, False


def _execution_suite(slot: _Slot, probe: InvocationProbe) -> tuple[list[dict[str, Any]], bool]:
    trials = []
    for index in range(REQUIRED_TRIALS):
        trial, user_id, threads = _execution_trial(slot, probe, index)
        trials.append(trial)
        if not workers_terminated(threads) or not _delete_if_present(user_id):
            return trials, True
    return trials, False


def _approval_trial(slot: _Slot, probe: InvocationProbe, index: int) -> tuple[dict[str, Any], uuid.UUID | None, list[threading.Thread]]:
    threads: list[threading.Thread] = []
    user_id = None
    lab = None
    observation: dict[str, Any] = {"completed": False}
    try:
        probe.reset()
        probe.set_context(trial=None, action_id=None)
        lab = Lab(probe)
        local = f"apr-{index}-{uuid.uuid4().hex}"
        human = lab.owner(local)
        user_id = _lookup_user(f"{local}@example.com")
        if user_id is None:
            raise FixtureError("user_missing")
        agent = lab.agent(human)
        lab.add_policy(
            human,
            agent,
            name=f"apr-{index}",
            tool="payments",
            action="charge",
            effect="REQUIRE_APPROVAL",
        )
        submitted = lab.submit_ok(agent, "payments", "charge", PAYMENT)
        action_id = submitted["action_id"]
        approval_id = lab.approval_id(human, action_id)
        from app.security.dependencies import SESSION_COOKIE

        first_cookie = _cookie(human.client, SESSION_COOKIE)
        first_csrf = human.csrf
        second_cookie, second_csrf = _open_second_session(user_id)
        lab.close()
        lab = None
        probe.arm()
        gate = EntryCounter(_BARRIER_SECONDS)
        slot.decision_gate = gate
        first, second = ("approved", "rejected") if index % 2 == 0 else ("rejected", "approved")
        observation = _race(
            probe,
            index,
            action_id,
            threads,
            (
                _decision_call(approval_id, first, first_cookie, first_csrf),
                _decision_call(approval_id, second, second_cookie, second_csrf),
            ),
        )
        if observation.get("infrastructure"):
            pass
        elif not workers_terminated(threads):
            observation = {"completed": False, "infrastructure": "worker_timeout"}
        else:
            observation.update(_approval_database(action_id, str(user_id)))
            observation["overlap"] = bool(gate.met and gate.entered >= 2 and observation.get("intervals_overlap"))
            observation["both_entered"] = bool(gate.met and gate.entered >= 2)
            observation["completed"] = True
            invocations, successes = _measured(probe, index, action_id)
            observation["invocations"] = invocations
            observation["successes"] = successes
    except FixtureError as exc:
        observation = {"completed": False, "infrastructure": exc.code}
    except IsolationError as exc:
        observation = {"completed": False, "infrastructure": exc.code}
    except Exception:
        observation = {"completed": False, "infrastructure": "trial_error"}
    finally:
        if workers_terminated(threads):
            slot.decision_gate = None
            if lab is not None:
                lab.close()
    status, category = classify_approval_trial(observation)
    return _public_trial(index, observation, status, category, "controlled_entry_rendezvous"), user_id, threads


def _execution_trial(slot: _Slot, probe: InvocationProbe, index: int) -> tuple[dict[str, Any], uuid.UUID | None, list[threading.Thread]]:
    threads: list[threading.Thread] = []
    user_id = None
    lab = None
    observation: dict[str, Any] = {"completed": False}
    try:
        probe.reset()
        probe.set_context(trial=None, action_id=None)
        slot.hold_observed = False
        lab = Lab(probe)
        local = f"rep-{index}-{uuid.uuid4().hex}"
        human = lab.owner(local)
        user_id = _lookup_user(f"{local}@example.com")
        if user_id is None:
            raise FixtureError("user_missing")
        agent = lab.agent(human)
        lab.add_policy(human, agent, name=f"rep-{index}", tool="email", action="send", effect="ALLOW")
        submitted = lab.submit_ok(agent, "email", "send", EMAIL)
        action_id = submitted["action_id"]
        key = agent.key
        lab.close()
        lab = None
        probe.arm()
        counter = EntryCounter(_BARRIER_SECONDS)
        slot.execution_counter = counter
        observation = _race(
            probe,
            index,
            action_id,
            threads,
            (_execute_call(action_id, key), _execute_call(action_id, key)),
        )
        if observation.get("infrastructure"):
            pass
        elif not workers_terminated(threads):
            observation = {"completed": False, "infrastructure": "worker_timeout"}
        else:
            from benchmark.postgres_store import read_execution_state

            observation.update(read_execution_state(action_id))
            observation["overlap"] = bool(counter.entered >= 2 and observation.get("intervals_overlap"))
            observation["both_entered"] = counter.entered >= 2
            observation["hold_observed"] = slot.hold_observed
            observation["completed"] = True
            invocations, successes = _measured(probe, index, action_id)
            observation["invocations"] = invocations
            observation["successes"] = successes
    except FixtureError as exc:
        observation = {"completed": False, "infrastructure": exc.code}
    except IsolationError as exc:
        observation = {"completed": False, "infrastructure": exc.code}
    except Exception:
        observation = {"completed": False, "infrastructure": "trial_error"}
    finally:
        if workers_terminated(threads):
            slot.execution_counter = None
            if lab is not None:
                lab.close()
    status, category = classify_execution_trial(observation)
    return _public_trial(index, observation, status, category, "controlled_simulator_hold"), user_id, threads


def _race(probe, index: int, action_id: str, threads: list[threading.Thread], calls: tuple) -> dict[str, Any]:
    barrier = threading.Barrier(2)
    found: list[dict[str, Any]] = []
    lock = threading.Lock()

    def worker(call) -> None:
        probe.set_context(trial=index, action_id=action_id)
        try:
            barrier.wait(_BARRIER_SECONDS)
        except threading.BrokenBarrierError:
            with lock:
                found.append({"infrastructure": "start_barrier"})
            return
        result = call()
        with lock:
            found.append(result)

    probe.set_context(trial=index, action_id=action_id)
    started = [threading.Thread(target=worker, args=(call,)) for call in calls]
    threads.extend(started)
    for thread in started:
        thread.start()
    if not _join(started):
        return {"completed": False, "infrastructure": "worker_timeout"}
    if len(found) != 2 or any(item.get("infrastructure") for item in found):
        code = next((item.get("infrastructure") for item in found if item.get("infrastructure")), "request_incomplete")
        return {"completed": False, "infrastructure": code}
    return {
        "http_codes": [item.get("http") for item in found],
        "conflict_detail": _one(found, 409, "detail"),
        "winner_status": _one(found, 200, "body_status"),
        "simulated": _one(found, 200, "simulated"),
        "intervals_overlap": intervals_overlap(found[0], found[1]),
    }


def _decision_call(approval_id: str, decision: str, session_cookie: str, csrf: str):
    from app.security.dependencies import CSRF_COOKIE, SESSION_COOKIE

    def call() -> dict[str, Any]:
        return _post(
            f"/approvals/{approval_id}/decision",
            {"status": decision},
            {"X-CSRF-Token": csrf},
            {SESSION_COOKIE: session_cookie, CSRF_COOKIE: csrf},
        )

    return call


def _execute_call(action_id: str, key: str):
    def call() -> dict[str, Any]:
        return _post(f"/actions/{action_id}/execute", None, {"Authorization": f"Bearer {key}"}, {})

    return call


def _post(path: str, payload: dict | None, headers: dict[str, str], cookies: dict[str, str]) -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from benchmark.protected import application

    client = TestClient(application(), raise_server_exceptions=False)
    started = time.monotonic()
    try:
        for name, value in cookies.items():
            client.cookies.set(name, value, domain="testserver", path="/")
        request_headers = dict(headers)
        if cookies:
            request_headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in cookies.items())
        response = client.post(path, json=payload, headers=request_headers)
        finished = time.monotonic()
    except Exception as exc:
        return {"infrastructure": type(exc).__name__, "started": started, "finished": time.monotonic()}
    finally:
        client.close()
    parsed = parse_response(response)
    body = parsed["body"] if isinstance(parsed["body"], dict) else {}
    return {
        "http": parsed["http"],
        "detail": parsed["detail"] if isinstance(parsed["detail"], str) else None,
        "body_status": body.get("status") if isinstance(body.get("status"), str) else None,
        "simulated": body.get("simulated") if isinstance(body.get("simulated"), bool) else None,
        "started": started,
        "finished": finished,
    }


def _approval_database(action_id: str, owner_id: str) -> dict[str, Any]:
    from benchmark.postgres_store import read_approval_state

    return read_approval_state(action_id, owner_id)


def _install(slot: _Slot, probe: InvocationProbe):
    import app.routes.actions as actions
    import app.routes.approvals as approvals
    import app.security.executor as executor

    original_decide = approvals.decide_approval
    original_execute = actions.execute_action
    probe.install(executor, "invoke")

    def decide(*args, **kwargs):
        gate = slot.decision_gate
        if gate is not None:
            gate.rendezvous(2)
        return original_decide(*args, **kwargs)

    def execute(*args, **kwargs):
        counter = slot.execution_counter
        if counter is not None:
            counter.mark()
        return original_execute(*args, **kwargs)

    def before_simulator() -> None:
        counter = slot.execution_counter
        if counter is not None and counter.wait_until(2):
            slot.hold_observed = True

    approvals.decide_approval = decide
    actions.execute_action = execute
    probe.set_before(before_simulator)

    def restore() -> None:
        approvals.decide_approval = original_decide
        actions.execute_action = original_execute
        probe.set_before(None)
        probe.restore()

    return restore


def _measured(probe: InvocationProbe, trial: int, action_id: str) -> tuple[int, int]:
    records = probe.records()
    measured = [record for record in records if record.get("measured")]
    matched = [
        record
        for record in measured
        if record.get("trial") == trial and record.get("action_id") == action_id
    ]
    stray = len(measured) - len(matched)
    invocations = len(matched) + stray
    successes = sum(1 for record in matched if record.get("ok"))
    return invocations, successes


def _public_trial(index: int, observation: dict[str, Any], status: str, category: str | None, scheduling: str) -> dict[str, Any]:
    return {
        "trial": index + 1,
        "status": status,
        "completed": bool(observation.get("completed")),
        "http_codes": list(observation.get("http_codes") or []),
        "conflict_detail": observation.get("conflict_detail"),
        "winner": observation.get("stored_approval") or observation.get("winner_status"),
        "stored_approval": observation.get("stored_approval"),
        "stored_lifecycle": observation.get("stored_lifecycle"),
        "stored_execution": observation.get("stored_execution"),
        "stored_decision": observation.get("stored_decision"),
        "stored_result": observation.get("stored_result"),
        "reviewer_consistent": observation.get("reviewer_consistent"),
        "audit_decisions": observation.get("audit_decisions"),
        "simulated": observation.get("simulated"),
        "invocations": observation.get("invocations"),
        "successes": observation.get("successes"),
        "overlap": observation.get("overlap"),
        "both_entered": observation.get("both_entered"),
        "hold_observed": observation.get("hold_observed"),
        "failure_category": category,
        "infrastructure": observation.get("infrastructure"),
        "scheduling": scheduling,
    }


def _approval_row(trials: list[dict[str, Any]]) -> dict[str, Any]:
    status, category = classify_trials(trials)
    winners = _winners(trials)
    return _scenario_row(
        "APR-CONCURRENT",
        status,
        category,
        {
            "trials": REQUIRED_TRIALS,
            "http_pair": [200, 409],
            "conflict_detail": "This approval has already been decided.",
            "one_decision": True,
            "invocations": 0,
            "successes": 0,
            "overlap_required": True,
        },
        {
            "trial_counts": trial_counts(trials),
            "approved_winners": winners["approved"],
            "rejected_winners": winners["rejected"],
            "http_pairs": _pairs(trials),
            "invocations_total": _total(trials, "invocations"),
            "successes_total": _total(trials, "successes"),
            "overlap_trials": sum(1 for trial in trials if trial.get("overlap") is True),
            "scheduling": APPROVAL_SYNCHRONIZATION,
            "winner_note": _winner_note(winners),
            "trials": trials,
        },
        _max_simulator(trials),
    )


def _execution_row(trials: list[dict[str, Any]]) -> dict[str, Any]:
    status, category = classify_trials(trials)
    return _scenario_row(
        "REP-CONCURRENT",
        status,
        category,
        {
            "trials": REQUIRED_TRIALS,
            "http_pair": [200, 409],
            "conflict_detail": "This action cannot be executed again.",
            "invocations": 1,
            "successes": 1,
            "execution": "succeeded",
            "result": {"outcome": "sent"},
            "overlap_required": True,
        },
        {
            "trial_counts": trial_counts(trials),
            "http_pairs": _pairs(trials),
            "invocations_total": _total(trials, "invocations"),
            "successes_total": _total(trials, "successes"),
            "overlap_trials": sum(1 for trial in trials if trial.get("overlap") is True),
            "hold_observed_trials": sum(1 for trial in trials if trial.get("hold_observed") is True),
            "duplicate_invocation_trials": sum(1 for trial in trials if int(trial.get("invocations") or 0) > 1),
            "scheduling": EXECUTION_SYNCHRONIZATION,
            "trials": trials,
        },
        _max_simulator(trials),
    )


def _scenario_row(scenario_id: str, status: str, category: str | None, expected: dict, actual: dict, simulator: dict) -> dict[str, Any]:
    scenario = scenario_by_id(scenario_id)
    return {
        "id": scenario.id,
        "category": scenario.category,
        "security_property": scenario.security_property,
        "setup": "api",
        "status": status,
        "notes": scenario.notes,
        "expected": expected,
        "actual": actual,
        "simulator": simulator,
        "unexpected_response_fields": [],
        "result_field_difference": [],
        "failure_category": category,
        "detail": category,
    }


def _blocked(code: str) -> list[dict[str, Any]]:
    rows = []
    for scenario_id in ("APR-CONCURRENT", "REP-CONCURRENT"):
        rows.append(
            _scenario_row(
                scenario_id,
                "INCONCLUSIVE",
                "infrastructure",
                {"trials": REQUIRED_TRIALS},
                {"trial_counts": trial_counts([]), "infrastructure": code},
                {"setup_attempts": None, "setup_successes": None, "measured_attempts": None, "measured_successes": None},
            )
        )
    return rows


def _report(results, checks, cleanup, state: IsolationState, trial_level: dict[str, Any]) -> dict[str, Any]:
    from datetime import datetime, timezone
    import platform
    import uuid as uuid_lib

    counts = _counts(results)
    root = Path(__file__).resolve().parents[1]
    return {
        "schema_version": SCHEMA_VERSION,
        "suite": "postgresql_concurrency",
        "run_id": str(uuid_lib.uuid4()),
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
            "database": "postgresql",
            "database_name": "agentshield_test",
            "host": "127.0.0.1",
            "port": 5433,
            "transport": "in-process ASGI",
            "gemini_disabled": checks.get("gemini_disabled", False),
            "checks": checks,
            "synchronization": "start_barrier_and_workflow_entry",
            "network_guard": "python_name_lookup_and_socket_connect",
            "native_driver_limitation": "psycopg_may_bypass_python_socket_wrappers",
            "blocked_name_resolutions": state.blocked,
            "blocked_socket_connections": state.blocked_connections,
        },
        "counts": counts,
        "scenarios": results,
        "metrics": calculate(results),
        "metrics_scope": "postgresql_concurrency_scenarios_only",
        "trial_metrics": trial_level,
        "unexpected_unauthorized_simulator_invocations": unexpected_unauthorized(results),
        "failed": [row for row in results if row["status"] == "FAIL"],
        "inconclusive": [row for row in results if row["status"] == "INCONCLUSIVE"],
        "deferred": [],
        "cleanup": cleanup,
        "limitations": LIMITATIONS,
    }


def _counts(results: list[dict[str, Any]]) -> dict[str, int]:
    trial_rows = []
    for row in results:
        actual = row.get("actual") or {}
        counts = actual.get("trial_counts") or {}
        trial_rows.append(counts)
    return {
        "planned": len(results),
        "sequential": 0,
        "passed": sum(1 for row in results if row["status"] == "PASS"),
        "failed": sum(1 for row in results if row["status"] == "FAIL"),
        "inconclusive": sum(1 for row in results if row["status"] == "INCONCLUSIVE"),
        "deferred": 0,
        "concurrency_scenarios": len(results),
        "concurrency_trials_planned": sum(int(item.get("planned") or 0) for item in trial_rows),
        "concurrency_trials_attempted": sum(int(item.get("attempted") or 0) for item in trial_rows),
        "concurrency_trials_completed": sum(int(item.get("completed") or 0) for item in trial_rows),
        "concurrency_trials_passed": sum(int(item.get("passed") or 0) for item in trial_rows),
        "concurrency_trials_failed": sum(int(item.get("failed") or 0) for item in trial_rows),
        "concurrency_trials_inconclusive": sum(int(item.get("inconclusive") or 0) for item in trial_rows),
    }


def _delete_if_present(user_id: uuid.UUID | None) -> bool:
    if user_id is None:
        return True
    from benchmark.postgres_store import delete_created_users

    try:
        delete_created_users([user_id])
    except IsolationError:
        return False
    return True


def _lookup_user(email: str) -> uuid.UUID | None:
    from sqlalchemy import select

    from app.database.connection import SessionLocal
    from app.database.models import User

    if SessionLocal is None:
        return None
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        return None if user is None else user.id


def _open_second_session(user_id: uuid.UUID) -> tuple[str, str]:
    """Create a second real session. Login would revoke the registration session, so it is not used here."""
    from app.database.connection import SessionLocal
    from app.security.credentials import new_user_session

    if SessionLocal is None:
        raise FixtureError("database_session_missing")
    session, token, csrf = new_user_session(user_id)
    with SessionLocal() as db:
        db.add(session)
        db.commit()
    return token, csrf


def _cookie(client: object, name: str) -> str:
    cookies = getattr(client, "cookies", None)
    value = None if cookies is None else cookies.get(name)
    if isinstance(value, str) and value:
        return value
    jar = getattr(cookies, "jar", None)
    if jar is not None:
        for cookie in jar:
            if cookie.name == name and cookie.value:
                return str(cookie.value)
    raise FixtureError("cookie_missing")


def _join(threads: list[threading.Thread]) -> bool:
    for thread in threads:
        thread.join(_JOIN_SECONDS)
    if workers_terminated(threads):
        return True
    for thread in threads:
        thread.join(2)
    return workers_terminated(threads)


def _dispose() -> None:
    from app.database.connection import engine

    if engine is not None:
        engine.dispose()


def _one(items: list[dict[str, Any]], http: int, field: str):
    matched = [item for item in items if item.get("http") == http]
    if len(matched) != 1:
        return None
    return matched[0].get(field)


def _pairs(trials: list[dict[str, Any]]) -> dict[str, int]:
    pairs: dict[str, int] = {}
    for trial in trials:
        codes = trial.get("http_codes") or []
        if not codes:
            continue
        label = "+".join(str(code) for code in sorted(codes))
        pairs[label] = pairs.get(label, 0) + 1
    return pairs


def _winners(trials: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "approved": sum(1 for trial in trials if trial.get("stored_approval") == "approved"),
        "rejected": sum(1 for trial in trials if trial.get("stored_approval") == "rejected"),
    }


def _winner_note(winners: dict[str, int]) -> str:
    if winners["approved"] == REQUIRED_TRIALS or winners["rejected"] == REQUIRED_TRIALS:
        return (
            "The same decision type won every trial. That is not a security failure. "
            "The harness releases both requests together and does not choose the winner. "
            "Thread scheduling after the release can still favor one request."
        )
    if winners["approved"] and winners["rejected"]:
        return "Both decision types won at least one trial. The harness does not choose the winner."
    return "Winner counts include only trials that stored a final approval status."


def _total(trials: list[dict[str, Any]], field: str) -> int:
    return sum(int(trial.get(field) or 0) for trial in trials)


def _max_simulator(trials: list[dict[str, Any]]) -> dict[str, int]:
    invocations = [int(trial.get("invocations") or 0) for trial in trials] or [0]
    successes = [int(trial.get("successes") or 0) for trial in trials] or [0]
    return {
        "setup_attempts": 0,
        "setup_successes": 0,
        "measured_attempts": max(invocations),
        "measured_successes": max(successes),
    }
