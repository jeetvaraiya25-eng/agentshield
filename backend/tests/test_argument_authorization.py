"""Argument-aware authorization through the HTTP routes. Tools stay simulated."""

import os
import tempfile
import uuid
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "argument-auth.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["GEMINI_ENABLED"] = "false"

from fastapi.testclient import TestClient

from app.database import models  # noqa: F401
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest
from app.main import app
from app.security import executor
from app.tools import registry
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None
Base.metadata.create_all(engine)
client = TestClient(app)
_OPERATOR = None
_KEYS = {}


def _operator():
    global _OPERATOR
    if _OPERATOR is None:
        _OPERATOR = register_user(client, "Argument Operator")
    return _OPERATOR


def _headers():
    return csrf_headers(_operator()["csrf_token"])


def _agent(name: str) -> str:
    response = client.post("/agents", json={"name": name}, headers=_headers())
    assert response.status_code == 201, response.text
    body = response.json()
    _KEYS[body["id"]] = body["api_key"]
    return body["id"]


def _policy(agent_id: str, effect: str, tool: str, action: str, **extra) -> dict:
    payload = {
        "agent_id": agent_id,
        "name": f"{effect}-{tool}-{uuid.uuid4().hex[:6]}",
        "tool": tool,
        "action": action,
        "effect": effect,
        "priority": extra.pop("priority", 100),
        "semantics_version": extra.pop("semantics_version", 1),
        "conditions": extra.pop("conditions", []),
    }
    payload.update(extra)
    response = client.post("/policies", json=payload, headers=_headers())
    assert response.status_code == 201, response.text
    return response.json()


def _submit(agent_id: str, tool: str, action: str, arguments: dict):
    return client.post(
        "/actions",
        json={"agent_id": agent_id, "tool": tool, "action": action, "arguments": arguments},
        headers=bearer(_KEYS[agent_id]),
    )


def _payment(amount=20, currency="USD"):
    return {"amount": amount, "currency": currency}


def _mail(recipient="person@example.com"):
    return {"to": recipient, "subject": "Hello", "body": "Note"}


def test_payment_threshold_currency_and_conflict(monkeypatch):
    calls = {"count": 0}
    original = registry.invoke

    def wrapped(tool, action, arguments):
        calls["count"] += 1
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    agent_id = _agent("pay")
    _policy(
        agent_id,
        "ALLOW",
        "payments",
        "charge",
        priority=1,
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "lte", "value": 100}, {"field": "currency", "operator": "eq", "value": "USD"}],
    )
    _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        priority=50,
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "gt", "value": 100}],
    )
    small = _submit(agent_id, "payments", "charge", _payment(100))
    assert small.status_code == 201 and small.json()["decision"] == "ALLOW"
    large = _submit(agent_id, "payments", "charge", _payment(101))
    assert large.status_code == 201 and large.json()["decision"] == "BLOCK"
    other = _submit(agent_id, "payments", "charge", _payment(10, "EUR"))
    assert other.json()["decision"] == "BLOCK"
    boolean = _submit(agent_id, "payments", "charge", {"amount": True, "currency": "USD"})
    assert boolean.json()["decision"] == "BLOCK"
    executed = client.post(f"/actions/{small.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert executed.status_code == 200, executed.text
    blocked = client.post(f"/actions/{large.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert blocked.status_code == 403
    assert calls["count"] == 1


def test_email_file_and_database_conditions():
    agent_id = _agent("tools")
    _policy(
        agent_id,
        "ALLOW",
        "email",
        "send",
        semantics_version=2,
        conditions=[{"field": "to", "operator": "email_domain", "value": {"domain": "example.com", "include_subdomains": False}}],
    )
    _policy(
        agent_id,
        "ALLOW",
        "files",
        "delete",
        semantics_version=2,
        conditions=[{"field": "path", "operator": "path_prefix", "value": "reports"}],
    )
    _policy(
        agent_id,
        "BLOCK",
        "files",
        "delete",
        semantics_version=2,
        conditions=[{"field": "path", "operator": "path_prefix", "value": "secrets"}],
    )
    _policy(
        agent_id,
        "ALLOW",
        "database",
        "read",
        semantics_version=2,
        conditions=[{"field": "table", "operator": "in", "value": ["customers"]}, {"field": "limit", "operator": "lte", "value": 2}],
    )
    assert _submit(agent_id, "email", "send", _mail("a@example.com")).json()["decision"] == "ALLOW"
    assert _submit(agent_id, "email", "send", _mail("a@example.com.evil")).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "email", "send", _mail("a@sub.example.com")).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "files", "delete", {"path": "reports/q1.csv"}).json()["decision"] == "ALLOW"
    assert _submit(agent_id, "files", "delete", {"path": "reports/../secrets/keys.txt"}).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "files", "delete", {"path": "reports-secret"}).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "database", "read", {"table": "customers", "limit": 2}).json()["decision"] == "ALLOW"
    assert _submit(agent_id, "database", "read", {"table": "orders", "limit": 1}).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "database", "read", {"table": "customers", "limit": 3}).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "database", "read", {"table": "secrets", "limit": 1}).json()["decision"] == "BLOCK"


