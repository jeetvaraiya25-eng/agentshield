"""One bounded diagnostic of the historical approved-payment workload.

Run from the repository root after BENCHMARK_POSTGRES_URL is set to the local
test database. This process uses NullPool, the same pool class as the
historical benchmark, not the production pool. It does not print the URL.
"""

from __future__ import annotations

import json
import os
import threading
from collections import Counter
from pathlib import Path


def run() -> int:
    """Run concurrency 2 once. Return 0 when the workload and cleanup finish."""
    os.environ["AGENTSHIELD_DB_DIAGNOSTIC"] = "1"
    from benchmark.isolation import apply_postgres

    state = apply_postgres()
    from benchmark.fixtures import Lab
    from benchmark.performance import (
        SAMPLES,
        WARMUP,
        _finish_database,
        _lookup_user,
        _prepare,
        _protected_workload,
    )
    from benchmark.probes import InvocationProbe
    from benchmark.protected import application

    application()
    from app.database.connection import engine
    from app.database.diagnostics import note, pool_facts, snapshot

    if engine is not None:
        note("pool_ready", **pool_facts(engine))
    probe = InvocationProbe()
    user_id = None
    lab = None
    workload: dict = {}
    stored: dict[str, int] = {}
    cleanup_ok = False
    threads_before_cleanup = 0
    try:
        _prepare(state)
        import app.security.executor as executor

        probe.install(executor, "invoke")
        lab = Lab(probe)
        local = "diag-approved-payment"
        owner = lab.owner(local)
        user_id = _lookup_user(f"{local}@example.com")
        agent = lab.agent(owner, "diag-payment")
        lab.add_policy(
            owner,
            agent,
            name="approve-payment",
            tool="payments",
            action="charge",
            effect="REQUIRE_APPROVAL",
        )
        workload = _protected_workload(
            "protected_execution_approved_payment",
            "payments/charge",
            owner,
            agent,
            "payments",
            "charge",
            {},
            2,
            probe,
            approved=True,
        )
        stored = _execution_counts()
        threads_before_cleanup = len([item for item in threading.enumerate() if item is not threading.main_thread() and item.is_alive()])
        for item in threading.enumerate():
            if item is not threading.main_thread() and item.is_alive():
                item.join(timeout=5)
        threads_before_cleanup = len([item for item in threading.enumerate() if item is not threading.main_thread() and item.is_alive()])
        cleanup_ok = threads_before_cleanup == 0
    finally:
        if lab is not None:
            lab.close()
        if probe.restored() is False:
            probe.restore()
        if cleanup_ok and user_id is not None:
            cleanup_ok = _finish_database(state, user_id) and probe.restored()
    report = {
        "workload": "protected_execution_approved_payment",
        "concurrency": 2,
        "warmup": WARMUP,
        "measured": SAMPLES,
        "pool_class": "NullPool",
        "production_pool_used": False,
        "production_timeouts_applied": False,
        "rate_limit_profile": "test",
        "differences_from_historical_runs": [
            "Phase 18B request limits, body limits, execution sanitizing, and audit filtering are present.",
            "The engine is still NullPool, matching the historical benchmark rather than the production pool.",
            "Diagnostic notes are enabled and bounded.",
        ],
        "status": workload.get("status"),
        "attempted": workload.get("attempted"),
        "successful": workload.get("successful"),
        "failed": workload.get("failed"),
        "inconclusive": workload.get("inconclusive"),
        "http_counts": workload.get("http_counts"),
        "simulator": workload.get("simulator"),
        "stored_execution_states_before_cleanup": stored,
        "notes": _summarize(snapshot()),
        "live_threads_before_cleanup": threads_before_cleanup,
        "cleanup_completed": cleanup_ok,
        "historical_failure_reproduced": workload.get("status") not in {None, "passed", "success"},
    }
    destination = Path(__file__).resolve().parents[1] / "benchmark" / "results" / "diagnostic-m18-07.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"diagnostic_status={report['status']}")
    print(f"attempted={report['attempted']} successful={report['successful']} failed={report['failed']} inconclusive={report['inconclusive']}")
    print(f"cleanup_completed={str(cleanup_ok).lower()}")
    print(f"stored_states={stored}")
    return 0 if cleanup_ok else 1


def _execution_counts() -> dict[str, int]:
    from sqlalchemy import func, select

    from app.database.connection import SessionLocal
    from app.database.models import ActionRequest

    if SessionLocal is None:
        return {}
    with SessionLocal() as db:
        rows = db.execute(
            select(ActionRequest.execution_status, func.count()).group_by(ActionRequest.execution_status)
        ).all()
    return {str(status): int(count) for status, count in rows}


def _summarize(notes: list[dict[str, str]]) -> dict[str, object]:
    phases = Counter(item.get("phase", "") for item in notes)
    states = Counter(item.get("sqlstate", "") for item in notes if item.get("sqlstate"))
    classes = Counter(item.get("error_class", "") for item in notes if item.get("error_class"))
    return {
        "count": len(notes),
        "phases": dict(phases),
        "sqlstates": dict(states),
        "error_classes": dict(classes),
    }


if __name__ == "__main__":
    raise SystemExit(run())
