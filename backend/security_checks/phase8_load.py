"""Local load measurement with the production admission limits left on.

This does not contact a deployed service. HTTP 429 is an expected security
refusal. HTTP 500 and 503 are reliability failures. The simulator is counted
and compared with successful executions.
"""

from __future__ import annotations

import json
import os
import statistics
import tempfile
import threading
import time
import uuid
from pathlib import Path

DURATION_SECONDS = 600
LEVELS = (1, 2, 4, 8, 16, 32)
SAMPLE_SECONDS = 20


def _prepare():
    database = Path(tempfile.mkdtemp()) / "phase8-load.sqlite"
    os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{database}"
    os.environ["API_KEY_PEPPER"] = "phase8-load-pepper-not-a-secret"
    os.environ["ENVIRONMENT"] = "development"
    os.environ["COOKIE_SAMESITE"] = "lax"
    os.environ["GEMINI_ENABLED"] = "false"
    os.environ.pop("REQUEST_LIMIT_PROFILE", None)

    from fastapi.testclient import TestClient

    from app.database import models  # noqa: F401
    from app.database.connection import Base, engine
    from app.main import app
    from app.security import executor
    from app.tools import registry
    from tests.auth_helpers import bearer, csrf_headers, register_user

    Base.metadata.create_all(engine)
    calls = {"count": 0}
    original = registry.invoke

    def wrapped(tool, action, arguments):
        calls["count"] += 1
        return original(tool, action, arguments)

    executor.invoke = wrapped
    client = TestClient(app)
    owner = register_user(client, "Load Operator")
    headers = csrf_headers(owner["csrf_token"])
    allowed = client.post("/agents", json={"name": "load-allow"}, headers=headers)
    blocked = client.post("/agents", json={"name": "load-block"}, headers=headers)
    denied = client.post("/agents", json={"name": "load-deny"}, headers=headers)
    for response in (allowed, blocked, denied):
        if response.status_code != 201:
            raise RuntimeError(f"agent_{response.status_code}")
    policy = client.post(
        "/policies",
        json={
            "agent_id": allowed.json()["id"],
            "name": "allow-mail",
            "tool": "email",
            "action": "send",
            "effect": "ALLOW",
            "expected_revision": 0,
        },
        headers=headers,
    )
    # Create does not take expected_revision. The field is ignored by PolicyCreate.
    if policy.status_code == 422:
        policy = client.post(
            "/policies",
            json={
                "agent_id": allowed.json()["id"],
                "name": "allow-mail",
                "tool": "email",
                "action": "send",
                "effect": "ALLOW",
            },
            headers=headers,
        )
    block = client.post(
        "/policies",
        json={
            "agent_id": blocked.json()["id"],
            "name": "block-mail",
            "tool": "email",
            "action": "send",
            "effect": "BLOCK",
        },
        headers=headers,
    )
    if policy.status_code != 201 or block.status_code != 201:
        raise RuntimeError(f"policy_{policy.status_code}_{block.status_code}")
    mail = {"to": "person@example.com", "subject": "Load", "body": "Fictional"}
    agents = {
        "allow": (allowed.json()["id"], allowed.json()["api_key"]),
        "block": (blocked.json()["id"], blocked.json()["api_key"]),
        "deny": (denied.json()["id"], denied.json()["api_key"]),
    }
    return client, bearer, agents, mail, calls


def _run_level(client, bearer, agents, mail, calls, workers: int, seconds: int) -> dict:
    stop = time.perf_counter() + seconds
    rows = []
    lock = threading.Lock()
    before = calls["count"]

    def work(index: int) -> None:
        kind = ("allow", "block", "deny")[index % 3]
        agent_id, key = agents[kind]
        while time.perf_counter() < stop:
            started = time.perf_counter()
            response = client.post(
                "/actions",
                json={"agent_id": agent_id, "tool": "email", "action": "send", "arguments": mail},
                headers=bearer(key),
            )
            elapsed = (time.perf_counter() - started) * 1000
            status = response.status_code
            decision = None
            execute_status = None
            if status == 201:
                body = response.json()
                decision = body.get("decision")
                if decision == "ALLOW":
                    executed = client.post(f"/actions/{body['id']}/execute", headers=bearer(key))
                    execute_status = executed.status_code
            with lock:
                rows.append((status, decision, execute_status, elapsed))

    threads = [threading.Thread(target=work, args=(index,)) for index in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    latencies = sorted(item[3] for item in rows)
    def percentile(rank: float) -> float | None:
        if not latencies:
            return None
        index = min(len(latencies) - 1, max(0, int(round((len(latencies) - 1) * rank))))
        return round(latencies[index], 3)

    counts: dict[str, int] = {}
    for status, decision, execute_status, _elapsed in rows:
        counts[str(status)] = counts.get(str(status), 0) + 1
        if decision:
            counts[f"decision_{decision}"] = counts.get(f"decision_{decision}", 0) + 1
        if execute_status:
            counts[f"execute_{execute_status}"] = counts.get(f"execute_{execute_status}", 0) + 1
    unexpected = counts.get("500", 0) + counts.get("503", 0)
    return {
        "workers": workers,
        "seconds": seconds,
        "requests": len(rows),
        "http": counts,
        "unexpected_500_503": unexpected,
        "simulator_invocations": calls["count"] - before,
        "successful_executions": counts.get("execute_200", 0),
        "latency_ms": {
            "median": percentile(0.50),
            "p95": percentile(0.95),
            "p99": percentile(0.99),
        },
    }


def main() -> None:
    client, bearer, agents, mail, calls = _prepare()
    samples = [_run_level(client, bearer, agents, mail, calls, workers, SAMPLE_SECONDS) for workers in LEVELS]
    # The admission counters are still warm. Wait out the one-minute window
    # before the sustained run so the first minute is not already exhausted.
    time.sleep(61)
    sustained = _run_level(client, bearer, agents, mail, calls, 8, DURATION_SECONDS)
    report = {
        "limits": "production defaults; REQUEST_LIMIT_PROFILE was not set to test",
        "samples": samples,
        "sustained": sustained,
        "duplicate_execution_gap": sustained["simulator_invocations"] - sustained["successful_executions"],
    }
    destination = Path(os.environ.get("PHASE8_LOAD_OUTPUT", "/tmp/agentshield-phase8-load.json"))
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"sustained_requests": sustained["requests"], "unexpected": sustained["unexpected_500_503"], "path": str(destination)}))


if __name__ == "__main__":
    main()
