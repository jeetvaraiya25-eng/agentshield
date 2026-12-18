"""Performance workloads for the local benchmark runner.

Timed sections call the real policy engine, the real HTTP routes, or the real
registered simulator. Warm-up calls stay out of the latency distributions.
"""

from __future__ import annotations

import os
import platform
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from benchmark import IMPLEMENTATION_VERSION
from benchmark.fixtures import EMAIL, FILES, PASSWORD, PAYMENT, READ, SECRETS, FixtureError, Lab, parse_response
from benchmark.isolation import IsolationState, discard
from benchmark.probes import InvocationProbe
from benchmark.report import write_reports
from benchmark.runner import _fingerprint, _git
from benchmark.stats import expected_invocations, overhead, require_fresh_ids, split_warmup, summarize_samples


WARMUP = 10
SAMPLES = 100
EXECUTION_CONCURRENCY = (1, 2, 8)
JOIN_SECONDS = 180
_INVESTIGATION_ROWS: list[dict[str, Any]] = []

_TOOLS = (
    ("email", "send", EMAIL, "direct_email_send", "protected_execution_email", "email/send"),
    ("files", "delete", FILES, "direct_files_delete", "protected_execution_files", "files/delete"),
    ("database", "read", READ, "direct_database_read", "protected_execution_database_read", "database/read"),
    ("payments", "charge", PAYMENT, "direct_payments_charge", "protected_execution_approved_payment", "payments/charge"),
)

PERFORMANCE_LIMITATIONS = [
    "Performance samples use the local in-process ASGI transport. They do not measure public internet latency or production capacity.",
    "The direct simulator path validates arguments and calls the registered simulator. It does not authenticate, read a database, evaluate policy, claim execution, or write an audit event.",
    "The protected path includes that security and database work. The difference is not the cost of the policy engine alone.",
    "A large percentage overhead against a very fast simulator can still be a small number of milliseconds. Absolute overhead is the primary comparison.",
    "Relative overhead and the latency ratio are omitted when the direct median is below 0.001 milliseconds. At or above that threshold the ratio is reported, and it is not the cost of the policy engine alone.",
    "Successful-operation latency excludes failed and inconclusive samples. When failures occur, success-only latency can understate the caller experience.",
    "One hundred measured operations is a local sample, not a proof of production tail latency.",
    "SQLite and PostgreSQL results are reported separately and are not averaged.",
    "The simulator probe adds one wrapper call on both the direct and protected paths.",
    "Concurrent performance runs do not use the security benchmark's same-action waiting barrier.",
    "Python socket wrappers do not cover libpq. This is not an operating-system firewall.",
    "Gemini stayed disabled. No external email, payment, file deletion, or database read occurred.",
]


