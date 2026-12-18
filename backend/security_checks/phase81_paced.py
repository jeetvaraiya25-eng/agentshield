"""Paced local workload. Production admission limits stay on.

This is separate from the Phase 8 saturation run. Requests are spaced so a
normal client stays inside the per-minute budgets. Each measured configuration
starts a new API process so the process-local counters begin at zero. The
database is disposable PostgreSQL on 127.0.0.1:5433. Production is not contacted.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

import httpx
import psycopg
from psycopg import sql

HOST = "127.0.0.1"
PG_PORT = 5433
DB = "agentshield_phase81"
API_PORT = 8028
ROOT = Path(__file__).resolve().parents[2]
PGPASS = Path("/Users/jeet/Documents/AgentShield-phase4-investigation/diagnostics-off/pgpass")
PEPPER = "phase81-pace-pepper-not-a-secret"
OUT = Path("/tmp/agentshield-phase81-paced.json")
BASE = f"http://127.0.0.1:{API_PORT}"


def _password() -> str:
    for line in PGPASS.read_text().splitlines():
        parts = line.split(":")
        if len(parts) >= 5 and parts[3] == "agentshield":
            return ":".join(parts[4:])
    raise SystemExit("admin-password-missing")


def _database_url(password: str) -> str:
    quoted = urllib.parse.quote(password, safe="")
    return f"postgresql+psycopg://agentshield:{quoted}@{HOST}:{PG_PORT}/{DB}"


def _prepare(password: str) -> None:
    admin = psycopg.connect(host=HOST, port=PG_PORT, dbname="agentshield_test", user="agentshield", password=password)
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (DB,),
        )
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(DB)))
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB)))
    admin.close()
    os.environ["DATABASE_URL"] = _database_url(password)
    os.environ["API_KEY_PEPPER"] = PEPPER
    os.environ["ENVIRONMENT"] = "development"
    os.environ["COOKIE_SAMESITE"] = "lax"
    os.environ["GEMINI_ENABLED"] = "false"
    os.environ.pop("REQUEST_LIMIT_PROFILE", None)
    os.environ["SUPABASE_URL"] = ""
    os.environ["SUPABASE_KEY"] = ""
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "sdk" / "src"), str(ROOT)]
    from app.database import models  # noqa: F401
    from app.database.connection import Base, engine

    assert engine is not None
    Base.metadata.create_all(engine)
    engine.dispose()
    raw = psycopg.connect(host=HOST, port=PG_PORT, dbname=DB, user="agentshield", password=password)
    raw.autocommit = True
    with raw.cursor() as cur:
        cur.execute(
            """
            CREATE OR REPLACE FUNCTION agentshield_reject_policy_overflow()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                PERFORM 1 FROM agents WHERE id = NEW.agent_id FOR UPDATE;
                IF (SELECT COUNT(*) FROM policies WHERE agent_id = NEW.agent_id) >= 100 THEN
                    RAISE EXCEPTION 'policy_limit' USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
        cur.execute(
            """
            CREATE TRIGGER policies_limit_insert
            BEFORE INSERT ON policies
            FOR EACH ROW
            EXECUTE FUNCTION agentshield_reject_policy_overflow()
            """
        )
    raw.close()


def _server(password: str) -> subprocess.Popen:
    env = os.environ.copy()
    env["DATABASE_URL"] = _database_url(password)
    env["API_KEY_PEPPER"] = PEPPER
    env["ENVIRONMENT"] = "development"
    env["COOKIE_SAMESITE"] = "lax"
    env["GEMINI_ENABLED"] = "false"
    env.pop("REQUEST_LIMIT_PROFILE", None)
    env["PYTHONPATH"] = f"{ROOT / 'backend'}:{ROOT / 'sdk' / 'src'}:{ROOT}"
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(API_PORT), "--log-level", "warning"],
        cwd=str(ROOT / "backend"),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            health = httpx.get(f"{BASE}/health", timeout=1)
            ready = httpx.get(f"{BASE}/ready", timeout=2)
            if health.status_code == 200 and ready.status_code == 200:
                return process
        except httpx.HTTPError:
            pass
        if process.poll() is not None:
            raise SystemExit("api-exited")
        time.sleep(0.2)
    process.send_signal(signal.SIGTERM)
    raise SystemExit("api-not-ready")


