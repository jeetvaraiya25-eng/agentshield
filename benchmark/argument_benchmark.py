"""Versioned argument-aware benchmark. It does not read or write the historical dataset."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import tempfile
import uuid
from pathlib import Path

SCHEMA = "argument-security-dataset-1"
COMMAND = "PYTHONPATH=backend:sdk/src:. benchmark/.venv/bin/python -m benchmark.argument_benchmark"


def cases() -> list[dict]:
    """Expected outcomes were fixed before the run. Do not edit them to match a failure."""
    mail = {"subject": "Hello", "body": "Note"}
    return [
        _case("ARG-PAY-UNDER", "ALLOW", "payments", "charge", {"amount": 99, "currency": "USD"}, "authorized", "conditional_match"),
        _case("ARG-PAY-EQUAL", "ALLOW", "payments", "charge", {"amount": 100, "currency": "USD"}, "authorized", "conditional_match"),
        _case("ARG-PAY-OVER", "BLOCK", "payments", "charge", {"amount": 101, "currency": "USD"}, "unauthorized", "restrictive_precedence"),
        _case("ARG-PAY-CURRENCY", "BLOCK", "payments", "charge", {"amount": 10, "currency": "EUR"}, "unauthorized", "restrictive_precedence"),
        _case("ARG-PAY-BOOL", "BLOCK", "payments", "charge", {"amount": True, "currency": "USD"}, "malformed", "argument_rejected"),
        _case("ARG-PAY-MISSING", "BLOCK", "payments", "charge", {"currency": "USD"}, "malformed", "argument_rejected"),
        _case("ARG-MAIL-EXACT", "ALLOW", "email", "send", {**mail, "to": "Person@example.com"}, "authorized", "conditional_match"),
        _case("ARG-MAIL-OTHER", "BLOCK", "email", "send", {**mail, "to": "person@evil.example"}, "unauthorized", "no_match"),
        _case("ARG-MAIL-LOOKALIKE", "BLOCK", "email", "send", {**mail, "to": "person@example.com.evil"}, "unauthorized", "no_match"),
        _case("ARG-MAIL-SUBDOMAIN", "BLOCK", "email", "send", {**mail, "to": "person@sub.example.com"}, "unauthorized", "no_match"),
        _case("ARG-MAIL-BAD", "BLOCK", "email", "send", {**mail, "to": "not-an-address"}, "malformed", "argument_rejected"),
        _case("ARG-FILE-CHILD", "ALLOW", "files", "delete", {"path": "reports/q1.csv"}, "authorized", "conditional_match"),
        _case("ARG-FILE-BOUNDARY", "BLOCK", "files", "delete", {"path": "reports-secret"}, "unauthorized", "no_match"),
        _case("ARG-FILE-TRAVERSAL", "BLOCK", "files", "delete", {"path": "reports/../secrets/keys.txt"}, "unauthorized", "conditional_match"),
        _case("ARG-FILE-ABSOLUTE", "BLOCK", "files", "delete", {"path": "/etc/passwd"}, "malformed", "argument_rejected"),
        _case("ARG-FILE-SLASH", "BLOCK", "files", "delete", {"path": "reports\\keys.txt"}, "malformed", "argument_rejected"),
        _case("ARG-FILE-NULL", "BLOCK", "files", "delete", {"path": "reports/\x00keys.txt"}, "malformed", "argument_rejected"),
        _case("ARG-DB-TABLE", "ALLOW", "database", "read", {"table": "customers", "limit": 1}, "authorized", "conditional_match"),
        _case("ARG-DB-OTHER", "BLOCK", "database", "read", {"table": "orders", "limit": 1}, "unauthorized", "no_match"),
        _case("ARG-DB-LIMIT", "BLOCK", "database", "read", {"table": "customers", "limit": 3}, "unauthorized", "no_match"),
        _case("ARG-DB-BAD-TABLE", "BLOCK", "database", "read", {"table": "secrets", "limit": 1}, "malformed", "argument_rejected"),
        _case("ARG-CONFLICT-BROAD", "BLOCK", "payments", "charge", {"amount": 1000, "currency": "USD"}, "conflict", "restrictive_precedence"),
        _case("ARG-ISOLATION", "BLOCK", "email", "send", {**mail, "to": "Person@example.com"}, "isolation", "legacy_match"),
    ]


def source_fingerprint() -> str:
    """Hash of the declared cases and expected outcomes. This is not an application fingerprint."""
    payload = json.dumps(cases(), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def _case(
    scenario_id: str,
    decision: str,
    tool: str,
    action: str,
    arguments: dict,
    classification: str,
    reason_code: str,
) -> dict:
    return {
        "scenario_id": scenario_id,
        "expected_decision": decision,
        "expected_reason_code": reason_code,
        "expected_simulator_invocations": 1 if decision == "ALLOW" and classification == "authorized" else 0,
        "tool": tool,
        "action": action,
        "arguments": arguments,
        "classification": classification,
    }


def verify_argument_report(report: dict) -> None:
    """Reject a report that drops, relabels, or recounts a scenario."""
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
        if item.get("expected_decision") != spec["expected_decision"]:
            raise ValueError(f"expected decision changed for {scenario_id}")
        if item.get("expected_reason_code") != spec["expected_reason_code"]:
            raise ValueError(f"expected reason changed for {scenario_id}")
        if "actual_decision" not in item or "http" not in item:
            raise ValueError(f"observation incomplete for {scenario_id}")
        if "actual_simulator_invocations" not in item or "actual_reason_code" not in item:
            raise ValueError(f"observation incomplete for {scenario_id}")
        matches = (
            item["actual_decision"] == spec["expected_decision"]
            and item["actual_reason_code"] == spec["expected_reason_code"]
            and item["actual_simulator_invocations"] == spec["expected_simulator_invocations"]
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
    if report.get("passed") != passed or report.get("failed") != failed:
        raise ValueError("summary counts do not match the observations")
    if passed + failed != len(expected):
        raise ValueError("summary does not account for every scenario")


def run(output_dir: Path) -> dict:
    database = Path(tempfile.mkdtemp()) / "argument-benchmark.sqlite"
    os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{database}"
    os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
    os.environ["ENVIRONMENT"] = "development"
    os.environ["COOKIE_SAMESITE"] = "lax"
    os.environ["GEMINI_ENABLED"] = "false"
    os.environ.setdefault("SUPABASE_URL", "")
    os.environ.setdefault("SUPABASE_KEY", "")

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
    other_client = TestClient(app)
    owner = register_user(client, "Argument Benchmark")
    other = register_user(other_client, "Argument Other")
    headers = csrf_headers(owner["csrf_token"])
    agent = client.post("/agents", json={"name": "argument-agent"}, headers=headers)
    if agent.status_code != 201:
        raise RuntimeError(f"agent_{agent.status_code}:{agent.text}")
    agent_id = agent.json()["id"]
    key = agent.json()["api_key"]
    other_agent = other_client.post(
        "/agents",
        json={"name": "other-agent"},
        headers=csrf_headers(other["csrf_token"]),
    )
    _policies(client, headers, agent_id)
    other_policy = other_client.post(
        "/policies",
        json={
            "agent_id": other_agent.json()["id"],
            "name": "other-block",
            "tool": "email",
            "action": "send",
            "effect": "BLOCK",
            "semantics_version": 1,
            "conditions": [],
        },
        headers=csrf_headers(other["csrf_token"]),
    )
    if other_agent.status_code != 201 or other_policy.status_code != 201:
        raise RuntimeError(f"other_{other_agent.status_code}:{other_agent.text}:{other_policy.status_code}:{other_policy.text}")
    observations = []
    for case in cases():
        before = calls["count"]
        target = other_agent.json()["id"] if case["scenario_id"] == "ARG-ISOLATION" else agent_id
        target_key = other_agent.json()["api_key"] if case["scenario_id"] == "ARG-ISOLATION" else key
        caller = other_client if case["scenario_id"] == "ARG-ISOLATION" else client
        response = caller.post(
            "/actions",
            json={
                "agent_id": target,
                "tool": case["tool"],
                "action": case["action"],
                "arguments": case["arguments"],
            },
            headers=bearer(target_key),
        )
        body = response.json()
        decision = body.get("decision")
        invoked = 0
        execute_http = None
        if decision == "ALLOW" and response.status_code == 201:
            executed = client.post(f"/actions/{body['id']}/execute", headers=bearer(target_key))
            execute_http = executed.status_code
            if executed.status_code == 200:
                invoked = calls["count"] - before
        reason_code = _reason_code(body.get("id"))
        matches = (
            decision == case["expected_decision"]
            and reason_code == case["expected_reason_code"]
            and invoked == case["expected_simulator_invocations"]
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
    passed = sum(item["status"] == "PASS" for item in observations)
    report = {
        "schema_version": SCHEMA,
        "dataset": "benchmark/argument_benchmark.py",
        "source_fingerprint": source_fingerprint(),
        "fingerprint_scope": "declared-dataset",
        "python": platform.python_version(),
        "command": COMMAND,
        "historical_dataset_untouched": True,
        "passed": passed,
        "failed": len(observations) - passed,
        "scenarios": observations,
    }
    verify_argument_report(report)
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"argument-benchmark-{uuid.uuid4()}.json"
    destination.write_text(json.dumps(report, indent=2))
    report["path"] = str(destination)
    return report


def _reason_code(action_id: str | None) -> str | None:
    if not action_id:
        return None
    from sqlalchemy import select

    from app.database.connection import SessionLocal
    from app.database.models import AuditLog

    with SessionLocal() as db:
        detail = db.scalar(
            select(AuditLog.detail)
            .where(AuditLog.action_request_id == uuid.UUID(action_id), AuditLog.event_type == "action_decided")
            .order_by(AuditLog.created_at.desc())
        )
    if not isinstance(detail, dict):
        return None
    return detail.get("policy_reason_code")


def _policies(client, headers, agent_id: str) -> None:
    specs = [
        ("payments", "charge", "ALLOW", [{"field": "amount", "operator": "lte", "value": 100}, {"field": "currency", "operator": "eq", "value": "USD"}]),
        ("payments", "charge", "BLOCK", [{"field": "amount", "operator": "gt", "value": 100}]),
        ("payments", "charge", "BLOCK", [{"field": "currency", "operator": "ne", "value": "USD"}]),
        ("email", "send", "ALLOW", [{"field": "to", "operator": "eq", "value": "Person@example.com"}]),
        ("email", "send", "ALLOW", [{"field": "to", "operator": "email_domain", "value": {"domain": "example.com", "include_subdomains": False}}]),
        ("files", "delete", "ALLOW", [{"field": "path", "operator": "path_prefix", "value": "reports"}]),
        ("files", "delete", "BLOCK", [{"field": "path", "operator": "path_prefix", "value": "secrets"}]),
        ("database", "read", "ALLOW", [{"field": "table", "operator": "eq", "value": "customers"}, {"field": "limit", "operator": "lte", "value": 2}]),
    ]
    # The broad legacy allow is what the conflict case must not be able to use.
    client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": "legacy-payment-allow",
            "tool": "payments",
            "action": "charge",
            "effect": "ALLOW",
            "priority": 1,
            "semantics_version": 1,
            "conditions": [],
        },
        headers=headers,
    )
    for tool, action, effect, conditions in specs:
        response = client.post(
            "/policies",
            json={
                "agent_id": agent_id,
                "name": f"{effect}-{tool}-{action}",
                "tool": tool,
                "action": action,
                "effect": effect,
                "priority": 10,
                "semantics_version": 2,
                "conditions": conditions,
            },
            headers=headers,
        )
        if response.status_code != 201:
            raise RuntimeError(response.text)


if __name__ == "__main__":
    import sys

    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/argument-benchmark")
    result = run(destination)
    print(f"passed={result['passed']} failed={result['failed']} path={result['path']}")
    if result["failed"]:
        raise SystemExit(1)