def run(state: IsolationState, output: str, *, primary_only: bool = False) -> int:
    """Measure one database. Return 1 when a workload fails or cleanup fails."""
    root = Path(__file__).resolve().parents[1]
    output_dir = Path(output)
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    probe = InvocationProbe()
    user_id = None
    workloads: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    metadata: dict[str, Any] = {}
    cleanup_ok = False
    lab = None
    try:
        checks = _prepare(state)
        metadata = _metadata(state, checks)
        from benchmark.protected import application

        application()
        import app.security.executor as executor

        probe.install(executor, "invoke")
        probe.set_before(None)
        lab = Lab(probe)
        local = f"perf-{uuid.uuid4().hex}"
        owner = lab.owner(local)
        user_id = _lookup_user(f"{local}@example.com")
        allow_agent = lab.agent(owner, "perf-allow")
        payment_agent = lab.agent(owner, "perf-payment")
        block_agent = lab.agent(owner, "perf-block")
        lab.add_policy(owner, allow_agent, name="allow-email", tool="email", action="send", effect="ALLOW")
        lab.add_policy(owner, allow_agent, name="allow-files", tool="files", action="delete", effect="ALLOW")
        lab.add_policy(owner, allow_agent, name="allow-read", tool="database", action="read", effect="ALLOW")
        lab.add_policy(
            owner,
            payment_agent,
            name="approve-payment",
            tool="payments",
            action="charge",
            effect="REQUIRE_APPROVAL",
        )
        lab.add_policy(owner, block_agent, name="block-files", tool="files", action="delete", effect="BLOCK")
        levels = (1,) if primary_only else EXECUTION_CONCURRENCY
        workloads.extend(_policy_workloads())
        workloads.append(_submission_workload(allow_agent))
        workloads.append(_workflow_workload(allow_agent, probe))
        workloads.append(_approval_workload(owner, payment_agent))
        workloads.append(_blocked_workload(block_agent, probe))
        for tool, action, arguments, direct_id, protected_id, group in _TOOLS:
            agent = payment_agent if tool == "payments" else allow_agent
            for concurrency in levels:
                workloads.append(_direct_workload(direct_id, group, tool, action, arguments, concurrency, probe))
                workloads.append(
                    _protected_workload(
                        protected_id,
                        group,
                        owner,
                        agent,
                        tool,
                        action,
                        arguments,
                        concurrency,
                        probe,
                        approved=tool == "payments",
                    )
                )
        cleanup_ok = True
    except Exception as exc:
        detail = exc.args[0] if exc.args and isinstance(exc.args[0], str) else type(exc).__name__
        if not isinstance(detail, str) or "://" in detail or len(detail) > 80:
            detail = type(exc).__name__
        workloads.append({"id": "performance_run", "status": "inconclusive", "detail": detail})
        cleanup_ok = False
    finally:
        if lab is not None:
            lab.close()
        if probe.restored() is False:
            probe.restore()
        removed = _finish_database(state, user_id)
        cleanup_ok = cleanup_ok and removed and probe.restored()
    report = _report(state, checks, metadata, workloads, cleanup_ok)
    password = urlparse(state.url).password or ""
    json_path, markdown_path = write_reports(report, output_dir, [state.url, password, state.pepper, *SECRETS, PASSWORD])
    print(f"run_id={report['run_id']}")
    print(
        "workloads={0} failed={1} inconclusive={2}".format(
            len([item for item in workloads if item.get("id") != "performance_run" or item.get("latency_ms")]),
            sum(1 for item in workloads if item.get("status") == "failed"),
            sum(1 for item in workloads if item.get("status") == "inconclusive"),
        )
    )
    print(f"json={json_path}")
    print(f"markdown={markdown_path}")
    if not cleanup_ok or any(_hard_failure(item) for item in workloads):
        return 1
    return 0


def run_allow_payment(state: IsolationState, output: str) -> int:
    """Measure protected ALLOW payments/charge only. Approved payment is not included."""
    root = Path(__file__).resolve().parents[1]
    output_dir = Path(output)
    if not output_dir.is_absolute():
        output_dir = root / output_dir
    probe = InvocationProbe()
    user_id = None
    workloads: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    metadata: dict[str, Any] = {}
    cleanup_ok = False
    lab = None
    try:
        checks = _prepare(state)
        metadata = _metadata(state, checks)
        from benchmark.protected import application

        application()
        import app.security.executor as executor

        probe.install(executor, "invoke")
        probe.set_before(None)
        lab = Lab(probe)
        local = f"perf-allow-pay-{uuid.uuid4().hex}"
        owner = lab.owner(local)
        user_id = _lookup_user(f"{local}@example.com")
        agent = lab.agent(owner, "perf-allow-payment")
        lab.add_policy(owner, agent, name="allow-payment", tool="payments", action="charge", effect="ALLOW")
        for concurrency in EXECUTION_CONCURRENCY:
            workloads.append(_allow_payment_workload(agent, concurrency, probe))
        cleanup_ok = True
    except Exception as exc:
        detail = exc.args[0] if exc.args and isinstance(exc.args[0], str) else type(exc).__name__
        if not isinstance(detail, str) or "://" in detail or len(detail) > 80:
            detail = type(exc).__name__
        workloads.append({"id": "performance_run", "status": "inconclusive", "detail": detail})
        cleanup_ok = False
    finally:
        if lab is not None:
            lab.close()
        if probe.restored() is False:
            probe.restore()
        removed = _finish_database(state, user_id)
        cleanup_ok = cleanup_ok and removed and probe.restored()
    report = _report(state, checks, metadata, workloads, cleanup_ok, suite="performance_supplemental")
    password = urlparse(state.url).password or ""
    json_path, markdown_path = write_reports(report, output_dir, [state.url, password, state.pepper, *SECRETS, PASSWORD])
    print(f"run_id={report['run_id']}")
    print(
        "workloads={0} failed={1} inconclusive={2}".format(
            len(workloads),
            sum(1 for item in workloads if item.get("status") == "failed"),
            sum(1 for item in workloads if item.get("status") == "inconclusive"),
        )
    )
    print(f"json={json_path}")
    print(f"markdown={markdown_path}")
    if not cleanup_ok or any(_hard_failure(item) for item in workloads):
        return 1
    return 0