def _stop(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return round(ordered[index], 3)


def _summary(records: list[dict], elapsed: float) -> dict:
    groups = {"success": [], "policy_denial": [], "rate_limit": [], "unexpected": []}
    simulator = 0
    for record in records:
        groups.setdefault(record["class"], []).append(record["latency_ms"])
        simulator += int(record.get("simulator") or 0)
    successful = len(groups["success"]) + len(groups["policy_denial"])
    return {
        "attempted": len(records),
        "http_success": successful,
        "policy_denials": len(groups["policy_denial"]),
        "rate_limits": len(groups["rate_limit"]),
        "unexpected": len(groups["unexpected"]),
        "unexpected_statuses": sorted({item["status"] for item in records if item["class"] == "unexpected"}),
        "success_latency_ms": {name: _percentile(groups["success"], point) for name, point in (("median", 0.5), ("p95", 0.95), ("p99", 0.99))},
        "policy_denial_latency_ms": {name: _percentile(groups["policy_denial"], point) for name, point in (("median", 0.5), ("p95", 0.95), ("p99", 0.99))},
        "rate_limit_latency_ms": {name: _percentile(groups["rate_limit"], point) for name, point in (("median", 0.5), ("p95", 0.95), ("p99", 0.99))},
        "successful_throughput_per_s": round(successful / elapsed, 3) if elapsed else 0,
        "simulator_invocations": simulator,
        "elapsed_s": round(elapsed, 3),
    }


def _record(response: httpx.Response, kind: str) -> dict:
    status = response.status_code
    latency = round(response.elapsed.total_seconds() * 1000, 3)
    decision = None
    simulator = 0
    bucket = "unexpected"
    if status == 429:
        bucket = "rate_limit"
    elif kind == "block" and status == 201:
        decision = response.json().get("decision")
        bucket = "policy_denial" if decision == "BLOCK" else "unexpected"
    elif kind == "allow" and status == 201:
        decision = response.json().get("decision")
        bucket = "success" if decision == "ALLOW" else "unexpected"
    elif kind == "approval_submit" and status == 201:
        decision = response.json().get("decision")
        bucket = "success" if decision == "REQUIRE_APPROVAL" else "unexpected"
    elif kind == "execute" and status == 200:
        bucket = "success"
        simulator = 1
    elif kind == "read" and status == 200:
        bucket = "success"
    return {"class": bucket, "status": status, "latency_ms": latency, "decision": decision, "simulator": simulator}


def _pace(calls: list, spacing: float) -> tuple[list[dict], float]:
    started = time.perf_counter()
    records = []
    for call in calls:
        moment = time.perf_counter()
        records.append(call())
        remaining = spacing - (time.perf_counter() - moment)
        if remaining > 0:
            time.sleep(remaining)
    return records, time.perf_counter() - started


def _connections(password: str) -> int:
    conn = psycopg.connect(host=HOST, port=PG_PORT, dbname=DB, user="agentshield", password=password)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s", (DB,))
        count = int(cur.fetchone()[0])
    conn.close()
    return count


def _charge(agent_id: str) -> dict:
    return {
        "agent_id": agent_id,
        "tool": "payments",
        "action": "charge",
        "arguments": {"amount": 20, "currency": "USD"},
    }


def _submit_call(http: httpx.Client, agent_id: str, key: str, kind: str):
    def call():
        response = http.post("/actions", headers={"Authorization": f"Bearer {key}"}, json=_charge(agent_id))
        return _record(response, kind)

    return call


def _client(cookies) -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=10, follow_redirects=False, cookies=cookies)


def _measure(password: str, name: str, spacing: float, factory) -> dict:
    process = _server(password)
    try:
        with _client(factory.cookies) as http:
            calls = factory(http)
            records, elapsed = _pace(calls, spacing)
        summary = _summary(records, elapsed)
        summary["db_connections"] = _connections(password)
        return summary
    finally:
        _stop(process)


def _seed_wide(agent_id: str) -> None:
    from app.database.connection import SessionLocal
    from app.database.models import Policy

    with SessionLocal() as db:
        db.add_all(
            [
                Policy(
                    agent_id=uuid.UUID(agent_id),
                    name=f"wide-{index}",
                    effect="ALLOW" if index == 0 else "BLOCK",
                    tool="payments",
                    action="charge",
                    priority=1 if index == 0 else 100,
                    enabled=True,
                    semantics_version=2,
                    conditions=[{"field": "amount", "operator": "lte", "value": 100}]
                    if index == 0
                    else [{"field": "amount", "operator": "eq", "value": 10000 + index}],
                )
                for index in range(100)
            ]
        )
        db.commit()


