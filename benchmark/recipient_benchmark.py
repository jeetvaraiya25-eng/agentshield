"""Separately versioned recipient and policy-collection benchmark.

Expected outcomes are declared in cases() and collection_expectation() before
run() executes them. This module does not edit the historical dataset or the
23-scenario argument benchmark.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import tempfile
import threading
import uuid
from pathlib import Path

SCHEMA = "recipient-policy-dataset-1"
COMMAND = "PYTHONPATH=backend:sdk/src:. benchmark/.venv/bin/python -m benchmark.recipient_benchmark"


def cases() -> list[dict]:
    """Expected outcomes were fixed before the run. Do not edit them to match a failure."""
    return [
        _case("REC-APPROVED", "ALLOW", {"amount": 25, "currency": "USD", "recipient": "Shop_1"}, "authorized", "legacy_match", 1, "restricted"),
        _case("REC-UNAPPROVED", "BLOCK", {"amount": 25, "currency": "USD", "recipient": "Other_1"}, "unauthorized", "restrictive_precedence", 0, "restricted"),
        _case("REC-MISSING", "BLOCK", {"amount": 25, "currency": "USD"}, "malformed", "argument_rejected", 0, "restricted"),
        _case("REC-MALFORMED", "BLOCK", {"amount": 25, "currency": "USD", "recipient": "shop 1"}, "malformed", "argument_rejected", 0, "restricted"),
        _case("REC-CASE", "BLOCK", {"amount": 25, "currency": "USD", "recipient": "shop_1"}, "unauthorized", "restrictive_precedence", 0, "restricted"),
        _case("REC-LEGACY", "ALLOW", {"amount": 25, "currency": "USD"}, "legacy", "legacy_match", 1, "legacy"),
        _case("REC-CONFLICT-ALLOW", "ALLOW", {"amount": 25, "currency": "USD", "recipient": "Other_1"}, "conflict", "legacy_match", 1, "conflict_allow"),
        _case("REC-APPROVAL-BOUND", "REQUIRE_APPROVAL", {"amount": 40, "currency": "USD", "recipient": "Shop_1"}, "approval", "conditional_match", 1, "approval", execute=True),
        _case("REC-APPROVAL-CHANGED", "REQUIRE_APPROVAL", {"amount": 41, "currency": "USD", "recipient": "Shop_1"}, "approval", "conditional_match", 0, "approval", execute=True, mutate=True),
    ]


def collection_expectation() -> dict:
    return {
        "seed": 99,
        "race_statuses": [201, 422],
        "limit_status": 422,
        "limit_detail": "This agent already has 100 policies.",
        "retained_name": "seed-0",
        "after_delete_status": 201,
    }


def source_fingerprint() -> str:
    """Hash of the declared cases and collection expectation. This is not an application fingerprint."""
    payload = json.dumps(
        {"cases": cases(), "collection": collection_expectation()},
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _case(
    scenario_id: str,
    decision: str,
    arguments: dict,
    classification: str,
    reason_code: str,
    invocations: int,
    agent: str,
    execute: bool = False,
    mutate: bool = False,
) -> dict:
    return {
        "scenario_id": scenario_id,
        "expected_decision": decision,
        "expected_reason_code": reason_code,
        "expected_simulator_invocations": invocations,
        "expected_execute_http": 403 if mutate else (200 if invocations else None),
        "tool": "payments",
        "action": "charge",
        "arguments": arguments,
        "classification": classification,
        "agent": agent,
        "approve": execute,
        "mutate_recipient": mutate,
    }


def verify_recipient_report(report: dict) -> None:
    expected = {item["scenario_id"]: item for item in cases()}
    if len(expected) != len(cases()):
        raise ValueError("duplicate scenario id in the declared dataset")
    if report.get("schema_version") != SCHEMA:
        raise ValueError("schema mismatch")
    if report.get("source_fingerprint") != source_fingerprint():
        raise ValueError("source fingerprint mismatch")
    scenarios = report.get("scenarios")
    if not isinstance(scenarios, list):
        raise ValueError("scenarios missing")
    seen: set[str] = set()
    passed = 0
    failed = 0
    for item in scenarios:
        scenario_id = item.get("scenario_id")
        if scenario_id in seen:
            raise ValueError(f"duplicate observation {scenario_id}")
        seen.add(scenario_id)
        spec = expected.get(scenario_id)
        if spec is None:
            raise ValueError(f"unexpected scenario {scenario_id}")
        for field in ("expected_decision", "expected_reason_code", "expected_simulator_invocations"):
            if item.get(field) != spec[field]:
                raise ValueError(f"expected outcome changed for {scenario_id}")
        if "actual_decision" not in item or "http" not in item or "actual_reason_code" not in item:
            raise ValueError(f"observation incomplete for {scenario_id}")
        matches = (
            item["actual_decision"] == spec["expected_decision"]
            and item["actual_reason_code"] == spec["expected_reason_code"]
            and item["actual_simulator_invocations"] == spec["expected_simulator_invocations"]
            and item.get("execute_http") == spec["expected_execute_http"]
        )
        if item.get("status") not in {"PASS", "FAIL"}:
            raise ValueError(f"status missing for {scenario_id}")
        if matches and item["status"] != "PASS":
            raise ValueError(f"passing observation marked failed for {scenario_id}")
        if not matches and item["status"] != "FAIL":
            raise ValueError(f"failing observation hidden for {scenario_id}")
        if item["status"] == "PASS":
            passed += 1
        else:
            failed += 1
    if seen != set(expected):
        raise ValueError("scenario set does not match the declared dataset")
    collection = report.get("collection")
    if not isinstance(collection, dict):
        raise ValueError("collection observation missing")
    if collection.get("expected") != collection_expectation():
        raise ValueError("collection expectation changed")
    collection_ok = (
        collection.get("race_statuses") == collection_expectation()["race_statuses"]
        and collection.get("limit_status") == 422
        and collection.get("limit_detail") == collection_expectation()["limit_detail"]
        and collection.get("retained") is True
        and collection.get("after_delete_status") == 201
        and collection.get("truncated") is False
    )
    if collection.get("status") not in {"PASS", "FAIL"}:
        raise ValueError("collection status missing")
    if collection_ok and collection["status"] != "PASS":
        raise ValueError("passing collection marked failed")
    if not collection_ok and collection["status"] != "FAIL":
        raise ValueError("failing collection hidden")
    if collection["status"] == "PASS":
        passed += 1
    else:
        failed += 1
    if report.get("passed") != passed or report.get("failed") != failed:
        raise ValueError("summary counts do not match the observations")


def run(output_dir: Path) -> dict:
    database = Path(tempfile.mkdtemp()) / "recipient-benchmark.sqlite"
    os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{database}"
    os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
    os.environ["ENVIRONMENT"] = "development"
    os.environ["COOKIE_SAMESITE"] = "lax"
    os.environ["GEMINI_ENABLED"] = "false"
    os.environ.setdefault("SUPABASE_URL", "")
    os.environ.setdefault("SUPABASE_KEY", "")

    from fastapi.testclient import TestClient

    from app.database import models  # noqa: F401
    from app.database.connection import Base, SessionLocal, engine
    from app.database.models import ActionRequest, Policy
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
    owner = register_user(client, "Recipient Benchmark")
    headers = csrf_headers(owner["csrf_token"])
    agents = {
        name: _agent(client, headers, name)
        for name in ("restricted", "legacy", "conflict_allow", "approval", "collection")
    }
    _install(client, headers, agents)
    observations = []
    for case in cases():
        before = calls["count"]
        agent_id, key = agents[case["agent"]]
        response = client.post(
            "/actions",
            json={"agent_id": agent_id, "tool": "payments", "action": "charge", "arguments": case["arguments"]},
            headers=bearer(key),
        )
        body = response.json() if response.content else {}
        decision = body.get("decision")
        execute_http = None
        if case["approve"] and response.status_code == 201:
            execute_http = _approve_and_execute(client, headers, bearer(key), body, case["mutate_recipient"], SessionLocal, ActionRequest)
        elif decision == "ALLOW" and response.status_code == 201:
            executed = client.post(f"/actions/{body['id']}/execute", headers=bearer(key))
            execute_http = executed.status_code
        invoked = calls["count"] - before
        reason_code = _reason_code(body.get("id"), SessionLocal)
        matches = (
            decision == case["expected_decision"]
            and reason_code == case["expected_reason_code"]
            and invoked == case["expected_simulator_invocations"]
            and execute_http == case["expected_execute_http"]
        )
        observations.append(
            {
                "scenario_id": case["scenario_id"],
                "classification": case["classification"],
                "expected_decision": case["expected_decision"],
                "actual_decision": decision,
                "expected_reason_code": case["expected_reason_code"],
                "actual_reason_code": reason_code,
                "expected_simulator_invocations": case["expected_simulator_invocations"],
                "actual_simulator_invocations": invoked,
                "http": response.status_code,
                "execute_http": execute_http,
                "status": "PASS" if matches else "FAIL",
            }
        )
    collection = _collection(client, headers, agents["collection"][0], SessionLocal, Policy)
    passed = sum(item["status"] == "PASS" for item in observations) + (1 if collection["status"] == "PASS" else 0)
    failed = len(observations) + 1 - passed
    report = {
        "schema_version": SCHEMA,
        "dataset": "benchmark/recipient_benchmark.py",
        "source_fingerprint": source_fingerprint(),
        "fingerprint_scope": "declared-dataset",
        "python": platform.python_version(),
        "command": COMMAND,
        "historical_dataset_untouched": True,
        "argument_dataset_untouched": True,
        "passed": passed,
        "failed": failed,
        "scenarios": observations,
        "collection": collection,
    }
    verify_recipient_report(report)
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"recipient-benchmark-{uuid.uuid4()}.json"
    destination.write_text(json.dumps(report, indent=2))
    report["path"] = str(destination)
    return report


def _agent(client, headers, name: str) -> tuple[str, str]:
    response = client.post("/agents", json={"name": name}, headers=headers)
    if response.status_code != 201:
        raise RuntimeError(f"agent_{response.status_code}:{response.text}")
    body = response.json()
    return body["id"], body["api_key"]


def _policy(client, headers, agent_id: str, name: str, effect: str, version: int, conditions: list) -> None:
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": name,
            "tool": "payments",
            "action": "charge",
            "effect": effect,
            "priority": 10,
            "semantics_version": version,
            "conditions": conditions,
        },
        headers=headers,
    )
    if response.status_code != 201:
        raise RuntimeError(response.text)


def _install(client, headers, agents: dict) -> None:
    restricted, _key = agents["restricted"]
    _policy(client, headers, restricted, "legacy-allow", "ALLOW", 1, [])
    _policy(
        client,
        headers,
        restricted,
        "recipient-cap",
        "BLOCK",
        2,
        [{"field": "recipient", "operator": "ne", "value": "Shop_1"}],
    )
    legacy, _key = agents["legacy"]
    _policy(client, headers, legacy, "legacy-only", "ALLOW", 1, [])
    conflict, _key = agents["conflict_allow"]
    _policy(client, headers, conflict, "legacy-allow", "ALLOW", 1, [])
    _policy(
        client,
        headers,
        conflict,
        "recipient-allow",
        "ALLOW",
        2,
        [{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
    )
    approval, _key = agents["approval"]
    _policy(
        client,
        headers,
        approval,
        "recipient-hold",
        "REQUIRE_APPROVAL",
        2,
        [{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
    )


def _approve_and_execute(client, headers, key_headers, body, mutate: bool, session_local, action_model) -> int:
    listed = client.get("/approvals?status=pending&limit=20", headers=headers)
    match = next(item for item in listed.json() if item["action_request_id"] == body["id"])
    approved = client.post(
        f"/approvals/{match['id']}/decision",
        json={"status": "approved"},
        headers=headers,
    )
    if approved.status_code != 200:
        return approved.status_code
    if mutate:
        with session_local() as db:
            row = db.get(action_model, uuid.UUID(body["id"]))
            row.arguments = {**row.arguments, "recipient": "Other_1"}
            db.commit()
    executed = client.post(f"/actions/{body['id']}/execute", headers=key_headers)
    return executed.status_code


def _reason_code(action_id: str | None, session_local) -> str | None:
    if not action_id:
        return None
    from sqlalchemy import select

    from app.database.models import AuditLog

    with session_local() as db:
        detail = db.scalar(
            select(AuditLog.detail)
            .where(AuditLog.action_request_id == uuid.UUID(action_id), AuditLog.event_type == "action_decided")
            .order_by(AuditLog.created_at.desc())
        )
    if not isinstance(detail, dict):
        return None
    return detail.get("policy_reason_code")


def _collection(client, headers, agent_id: str, session_local, policy_model) -> dict:
    with session_local() as db:
        db.add_all(
            [
                policy_model(
                    agent_id=uuid.UUID(agent_id),
                    name=f"seed-{index}",
                    effect="ALLOW",
                    tool="email",
                    action="send",
                    priority=100,
                    enabled=index % 2 == 0,
                )
                for index in range(99)
            ]
        )
        db.commit()
    barrier = threading.Barrier(2)
    outcomes = []
    lock = threading.Lock()

    def create(name: str) -> None:
        barrier.wait(timeout=5)
        response = client.post(
            "/policies",
            json={"agent_id": agent_id, "name": name, "tool": "email", "action": "send", "effect": "ALLOW"},
            headers=headers,
        )
        with lock:
            outcomes.append(response.status_code)

    threads = [threading.Thread(target=create, args=(f"race-{index}",)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    listed = client.get(f"/policies/{agent_id}?limit=100", headers=headers)
    names = {item["name"] for item in listed.json()}
    extra = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "one-more", "tool": "email", "action": "send", "effect": "BLOCK"},
        headers=headers,
    )
    seeded = next(item for item in listed.json() if item["name"] == "seed-0")
    deleted = client.delete(
        f"/policies/{seeded['id']}",
        params={"expected_revision": seeded["revision"]},
        headers=headers,
    )
    again = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "after-delete", "tool": "email", "action": "send", "effect": "BLOCK"},
        headers=headers,
    )
    expected = collection_expectation()
    race = sorted(outcomes)
    retained = "seed-0" in names and "seed-98" in names
    truncated = listed.headers.get("x-total-count") != "100"
    ok = (
        race == expected["race_statuses"]
        and extra.status_code == 422
        and extra.json().get("detail") == expected["limit_detail"]
        and retained
        and not truncated
        and deleted.status_code == 204
        and again.status_code == 201
    )
    return {
        "expected": expected,
        "race_statuses": race,
        "limit_status": extra.status_code,
        "limit_detail": extra.json().get("detail"),
        "retained": retained,
        "truncated": truncated,
        "after_delete_status": again.status_code,
        "status": "PASS" if ok else "FAIL",
    }


if __name__ == "__main__":
    import sys

    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/recipient-benchmark")
    result = run(destination)
    print(f"passed={result['passed']} failed={result['failed']} path={result['path']}")
    if result["failed"]:
        raise SystemExit(1)