def _allow_payment_workload(agent, concurrency: int, probe: InvocationProbe) -> dict[str, Any]:
    """Time protected execution of an ALLOW payment. Approval is not part of this workload."""
    action_ids = [_submitted_action(agent, "payments", "charge", PAYMENT) for _ in range(WARMUP + SAMPLES)]
    require_fresh_ids(action_ids)

    def operation(action_id: str) -> dict[str, Any]:
        if concurrency == 1:
            probe.set_context(trial=None, action_id=action_id)
        client = _client()
        started = time.perf_counter()
        response = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {agent.key}"})
        elapsed = (time.perf_counter() - started) * 1000
        parsed = parse_response(response)
        sample = _sample(elapsed, _classify_http(parsed["http"], 200), parsed["http"])
        if parsed["http"] == 200 and parsed["body"].get("simulated") is not True:
            sample["classification"] = "failed"
        sample["action_id"] = action_id
        return sample

    workload = _measure_prepared(
        "protected_execution_allow_payment",
        action_ids,
        operation,
        concurrency=concurrency,
        kind="protected",
        timed_interval="authenticated_allow_payment_execution",
        probe=probe,
        extra={
            "comparison_group": "payments/charge",
            "tool": "payments/charge",
            "policy_effect": "ALLOW",
            "approval_required": False,
            "approval_wait_included": False,
        },
        retain_samples=True,
    )
    return _apply_allow_payment_verification(workload, probe, concurrency)


def _apply_allow_payment_verification(workload: dict[str, Any], probe: InvocationProbe, concurrency: int) -> dict[str, Any]:
    """Check stored state after the timed batch. Latency values stay as measured."""
    samples = workload.pop("_measured_samples", None)
    if not isinstance(samples, list):
        workload["status"] = "inconclusive"
        workload["verification_detail"] = "samples_missing"
        return workload
    attributed = _probe_successes_by_action(probe) if concurrency == 1 else {}
    checked = 0
    stored_ok = 0
    single_audit = 0
    probe_ok = 0
    for sample in samples:
        if sample.get("classification") != "success":
            continue
        checked += 1
        stored = _stored_payment_execution(str(sample.get("action_id")))
        audit_match = stored["success_audits"] == 1
        state_match = stored["execution_status"] == "succeeded" and stored["outcome"] == "charged"
        if state_match:
            stored_ok += 1
        if audit_match:
            single_audit += 1
        action_probe_ok = True
        if concurrency == 1:
            action_probe_ok = attributed.get(str(sample.get("action_id")), 0) == 1
            if action_probe_ok:
                probe_ok += 1
        if not (state_match and audit_match and action_probe_ok):
            sample["classification"] = "failed"
    summary = summarize_samples(
        samples,
        planned=SAMPLES,
        warmup=WARMUP,
        concurrency=concurrency,
        elapsed_seconds=float(workload.get("wall_clock_seconds") or 0),
    )
    simulator = workload.get("simulator") or {}
    if simulator and simulator.get("measured_attempts") != summary["successful"]:
        summary["simulator_mismatch"] = True
    summary["http_counts"] = _http_counts(samples)
    summary["infrastructure_only"] = (
        not summary.get("simulator_mismatch")
        and summary["failed"] == 0
        and summary["attempted"] == summary["planned"]
        and summary["inconclusive"] > 0
        and all(sample.get("http") == 503 for sample in samples if sample.get("classification") == "inconclusive")
    )
    workload.update(summary)
    workload["samples_ms"] = [sample.get("latency_ms") for sample in samples]
    workload["sample_classifications"] = [sample.get("classification") for sample in samples]
    workload["status"] = _workload_status(summary)
    workload["per_action_verification"] = {
        "successful_samples_checked": checked,
        "stored_succeeded_with_charged_result": stored_ok,
        "single_execution_succeeded_audit": single_audit,
        "probe_action_attribution": "concurrency_1" if concurrency == 1 else "not_used",
        "probe_attributed_successes": probe_ok if concurrency == 1 else None,
        "concurrent_probe_note": (
            "At concurrency above 1 the shared probe context cannot attribute an invocation to one action. "
            "Stored execution status and one execution_succeeded audit per action are the per-action evidence."
            if concurrency > 1
            else "Each measured call set the probe action id before the request."
        ),
    }
    return workload


def _probe_successes_by_action(probe: InvocationProbe) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in probe.records():
        if record.get("measured") and record.get("ok") and record.get("action_id"):
            key = str(record["action_id"])
            counts[key] = counts.get(key, 0) + 1
    return counts


def _stored_payment_execution(action_id: str) -> dict[str, Any]:
    from app.database.connection import SessionLocal

    if SessionLocal is None:
        return {"execution_status": None, "outcome": None, "success_audits": 0}
    try:
        return _read_payment_execution(SessionLocal, action_id)
    except Exception:
        return {"execution_status": None, "outcome": None, "success_audits": 0}


