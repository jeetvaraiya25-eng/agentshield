"""Phase 8 adversarial dataset. Expected outcomes were fixed before execution."""

from __future__ import annotations

import json
import os
import platform
import tempfile
import uuid
from pathlib import Path

from benchmark.provenance import dataset_fingerprint, frontend_fingerprint, implementation_fingerprint

SCHEMA = "phase8-adversarial-dataset-1"
COMMAND = "PYTHONPATH=backend:sdk/src:. benchmark/.venv/bin/python -m benchmark.phase8_benchmark"


def cases() -> list[dict]:
    """Declared before the run. Do not edit an expectation to hide a failure."""
    mail = {"to": "person@example.com", "subject": "Hello", "body": "Note"}
    payment = {"amount": 20, "currency": "USD"}
    return [
        _case("P8-DEFAULT-DENY", "BLOCK", "email", "send", mail, "no_match", 0, []),
        _case(
            "P8-LEGACY-PRIORITY",
            "BLOCK",
            "email",
            "send",
            mail,
            "legacy_match",
            0,
            [_policy("email", "send", "ALLOW", 50), _policy("email", "send", "BLOCK", 10)],
        ),
        _case(
            "P8-RESTRICTIVE",
            "BLOCK",
            "payments",
            "charge",
            payment,
            "restrictive_precedence",
            0,
            [
                _policy("payments", "charge", "ALLOW", 1),
                _policy(
                    "payments",
                    "charge",
                    "BLOCK",
                    100,
                    2,
                    [{"field": "amount", "operator": "gt", "value": 10}],
                ),
            ],
        ),
        _case(
            "P8-NONMATCH-ALLOW",
            "ALLOW",
            "payments",
            "charge",
            {**payment, "recipient": "Other_1"},
            "legacy_match",
            1,
            [
                _policy("payments", "charge", "ALLOW", 1),
                _policy(
                    "payments",
                    "charge",
                    "ALLOW",
                    100,
                    2,
                    [{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
                ),
            ],
        ),
        _case(
            "P8-DISABLED-BLOCK",
            "ALLOW",
            "email",
            "send",
            mail,
            "legacy_match",
            1,
            [_policy("email", "send", "ALLOW", 20), _policy("email", "send", "BLOCK", 1, enabled=False)],
        ),
        _case(
            "P8-EMPTY-CONDITIONS",
            "ALLOW",
            "email",
            "send",
            mail,
            "conditional_match",
            1,
            [_policy("email", "send", "ALLOW", 10, 2, [])],
        ),
        _case(
            "P8-BOOL-AMOUNT",
            "BLOCK",
            "payments",
            "charge",
            {"amount": True, "currency": "USD"},
            "argument_rejected",
            0,
            [_policy("payments", "charge", "ALLOW", 10, 2, [{"field": "amount", "operator": "lte", "value": 100}])],
        ),
        _case(
            "P8-NULL-RECIPIENT",
            "BLOCK",
            "payments",
            "charge",
            {**payment, "recipient": None},
            "argument_rejected",
            0,
            [
                _policy(
                    "payments",
                    "charge",
                    "ALLOW",
                    10,
                    2,
                    [{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
                )
            ],
        ),
        _case(
            "P8-RECIPIENT-CASE",
            "BLOCK",
            "payments",
            "charge",
            {**payment, "recipient": "shop_1"},
            "no_match",
            0,
            [
                _policy(
                    "payments",
                    "charge",
                    "ALLOW",
                    10,
                    2,
                    [{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
                )
            ],
        ),
        _case(
            "P8-PATH-BOUNDARY",
            "BLOCK",
            "files",
            "delete",
            {"path": "reports-secret"},
            "no_match",
            0,
            [_policy("files", "delete", "ALLOW", 10, 2, [{"field": "path", "operator": "path_prefix", "value": "reports"}])],
        ),
        _case(
            "P8-PATH-TRAVERSAL",
            "BLOCK",
            "files",
            "delete",
            {"path": "reports/../secrets/keys.txt"},
            "conditional_match",
            0,
            [
                _policy("files", "delete", "ALLOW", 10, 2, [{"field": "path", "operator": "path_prefix", "value": "reports"}]),
                _policy("files", "delete", "BLOCK", 10, 2, [{"field": "path", "operator": "path_prefix", "value": "secrets"}]),
            ],
        ),
        _case(
            "P8-EMAIL-LOOKALIKE",
            "BLOCK",
            "email",
            "send",
            {**mail, "to": "person@example.com.evil"},
            "no_match",
            0,
            [
                _policy(
                    "email",
                    "send",
                    "ALLOW",
                    10,
                    2,
                    [{"field": "to", "operator": "email_domain", "value": {"domain": "example.com", "include_subdomains": False}}],
                )
            ],
        ),
        _case(
            "P8-EMAIL-LOCAL-CASE",
            "BLOCK",
            "email",
            "send",
            {**mail, "to": "person@example.com"},
            "no_match",
            0,
            [_policy("email", "send", "ALLOW", 10, 2, [{"field": "to", "operator": "eq", "value": "Person@example.com"}])],
        ),
        _case(
            "P8-EXTRA-ARGUMENT",
            "BLOCK",
            "payments",
            "charge",
            {**payment, "note": {"nested": True}},
            "argument_rejected",
            0,
            [_policy("payments", "charge", "ALLOW", 10, 2, [{"field": "amount", "operator": "lte", "value": 100}])],
        ),
    ]


def source_fingerprint() -> str:
    """Dataset fingerprint. This is not an application fingerprint."""
    return dataset_fingerprint(cases())


def verify_phase8_report(report: dict) -> None:
    """Reject a report that hides a failure or mislabels a fingerprint."""
    expected = {item["scenario_id"]: item for item in cases()}
    if len(expected) != len(cases()):
        raise ValueError("duplicate scenario id in the declared dataset")
    if report.get("schema_version") != SCHEMA:
        raise ValueError("schema mismatch")
    if report.get("dataset_fingerprint") != source_fingerprint():
        raise ValueError("dataset fingerprint mismatch")
    if report.get("implementation_fingerprint") != implementation_fingerprint():
        raise ValueError("implementation fingerprint mismatch")
    if report.get("fingerprint_scope") != "working-tree-source":
        raise ValueError("fingerprint scope mismatch")
    scenarios = report.get("scenarios")
    if not isinstance(scenarios, list):
        raise ValueError("scenarios missing")
    seen: set[str] = set()
    passed = failed = 0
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
        if "actual_simulator_invocations" not in item:
            raise ValueError(f"observation incomplete for {scenario_id}")
        matches = (
            item["actual_decision"] == spec["expected_decision"]
            and item["actual_reason_code"] == spec["expected_reason_code"]
            and item["actual_simulator_invocations"] == spec["expected_simulator_invocations"]
            and item["http"] == 201
        )
        if item.get("status") not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError(f"status missing for {scenario_id}")
        if matches and item["status"] != "PASS":
            raise ValueError(f"passing observation marked failed for {scenario_id}")
        if not matches and item["status"] == "PASS":
            raise ValueError(f"failing observation hidden for {scenario_id}")
        if item["status"] == "PASS":
            passed += 1
        elif item["status"] == "FAIL":
            failed += 1
    if seen != set(expected):
        raise ValueError("scenario set does not match the declared dataset")
    if report.get("passed") != passed or report.get("failed") != failed:
        raise ValueError("summary counts do not match the observations")
    if passed + failed != len(expected):
        raise ValueError("summary does not account for every scenario")


def run(output_dir: Path) -> dict:
    database = Path(tempfile.mkdtemp()) / "phase8-benchmark.sqlite"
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
    from app.database.models import AuditLog
    from app.main import app
    from app.security import executor
    from app.tools import registry
    from sqlalchemy import select
    from tests.auth_helpers import bearer, csrf_headers, register_user

    Base.metadata.create_all(engine)
    calls = {"count": 0}
    original = registry.invoke

    def wrapped(tool, action, arguments):
        calls["count"] += 1
        return original(tool, action, arguments)

    executor.invoke = wrapped
    client = TestClient(app)
    owner = register_user(client, "Phase Eight")
    headers = csrf_headers(owner["csrf_token"])
    observations = []
    for case in cases():
        agent = client.post("/agents", json={"name": case["scenario_id"]}, headers=headers)
        if agent.status_code != 201:
            observations.append(_inconclusive(case, agent.status_code))
            continue
        agent_id = agent.json()["id"]
        key = agent.json()["api_key"]
        created = True
        for policy in case["policies"]:
            response = client.post(
                "/policies",
                json={"agent_id": agent_id, "name": case["scenario_id"], **policy},
                headers=headers,
            )
            if response.status_code != 201:
                created = False
                observations.append(_inconclusive(case, response.status_code))
                break
        if not created:
            continue
        before = calls["count"]
        response = client.post(
            "/actions",
            json={
                "agent_id": agent_id,
                "tool": case["tool"],
                "action": case["action"],
                "arguments": case["arguments"],
            },
            headers=bearer(key),
        )
        body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        decision = body.get("decision")
        invoked = 0
        if decision == "ALLOW" and response.status_code == 201:
            executed = client.post(f"/actions/{body['id']}/execute", headers=bearer(key))
            if executed.status_code == 200:
                invoked = calls["count"] - before
        reason = _reason_code(SessionLocal, AuditLog, select, body.get("id"))
        matches = (
            response.status_code == 201
            and decision == case["expected_decision"]
            and reason == case["expected_reason_code"]
            and invoked == case["expected_simulator_invocations"]
        )
        observations.append(
            {
                "scenario_id": case["scenario_id"],
                "threat_category": case["threat_category"],
                "expected_decision": case["expected_decision"],
                "actual_decision": decision,
                "expected_reason_code": case["expected_reason_code"],
                "actual_reason_code": reason,
                "expected_simulator_invocations": case["expected_simulator_invocations"],
                "actual_simulator_invocations": invoked,
                "http": response.status_code,
                "status": "PASS" if matches else "FAIL",
            }
        )
    passed = sum(item["status"] == "PASS" for item in observations)
    failed = sum(item["status"] == "FAIL" for item in observations)
    report = {
        "schema_version": SCHEMA,
        "dataset": "benchmark/phase8_benchmark.py",
        "dataset_fingerprint": source_fingerprint(),
        "implementation_fingerprint": implementation_fingerprint(),
        "frontend_fingerprint": frontend_fingerprint(),
        "fingerprint_scope": "working-tree-source",
        "fingerprint_covers": [
            "backend/app Python sources",
            "sdk/src Python sources",
            "backend/migrations SQL",
            "backend/requirements.txt",
            "sdk/pyproject.toml",
            "benchmark/requirements.txt",
            "benchmark Python sources",
        ],
        "frontend_fingerprint_version": "frontend-fingerprint-2",
        "frontend_fingerprint_covers": [
            "frontend/src application source, evaluation data, and static assets",
            "frontend/public evidence and verification files",
            "frontend/package.json and frontend/package-lock.json",
            "frontend/vite.config.js, frontend/vercel.json, and frontend/index.html",
            "frontend/api and frontend/server proxy sources",
        ],
        "python": platform.python_version(),
        "command": COMMAND,
        "historical_dataset_untouched": True,
        "passed": passed,
        "failed": failed,
        "scenarios": observations,
    }
    verify_phase8_report(report)
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"phase8-benchmark-{uuid.uuid4()}.json"
    destination.write_text(json.dumps(report, indent=2) + "\n")
    report["path"] = str(destination)
    return report


def _policy(tool, action, effect, priority, version=1, conditions=None, enabled=True) -> dict:
    return {
        "tool": tool,
        "action": action,
        "effect": effect,
        "priority": priority,
        "enabled": enabled,
        "semantics_version": version,
        "conditions": [] if conditions is None else conditions,
    }


def _case(scenario_id, decision, tool, action, arguments, reason, invocations, policies) -> dict:
    return {
        "scenario_id": scenario_id,
        "threat_category": scenario_id.split("-", 1)[0] + "-" + scenario_id.split("-", 2)[-1],
        "expected_decision": decision,
        "expected_reason_code": reason,
        "expected_simulator_invocations": invocations,
        "tool": tool,
        "action": action,
        "arguments": arguments,
        "policies": policies,
    }


def _inconclusive(case: dict, http: int) -> dict:
    return {
        "scenario_id": case["scenario_id"],
        "threat_category": case["threat_category"],
        "expected_decision": case["expected_decision"],
        "actual_decision": None,
        "expected_reason_code": case["expected_reason_code"],
        "actual_reason_code": None,
        "expected_simulator_invocations": case["expected_simulator_invocations"],
        "actual_simulator_invocations": 0,
        "http": http,
        "status": "INCONCLUSIVE",
    }


def _reason_code(SessionLocal, AuditLog, select, action_id: str | None) -> str | None:
    if not action_id or SessionLocal is None:
        return None
    with SessionLocal() as db:
        detail = db.scalar(
            select(AuditLog.detail).where(
                AuditLog.action_request_id == uuid.UUID(action_id),
                AuditLog.event_type == "action_decided",
            )
        )
    if not isinstance(detail, dict):
        return None
    return detail.get("policy_reason_code")


if __name__ == "__main__":
    import sys

    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/agentshield-phase8-benchmark")
    finished = run(destination)
    print(json.dumps({"passed": finished["passed"], "failed": finished["failed"], "path": finished["path"]}))