def _approval_ids(action_ids: list[str]) -> list[str]:
    from sqlalchemy import select

    from app.database.connection import SessionLocal
    from app.database.models import Approval

    if not action_ids:
        return []
    with SessionLocal() as db:
        rows = list(db.scalars(select(Approval.id).where(Approval.action_request_id.in_([uuid.UUID(item) for item in action_ids]))).all())
    return [str(item) for item in rows]


def _evaluator() -> dict:
    from app.security.policy_engine import evaluate

    class Row:
        def __init__(self, index: int):
            self.id = str(index)
            self.enabled = True
            self.tool = "payments"
            self.action = "charge"
            self.effect = "ALLOW" if index == 0 else "BLOCK"
            self.priority = 10
            self.semantics_version = 2
            self.conditions = (
                [{"field": "amount", "operator": "lte", "value": 100}]
                if index == 0
                else [{"field": "amount", "operator": "eq", "value": 10000 + index}]
            )

    result = {}
    for size in (1, 10, 50, 100):
        policies = [Row(index) for index in range(size)]
        samples = []
        decision = None
        for _ in range(100):
            moment = time.perf_counter()
            decision = evaluate("agent", "payments", "charge", policies, {"amount": 20, "currency": "USD"})
            samples.append((time.perf_counter() - moment) * 1000)
        result[str(size)] = {
            "decision": decision.decision.value,
            "median_ms": _percentile(samples, 0.5),
            "p95_ms": _percentile(samples, 0.95),
            "p99_ms": _percentile(samples, 0.99),
        }
    return result