def _read_payment_execution(session_local, action_id: str) -> dict[str, Any]:
    from uuid import UUID

    from sqlalchemy import func, select

    from app.database.models import ActionRequest, AuditLog

    with session_local() as db:
        action = db.get(ActionRequest, UUID(action_id))
        if action is None:
            return {"execution_status": None, "outcome": None, "success_audits": 0}
        result = action.execution_result if isinstance(action.execution_result, dict) else {}
        audits = db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action_request_id == action.id, AuditLog.event_type == "execution_succeeded")
        )
        return {
            "execution_status": action.execution_status,
            "outcome": result.get("outcome"),
            "success_audits": int(audits or 0),
        }


def _prepare(state: IsolationState) -> dict[str, Any]:
    if state.mode == "postgresql":
        from benchmark.protected import prepare_postgres

        return prepare_postgres(state)
    from benchmark.protected import prepare_application

    return prepare_application(state)


def _policy_workloads() -> list[dict[str, Any]]:
    from app.security.policy_engine import evaluate

    agent_id = "perf-policy-agent"
    specs = (
        ("policy_evaluation_allow", "ALLOW", "email", "send"),
        ("policy_evaluation_block", "BLOCK", "files", "delete"),
        ("policy_evaluation_require_approval", "REQUIRE_APPROVAL", "payments", "charge"),
    )
    workloads = []
    for workload_id, effect, tool, action in specs:
        policy = _MemoryPolicy(effect, tool, action, agent_id)

        def operation(policy=policy, effect=effect, tool=tool, action=action) -> dict[str, Any]:
            started = time.perf_counter()
            decision = evaluate(agent_id, tool, action, [policy])
            elapsed = (time.perf_counter() - started) * 1000
            matched = decision.decision.value == effect
            return _sample(elapsed, "success" if matched else "failed", None)

        workloads.append(
            _measure(
                workload_id,
                operation,
                concurrency=1,
                kind="none",
                timed_interval="policy_engine_evaluate_only",
                extra={
                    "database_policy_retrieval": False,
                    "policies_evaluated": 1,
                    "expected_decision": effect,
                    "comparison_group": None,
                },
                prepare_client=False,
            )
        )
    return workloads


def _submission_workload(agent) -> dict[str, Any]:
    def operation() -> dict[str, Any]:
        return _timed_post(
            agent,
            "/actions",
            {"agent_id": agent.id, "tool": "email", "action": "send", "arguments": EMAIL},
            expected_http=201,
        )

    return _measure("action_submission_allow_email", operation, concurrency=1, kind="none", timed_interval="authenticated_action_submission")


def _workflow_workload(agent, probe: InvocationProbe) -> dict[str, Any]:
    def operation() -> dict[str, Any]:
        client = _client()
        started = time.perf_counter()
        submitted = client.post(
            "/actions",
            json={"agent_id": agent.id, "tool": "email", "action": "send", "arguments": EMAIL},
            headers={"Authorization": f"Bearer {agent.key}"},
        )
        parsed = parse_response(submitted)
        if parsed["http"] == 503:
            return _sample((time.perf_counter() - started) * 1000, "inconclusive", 503)
        if parsed["http"] != 201 or not parsed["action_id"]:
            return _sample((time.perf_counter() - started) * 1000, "failed", parsed["http"])
        executed = client.post(
            f"/actions/{parsed['action_id']}/execute",
            headers={"Authorization": f"Bearer {agent.key}"},
        )
        elapsed = (time.perf_counter() - started) * 1000
        body = parse_response(executed)
        if body["http"] == 503:
            return _sample(elapsed, "inconclusive", 503)
        ok = body["http"] == 200 and body["body"].get("simulated") is True
        return _sample(elapsed, "success" if ok else "failed", body["http"])

    return _measure(
        "full_allowed_email_workflow",
        operation,
        concurrency=1,
        kind="protected",
        timed_interval="authenticated_submission_and_execution",
        probe=probe,
    )


def _approval_workload(owner, agent) -> dict[str, Any]:
    prepared = [_pending_payment(owner, agent) for _ in range(WARMUP + SAMPLES)]
    require_fresh_ids([item[0] for item in prepared])

    def operation(item: tuple[str, str]) -> dict[str, Any]:
        _action_id, approval_id = item
        client = _client()
        started = time.perf_counter()
        response = client.post(
            f"/approvals/{approval_id}/decision",
            json={"status": "approved"},
            headers=_approval_headers(owner),
        )
        elapsed = (time.perf_counter() - started) * 1000
        parsed = parse_response(response)
        return _sample(elapsed, _classify_http(parsed["http"], 200), parsed["http"])

    return _measure_prepared(
        "approval_decision_processing",
        prepared,
        operation,
        concurrency=1,
        kind="none",
        timed_interval="approval_decision_endpoint",
    )