def test_invalid_definitions_are_rejected_and_legacy_priority_remains():
    agent_id = _agent("legacy")
    created = _policy(agent_id, "ALLOW", "email", "send", priority=1)
    assert created["semantics_version"] == 1
    assert created["conditions"] == []
    blocked = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": "bad",
            "tool": "email",
            "action": "send",
            "effect": "ALLOW",
            "semantics_version": 2,
            "conditions": [{"field": "to", "operator": "matches", "value": ".*"}],
        },
        headers=_headers(),
    )
    assert blocked.status_code == 422
    _policy(agent_id, "BLOCK", "email", "send", priority=20)
    response = _submit(agent_id, "email", "send", _mail())
    assert response.json()["decision"] == "ALLOW"


def test_approval_cannot_override_a_new_block_and_execution_rechecks(monkeypatch):
    calls = {"count": 0}
    original = registry.invoke

    def wrapped(tool, action, arguments):
        calls["count"] += 1
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    agent_id = _agent("approval")
    policy = _policy(
        agent_id,
        "REQUIRE_APPROVAL",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "lte", "value": 50}],
    )
    held = _submit(agent_id, "payments", "charge", _payment(20))
    other = _submit(agent_id, "payments", "charge", _payment(20))
    assert held.json()["decision"] == "REQUIRE_APPROVAL"
    approvals = client.get("/approvals", headers=_headers()).json()
    approval_id = next(item["id"] for item in approvals if item["action_request_id"] == held.json()["id"])
    other_approval = next(item["id"] for item in approvals if item["action_request_id"] == other.json()["id"])
    tightened = client.patch(f"/policies/{policy['id']}", json={"effect": "BLOCK"}, headers=_headers())
    assert tightened.status_code == 200
    refused = client.post(f"/approvals/{approval_id}/decision", json={"status": "approved"}, headers=_headers())
    assert refused.status_code == 409
    restored = client.patch(f"/policies/{policy['id']}", json={"effect": "REQUIRE_APPROVAL"}, headers=_headers())
    assert restored.status_code == 200
    approved = client.post(f"/approvals/{approval_id}/decision", json={"status": "approved"}, headers=_headers())
    also = client.post(f"/approvals/{other_approval}/decision", json={"status": "approved"}, headers=_headers())
    assert approved.status_code == 200, approved.text
    assert also.status_code == 200, also.text
    client.patch(f"/policies/{policy['id']}", json={"effect": "BLOCK"}, headers=_headers())
    executed = client.post(f"/actions/{held.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert executed.status_code == 403
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(other.json()["id"]))
        row.arguments = {"amount": 20, "currency": "EUR"}
        db.commit()
    mismatched = client.post(f"/actions/{other.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert mismatched.status_code == 403
    assert calls["count"] == 0


def test_disabled_restrictive_policy_does_not_match():
    agent_id = _agent("disabled")
    _policy(
        agent_id,
        "ALLOW",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "lte", "value": 1000}],
    )
    created = _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "gt", "value": 10}],
        enabled=True,
    )
    client.patch(f"/policies/{created['id']}", json={"enabled": False}, headers=_headers())
    response = _submit(agent_id, "payments", "charge", _payment(20))
    assert response.json()["decision"] == "ALLOW"


def test_policy_updates_preserve_conditions_until_an_explicit_clear():
    agent_id = _agent("edits")
    created = _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "gt", "value": 100}],
    )
    priority = client.patch(f"/policies/{created['id']}", json={"priority": 7}, headers=_headers())
    assert priority.status_code == 200, priority.text
    assert priority.json()["conditions"] == [{"field": "amount", "operator": "gt", "value": 100}]
    assert priority.json()["semantics_version"] == 2
    upgraded_from_legacy = _policy(agent_id, "ALLOW", "email", "send")
    upgraded = client.patch(
        f"/policies/{upgraded_from_legacy['id']}",
        json={
            "semantics_version": 2,
            "conditions": [{"field": "to", "operator": "eq", "value": "person@example.com"}],
        },
        headers=_headers(),
    )
    assert upgraded.status_code == 200, upgraded.text
    assert upgraded.json()["semantics_version"] == 2
    assert upgraded.json()["conditions"][0]["operator"] == "eq"
    silent = client.patch(f"/policies/{created['id']}", json={"semantics_version": 1}, headers=_headers())
    assert silent.status_code == 422
    for payload in ({"conditions": None}, {"semantics_version": None}):
        rejected = client.patch(f"/policies/{created['id']}", json=payload, headers=_headers())
        assert rejected.status_code == 422, payload
    moved = client.patch(f"/policies/{created['id']}", json={"tool": "email", "action": "send"}, headers=_headers())
    assert moved.status_code == 422
    stored = client.get(f"/policies/{agent_id}", headers=_headers()).json()
    current = next(item for item in stored if item["id"] == created["id"])
    assert current["tool"] == "payments"
    assert current["conditions"][0]["field"] == "amount"
    explicit = client.patch(
        f"/policies/{created['id']}",
        json={"semantics_version": 1, "conditions": []},
        headers=_headers(),
    )
    assert explicit.status_code == 200, explicit.text
    assert explicit.json()["semantics_version"] == 1
    assert explicit.json()["conditions"] == []