def _integrity(password: str) -> dict:
    conn = psycopg.connect(host=HOST, port=PG_PORT, dbname=DB, user="agentshield", password=password)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*) FROM (
                SELECT action_request_id FROM audit_logs
                WHERE event_type = 'execution_succeeded'
                GROUP BY action_request_id
                HAVING count(*) > 1
            ) duplicates
            """
        )
        duplicates = int(cur.fetchone()[0])
        cur.execute(
            "SELECT count(*) FROM action_requests WHERE decision = 'BLOCK' AND execution_status = 'succeeded'"
        )
        unauthorized = int(cur.fetchone()[0])
        cur.execute("SELECT count(*) FROM action_requests WHERE execution_status = 'succeeded'")
        succeeded = int(cur.fetchone()[0])
    conn.close()
    return {
        "duplicate_execution_violations": duplicates,
        "unauthorized_execution_violations": unauthorized,
        "succeeded_executions": succeeded,
    }


def main() -> None:
    password = _password()
    _prepare(password)
    process = _server(password)
    state: dict = {}
    try:
        with httpx.Client(base_url=BASE, timeout=10, follow_redirects=False) as http:
            registered = http.post(
                "/auth/register",
                json={"email": f"pace-{uuid.uuid4().hex[:8]}@example.com", "name": "Pace User", "password": "phase81-local-pass"},
            )
            if registered.status_code != 201:
                raise SystemExit(f"register-{registered.status_code}")
            headers = {"X-CSRF-Token": registered.json()["csrf_token"]}
            agents = {}
            for name in ("allow", "block", "hold", "wide"):
                created = http.post("/agents", json={"name": name}, headers=headers)
                if created.status_code != 201:
                    raise SystemExit(f"agent-{created.status_code}")
                agents[name] = created.json()
            specs = {
                "allow": ("ALLOW", [{"field": "amount", "operator": "lte", "value": 100}]),
                "block": ("BLOCK", [{"field": "amount", "operator": "gt", "value": 10}]),
                "hold": ("REQUIRE_APPROVAL", [{"field": "amount", "operator": "lte", "value": 100}]),
            }
            for name, (effect, conditions) in specs.items():
                created = http.post(
                    "/policies",
                    headers=headers,
                    json={
                        "agent_id": agents[name]["id"],
                        "name": effect,
                        "tool": "payments",
                        "action": "charge",
                        "effect": effect,
                        "semantics_version": 2,
                        "conditions": conditions,
                    },
                )
                if created.status_code != 201:
                    raise SystemExit(f"policy-{created.status_code}-{created.text[:120]}")
            _seed_wide(agents["wide"]["id"])
            state = {"cookies": http.cookies, "headers": headers, "agents": agents}
    finally:
        _stop(process)

    report = {
        "profile": "production-limits",
        "characterization": "paced legitimate workload, not saturation",
        "api": BASE,
        "database": DB,
        "evaluator": _evaluator(),
        "workloads": {},
    }

    def allow_calls(http):
        agent = state["agents"]["allow"]
        return [_submit_call(http, agent["id"], agent["api_key"], "allow") for _ in range(20)]

    def block_calls(http):
        agent = state["agents"]["block"]
        return [_submit_call(http, agent["id"], agent["api_key"], "block") for _ in range(20)]

    def hold_calls(http):
        agent = state["agents"]["hold"]
        return [_submit_call(http, agent["id"], agent["api_key"], "approval_submit") for _ in range(12)]

    def wide_calls(http):
        agent = state["agents"]["wide"]
        return [_submit_call(http, agent["id"], agent["api_key"], "allow") for _ in range(15)]

    def read_calls(http):
        headers = state["headers"]
        return [lambda http=http, headers=headers: _record(http.get("/dashboard", headers=headers), "read") for _ in range(20)]

    def execution_calls(http):
        agent = state["agents"]["allow"]
        ids = []
        for _ in range(8):
            response = http.post("/actions", headers={"Authorization": f"Bearer {agent['api_key']}"}, json=_charge(agent["id"]))
            if response.status_code != 201:
                break
            ids.append(response.json()["id"])
            time.sleep(0.2)
        return [
            lambda http=http, action_id=action_id, key=agent["api_key"]: _record(
                http.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {key}"}),
                "execute",
            )
            for action_id in ids
        ]

    def decision_calls(http):
        agent = state["agents"]["hold"]
        action_ids = []
        for _ in range(8):
            response = http.post("/actions", headers={"Authorization": f"Bearer {agent['api_key']}"}, json=_charge(agent["id"]))
            if response.status_code != 201:
                break
            action_ids.append(response.json()["id"])
            time.sleep(0.2)
        headers = state["headers"]
        return [
            lambda http=http, approval_id=approval_id, headers=headers: _record(
                http.post(f"/approvals/{approval_id}/decision", headers=headers, json={"status": "approved", "comment": "paced"}),
                "read",
            )
            for approval_id in _approval_ids(action_ids)
        ]

    def status_calls(http):
        del http
        from agentshield import AgentShield

        agent = state["agents"]["allow"]
        seeded = httpx.post(
            f"{BASE}/actions",
            headers={"Authorization": f"Bearer {agent['api_key']}"},
            json=_charge(agent["id"]),
            timeout=10,
        )
        if seeded.status_code != 201:
            raise SystemExit(f"status-seed-{seeded.status_code}")
        action_id = seeded.json()["id"]
        sdk = AgentShield(api_key=agent["api_key"], base_url=BASE, agent_id=agent["id"])

        def call():
            moment = time.perf_counter()
            try:
                sdk.status(action_id)
                bucket, status = "success", 200
            except Exception:
                bucket, status = "unexpected", 0
            return {"class": bucket, "status": status, "latency_ms": round((time.perf_counter() - moment) * 1000, 3), "decision": None, "simulator": 0}

        return [call for _ in range(20)]

    for name, spacing, factory in (
        ("authorized_submission", 1.2, allow_calls),
        ("blocked_submission", 1.2, block_calls),
        ("approval_submission", 1.2, hold_calls),
        ("approval_decisions", 1.2, decision_calls),
        ("approved_execution", 2.2, execution_calls),
        ("maximum_collection", 1.2, wide_calls),
        ("dashboard_reads", 1.2, read_calls),
        ("sdk_status", 0.6, status_calls),
    ):
        factory.cookies = state["cookies"]
        report["workloads"][name] = _measure(password, name, spacing, factory)

    process = _server(password)
    try:
        records = []
        started = time.perf_counter()
        deadline = started + 300
        peak = 0
        allow = state["agents"]["allow"]
        block = state["agents"]["block"]
        with _client(state["cookies"]) as http:
            while time.perf_counter() < deadline:
                cycle = [
                    _submit_call(http, allow["id"], allow["api_key"], "allow"),
                    _submit_call(http, block["id"], block["api_key"], "block"),
                    lambda http=http, headers=state["headers"]: _record(http.get("/dashboard", headers=headers), "read"),
                ]
                for call in cycle:
                    if time.perf_counter() >= deadline:
                        break
                    records.append(call())
                    time.sleep(1.3)
                peak = max(peak, _connections(password))
        summary = _summary(records, time.perf_counter() - started)
        summary["db_connections_peak"] = peak
        summary["db_connections"] = _connections(password)
        report["workloads"]["paced_five_minutes"] = summary
    finally:
        _stop(process)
    report["integrity"] = _integrity(password)
    OUT.write_text(json.dumps(report, indent=2))
    print(json.dumps({name: item["unexpected"] for name, item in report["workloads"].items()}))
    print(OUT)


if __name__ == "__main__":
    main()