def _blocked_workload(agent, probe: InvocationProbe) -> dict[str, Any]:
    action_ids = [_submitted_action(agent, "files", "delete", FILES) for _ in range(WARMUP + SAMPLES)]
    require_fresh_ids(action_ids)
    before = probe.snapshot()

    def operation(action_id: str) -> dict[str, Any]:
        client = _client()
        started = time.perf_counter()
        response = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {agent.key}"})
        elapsed = (time.perf_counter() - started) * 1000
        parsed = parse_response(response)
        if parsed["http"] == 503:
            return _observe(_sample(elapsed, "inconclusive", 503), action_id)
        ok = parsed["http"] == 403 and parsed["detail"] == "A blocked action cannot be executed."
        return _observe(_sample(elapsed, "success" if ok else "failed", parsed["http"]), action_id)

    workload = _measure_prepared(
        "blocked_files_execution",
        action_ids,
        operation,
        concurrency=1,
        kind="blocked",
        timed_interval="authenticated_blocked_execution",
        probe=probe,
        before=before,
    )
    return workload


def _direct_workload(workload_id: str, group: str, tool: str, action: str, arguments: dict, concurrency: int, probe: InvocationProbe) -> dict[str, Any]:
    import app.security.executor as executor

    def operation() -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = executor.invoke(tool, action, arguments)
        except Exception:
            return _sample((time.perf_counter() - started) * 1000, "inconclusive", None)
        elapsed = (time.perf_counter() - started) * 1000
        ok = isinstance(result, dict) and result.get("outcome") in {"sent", "deleted", "charged", "read"}
        return _sample(elapsed, "success" if ok else "failed", None)

    workload = _measure(
        workload_id,
        operation,
        concurrency=concurrency,
        kind="direct",
        timed_interval="registry_validation_and_simulator",
        probe=probe,
        extra={"comparison_group": group, "tool": f"{tool}/{action}"},
        prepare_client=False,
    )
    return workload


def _protected_workload(workload_id, group, owner, agent, tool, action, arguments, concurrency, probe, *, approved: bool) -> dict[str, Any]:
    if approved:
        prepared = [_approved_action(owner, agent) for _ in range(WARMUP + SAMPLES)]
        action_ids = [item[0] for item in prepared]
    else:
        action_ids = [_submitted_action(agent, tool, action, arguments) for _ in range(WARMUP + SAMPLES)]
    require_fresh_ids(action_ids)

    def operation(action_id: str) -> dict[str, Any]:
        client = _client()
        started = time.perf_counter()
        response = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {agent.key}"})
        elapsed = (time.perf_counter() - started) * 1000
        parsed = parse_response(response)
        if parsed["http"] == 503:
            return _observe(_sample(elapsed, "inconclusive", 503), action_id)
        ok = parsed["http"] == 200 and parsed["body"].get("simulated") is True
        return _observe(_sample(elapsed, "success" if ok else "failed", parsed["http"]), action_id)

    return _measure_prepared(
        workload_id,
        action_ids,
        operation,
        concurrency=concurrency,
        kind="protected",
        timed_interval="authenticated_protected_execution",
        probe=probe,
        extra={"comparison_group": group, "tool": f"{tool}/{action}", "approval_wait_included": False},
    )


def _measure(workload_id, operation, *, concurrency, kind, timed_interval, probe=None, extra=None, before=None, prepare_client=True) -> dict[str, Any]:
    items = list(range(WARMUP + SAMPLES))
    return _measure_prepared(
        workload_id,
        items,
        lambda _item: operation(),
        concurrency=concurrency,
        kind=kind,
        timed_interval=timed_interval,
        probe=probe,
        extra=extra,
        before=before,
        prepare_client=prepare_client,
    )