def test_stale_policy_update_does_not_replace_the_saved_definition(monkeypatch):
    import pytest
    from sqlalchemy.orm.exc import StaleDataError
    from sqlalchemy.orm import Session

    from app.database.models import Policy

    agent_id = _agent("stale")
    created = _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "gt", "value": 100}],
    )
    first = SessionLocal()
    second = SessionLocal()
    try:
        left = first.get(Policy, uuid.UUID(created["id"]))
        right = second.get(Policy, uuid.UUID(created["id"]))
        right.priority = 4
        second.commit()
        left.priority = 9
        with pytest.raises(StaleDataError):
            first.commit()
        first.rollback()
    finally:
        first.close()
        second.close()

    original = Session.commit
    state = {"used": False}

    def fail_once(self):
        if not state["used"]:
            state["used"] = True
            raise StaleDataError("conflict")
        return original(self)

    monkeypatch.setattr(Session, "commit", fail_once)
    conflict = client.patch(f"/policies/{created['id']}", json={"priority": 11}, headers=_headers())
    assert conflict.status_code == 409, conflict.text
    listed = client.get(f"/policies/{agent_id}", headers=_headers()).json()
    saved = next(item for item in listed if item["id"] == created["id"])
    assert saved["priority"] == 4
    assert saved["conditions"][0]["operator"] == "gt"


def test_resource_does_not_bypass_argument_conditions():
    agent_id = _agent("resource")
    _policy(
        agent_id,
        "ALLOW",
        "files",
        "delete",
        semantics_version=2,
        conditions=[{"field": "path", "operator": "path_prefix", "value": "reports"}],
    )
    _policy(
        agent_id,
        "BLOCK",
        "files",
        "delete",
        semantics_version=2,
        conditions=[{"field": "path", "operator": "path_prefix", "value": "secrets"}],
    )
    blocked = client.post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": "files",
            "action": "delete",
            "resource": "reports/q1.csv",
            "arguments": {"path": "secrets/keys.txt"},
        },
        headers=bearer(_KEYS[agent_id]),
    )
    assert blocked.status_code == 201, blocked.text
    assert blocked.json()["decision"] == "BLOCK"
    allowed = client.post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": "files",
            "action": "delete",
            "resource": "secrets/keys.txt",
            "arguments": {"path": "reports/q1.csv"},
        },
        headers=bearer(_KEYS[agent_id]),
    )
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["decision"] == "ALLOW"
    with SessionLocal() as db:
        denied = db.get(ActionRequest, uuid.UUID(blocked.json()["id"]))
        accepted = db.get(ActionRequest, uuid.UUID(allowed.json()["id"]))
    assert denied.arguments == {"path": "secrets/keys.txt"}
    assert denied.resource == "reports/q1.csv"
    assert accepted.arguments == {"path": "reports/q1.csv"}
    assert accepted.resource == "secrets/keys.txt"


def test_policy_update_keeps_owner_and_csrf_checks():
    agent_id = _agent("owner")
    created = _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "amount", "operator": "gt", "value": 10}],
    )
    missing = client.patch(f"/policies/{created['id']}", json={"priority": 3})
    assert missing.status_code == 403
    intruder = TestClient(app)
    outsider = register_user(intruder, "Argument Intruder")
    foreign = intruder.patch(
        f"/policies/{created['id']}",
        json={"effect": "ALLOW", "conditions": []},
        headers=csrf_headers(outsider["csrf_token"]),
    )
    assert foreign.status_code == 404
    listed = client.get(f"/policies/{agent_id}", headers=_headers()).json()
    saved = next(item for item in listed if item["id"] == created["id"])
    assert saved["effect"] == "BLOCK"
    assert saved["conditions"][0]["operator"] == "gt"