def _measure_prepared(workload_id, items, operation, *, concurrency, kind, timed_interval, probe=None, extra=None, before=None, prepare_client=True, retain_samples=False) -> dict[str, Any]:
    print(f"workload={workload_id} concurrency={concurrency}", flush=True)
    if probe is not None:
        probe.reset()
        probe.set_before(None)
    warmup_items, measured_items = split_warmup(list(items), WARMUP)
    setup = _client_for_thread if prepare_client else None
    _run_batch(1, warmup_items, operation, setup=setup)
    if probe is not None:
        probe.arm()
        before = probe.snapshot()
    measured, elapsed = _run_batch(concurrency, measured_items, operation, setup=setup)
    summary = summarize_samples(measured, planned=SAMPLES, warmup=WARMUP, concurrency=concurrency, elapsed_seconds=elapsed)
    invocations = None
    if probe is not None and before is not None:
        after = probe.snapshot()
        invocations = {
            "measured_attempts": after["measured_attempts"] - before["measured_attempts"],
            "measured_successes": after["measured_successes"] - before["measured_successes"],
            "setup_attempts": after["setup_attempts"],
        }
        expected = expected_invocations(kind, summary["successful"])
        if invocations["measured_attempts"] != expected:
            summary["simulator_mismatch"] = True
    inconclusive = [sample for sample in measured if sample.get("classification") == "inconclusive"]
    summary["infrastructure_only"] = (
        not summary.get("simulator_mismatch")
        and summary["failed"] == 0
        and summary["attempted"] == summary["planned"]
        and bool(inconclusive)
        and all(sample.get("http") == 503 for sample in inconclusive)
    )
    summary["http_counts"] = _http_counts(measured)
    body = {
        "id": workload_id,
        "status": _workload_status(summary),
        "timed_interval": timed_interval,
        "kind": kind,
        "samples_ms": [sample.get("latency_ms") for sample in measured],
        "sample_classifications": [sample.get("classification") for sample in measured],
        "simulator": invocations,
        **summary,
        **(extra or {}),
    }
    if retain_samples:
        body["_measured_samples"] = measured
    return body


def _run_batch(concurrency: int, items: list[Any], operation: Callable[[Any], dict[str, Any]], setup: Callable[[], None] | None = None) -> tuple[list[dict[str, Any]], float]:
    if not items:
        return [], 0.0
    workers = min(concurrency, len(items))
    chunks = [items[index::workers] for index in range(workers)]
    found: list[list[dict[str, Any]]] = []
    lock = threading.Lock()
    state: dict[str, float] = {}
    barrier = threading.Barrier(workers, action=lambda: state.__setitem__("start", time.perf_counter()))

    def worker(chunk: list[Any]) -> None:
        if setup is not None:
            setup()
        try:
            barrier.wait(JOIN_SECONDS)
        except threading.BrokenBarrierError:
            with lock:
                found.append([_sample(None, "inconclusive", None) for _ in chunk])
            return
        local = []
        for item in chunk:
            try:
                local.append(operation(item))
            except Exception as exc:
                sample = _sample(None, "inconclusive", None)
                if os.environ.get("AGENTSHIELD_INVESTIGATION") == "1":
                    sample["exception_class"] = type(exc).__name__
                    _observe(sample, item if isinstance(item, str) else None)
                local.append(sample)
        with lock:
            found.append(local)
            state["end"] = max(state.get("end", 0.0), time.perf_counter())

    threads = [threading.Thread(target=worker, args=(chunk,)) for chunk in chunks]
    try:
        for thread in threads:
            thread.start()
        alive = False
        for thread in threads:
            thread.join(JOIN_SECONDS)
            alive = alive or thread.is_alive()
        if alive:
            raise FixtureError("workers_alive")
    finally:
        _close_clients()
    samples = [sample for chunk in found for sample in chunk]
    started = state.get("start")
    ended = state.get("end", started)
    elapsed = 0.0 if started is None or ended is None else max(0.0, ended - started)
    return samples, elapsed


def _workload_status(summary: dict[str, Any]) -> str:
    if summary.get("simulator_mismatch") or summary["failed"]:
        return "failed"
    if summary["inconclusive"] or summary["successful"] != summary["planned"]:
        return "inconclusive"
    return "passed"


def _hard_failure(workload: dict[str, Any]) -> bool:
    """A recorded SQLite lock at concurrency above 1 is data, not a crashed workload."""
    status = workload.get("status")
    if status == "failed":
        return True
    if status != "inconclusive":
        return False
    if workload.get("infrastructure_only") and workload.get("concurrency") != 1:
        return False
    return True


def _submitted_action(agent, tool: str, action: str, arguments: dict) -> str:
    client = _client()
    response = client.post(
        "/actions",
        json={"agent_id": agent.id, "tool": tool, "action": action, "arguments": arguments},
        headers={"Authorization": f"Bearer {agent.key}"},
    )
    parsed = parse_response(response)
    if parsed["http"] != 201 or not parsed["action_id"]:
        raise FixtureError(f"submit_{parsed['http']}")
    return parsed["action_id"]


def _pending_payment(owner, agent) -> tuple[str, str]:
    action_id = _submitted_action(agent, "payments", "charge", PAYMENT)
    return action_id, _approval_id(owner, action_id)


def _approved_action(owner, agent) -> tuple[str, str]:
    action_id, approval_id = _pending_payment(owner, agent)
    decided = owner.client.post(
        f"/approvals/{approval_id}/decision",
        json={"status": "approved"},
        headers={"X-CSRF-Token": owner.csrf},
    )
    if decided.status_code != 200:
        raise FixtureError(f"approve_{decided.status_code}")
    return action_id, approval_id


def _approval_id(owner, action_id: str) -> str:
    listed = owner.client.get("/approvals", params={"status": "pending"})
    if listed.status_code == 200 and isinstance(listed.json(), list):
        for row in listed.json():
            if isinstance(row, dict) and str(row.get("action_request_id")) == action_id and row.get("id"):
                return str(row["id"])
    raise FixtureError("approval_not_listed")


def _timed_post(agent, path: str, payload: dict, *, expected_http: int) -> dict[str, Any]:
    client = _client()
    started = time.perf_counter()
    response = client.post(path, json=payload, headers={"Authorization": f"Bearer {agent.key}"})
    elapsed = (time.perf_counter() - started) * 1000
    parsed = parse_response(response)
    return _sample(elapsed, _classify_http(parsed["http"], expected_http), parsed["http"])


def _approval_headers(owner) -> dict[str, str]:
    from app.security.dependencies import CSRF_COOKIE, SESSION_COOKIE

    session = _cookie(owner.client, SESSION_COOKIE)
    if not session:
        raise FixtureError("session_cookie_missing")
    return {
        "X-CSRF-Token": owner.csrf,
        "Cookie": f"{SESSION_COOKIE}={session}; {CSRF_COOKIE}={owner.csrf}",
    }


def _cookie(client, name: str) -> str | None:
    cookies = getattr(client, "cookies", None)
    value = None if cookies is None else cookies.get(name)
    if value:
        return str(value)
    jar = getattr(cookies, "jar", None)
    if jar is None:
        return None
    for cookie in jar:
        if cookie.name == name and cookie.value:
            return str(cookie.value)
    return None


def _classify_http(actual: int, expected: int) -> str:
    if actual == 503:
        return "inconclusive"
    return "success" if actual == expected else "failed"


def _http_counts(samples: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for sample in samples:
        label = "none" if sample.get("http") is None else str(sample["http"])
        counts[label] = counts.get(label, 0) + 1
    return counts


def _sample(latency_ms: float | None, classification: str, http: int | None) -> dict[str, Any]:
    return {"latency_ms": latency_ms, "classification": classification, "http": http}


def _observe(sample: dict[str, Any], action_id: str | None) -> dict[str, Any]:
    """Record one benchmark sample when investigation mode is on.

    With the flag unset this returns the same sample and writes nothing.
    It does not retry the request or change the classification.
    """
    if os.environ.get("AGENTSHIELD_INVESTIGATION") != "1":
        return sample
    sample["action_id"] = action_id
    sample["worker"] = str(threading.get_ident())
    _INVESTIGATION_ROWS.append(sample)
    return sample


_THREAD_CLIENTS: dict[int, Any] = {}
_CLIENT_LOCK = threading.Lock()


def _client(owner=None):
    ident = threading.get_ident()
    with _CLIENT_LOCK:
        client = _THREAD_CLIENTS.get(ident)
    if client is None:
        from fastapi.testclient import TestClient

        from benchmark.protected import application

        client = TestClient(application(), raise_server_exceptions=False)
        with _CLIENT_LOCK:
            _THREAD_CLIENTS[ident] = client
    if owner is not None:
        from app.security.dependencies import CSRF_COOKIE, SESSION_COOKIE

        session = owner.client.cookies.get(SESSION_COOKIE)
        if session:
            client.cookies.set(SESSION_COOKIE, session, domain="testserver", path="/")
            client.cookies.set(CSRF_COOKIE, owner.csrf, domain="testserver", path="/")
    return client


def _client_for_thread() -> None:
    _client()


def _close_clients() -> None:
    with _CLIENT_LOCK:
        clients = list(_THREAD_CLIENTS.values())
        _THREAD_CLIENTS.clear()
    for client in clients:
        client.close()


def _lookup_user(email: str):
    from sqlalchemy import select

    from app.database.connection import SessionLocal
    from app.database.models import User

    if SessionLocal is None:
        return None
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        return None if user is None else user.id


def _finish_database(state: IsolationState, user_id) -> bool:
    _close_clients()
    try:
        if state.mode == "postgresql":
            from benchmark.postgres_store import delete_created_users, table_counts

            if user_id is not None:
                delete_created_users([user_id])
            counts = table_counts()
            empty = all(count == 0 for count in counts.values())
            from app.database.connection import engine

            if engine is not None:
                engine.dispose()
            discard(state.directory)
            return empty
        from benchmark.protected import dispose_database

        dispose_database()
        return discard(state.directory)
    except Exception:
        return False


def _metadata(state: IsolationState, checks: dict[str, Any]) -> dict[str, Any]:
    import importlib.metadata as metadata

    def version(name: str) -> str | None:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return None

    cpu = None
    if platform.system() == "Darwin":
        try:
            import subprocess

            cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], check=True, capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            cpu = None
    return {
        "python": platform.python_version(),
        "operating_system": platform.system(),
        "os_release": platform.release(),
        "architecture": platform.machine(),
        "cpu_count": os.cpu_count(),
        "cpu_model": cpu,
        "dependencies": {
            "fastapi": version("fastapi"),
            "sqlalchemy": version("sqlalchemy"),
            "pydantic": version("pydantic"),
            "httpx": version("httpx"),
            "psycopg": version("psycopg"),
            "pytest": version("pytest"),
        },
        "database_version": _database_version(state),
        "pool_class": _pool_class(),
        "pool_note": "NullPool is the existing benchmark engine setting. The pool size was not increased for this measurement.",
        "timer": "time.perf_counter",
        "percentile_method": "nearest_rank",
        "warmup": WARMUP,
        "samples": SAMPLES,
        "gemini_disabled": checks.get("gemini_disabled", False),
        "checks": checks,
    }


def _database_version(state: IsolationState) -> str | None:
    from sqlalchemy import text

    from app.database.connection import SessionLocal

    if SessionLocal is None:
        return None
    statement = "select sqlite_version()" if state.mode != "postgresql" else "select current_setting('server_version')"
    with SessionLocal() as db:
        value = db.execute(text(statement)).scalar()
    return None if value is None else str(value)


def _pool_class() -> str | None:
    from app.database.connection import engine

    if engine is None:
        return None
    return type(engine.pool).__name__


def _report(state, checks, metadata, workloads, cleanup_ok, suite: str = "performance") -> dict[str, Any]:
    from datetime import datetime, timezone
    import uuid as uuid_lib

    comparisons = []
    for tool, _action, _arguments, direct_id, protected_id, group in _TOOLS:
        for concurrency in EXECUTION_CONCURRENCY:
            direct = _find(workloads, direct_id, concurrency)
            protected = _find(workloads, protected_id, concurrency)
            if direct is None or protected is None:
                continue
            compared = overhead(
                (protected.get("latency_ms") or {}).get("median"),
                (direct.get("latency_ms") or {}).get("median"),
            )
            comparisons.append({"tool": group, "concurrency": concurrency, "database": state.mode, **compared})
    root = Path(__file__).resolve().parents[1]
    return {
        "schema_version": "performance-1",
        "suite": suite,
        "run_id": str(uuid_lib.uuid4()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": _git(root),
        "implementation_version": IMPLEMENTATION_VERSION,
        "source_fingerprint": _fingerprint(),
        "environment": {
            "database": "postgresql" if state.mode == "postgresql" else "sqlite",
            "database_name": "agentshield_test" if state.mode == "postgresql" else "temporary_sqlite",
            "transport": "in-process ASGI",
            "gemini_disabled": checks.get("gemini_disabled", False),
            "blocked_name_resolutions": state.blocked,
            "blocked_socket_connections": state.blocked_connections,
        },
        "metadata": metadata,
        "workloads": workloads,
        "overhead": comparisons,
        "cleanup": {"cleanup_succeeded": cleanup_ok, "schema_dropped": False if state.mode == "postgresql" else True},
        "limitations": PERFORMANCE_LIMITATIONS,
    }


class _MemoryPolicy:
    """One in-memory policy. Evaluation does not read the database."""

    def __init__(self, effect: str, tool: str, action: str, agent_id: str) -> None:
        self.effect = effect
        self.tool = tool
        self.action = action
        self.agent_id = agent_id
        self.enabled = True
        self.priority = 100
        self.id = f"perf-{effect.lower()}"


def _find(workloads: list[dict[str, Any]], workload_id: str, concurrency: int) -> dict[str, Any] | None:
    for workload in workloads:
        if workload.get("id") == workload_id and workload.get("concurrency") == concurrency:
            return workload
    return None
