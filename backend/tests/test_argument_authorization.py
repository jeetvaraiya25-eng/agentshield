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
    tightened = client.patch(
        f"/policies/{policy['id']}",
        json={"effect": "BLOCK", "expected_revision": policy["revision"]},
        headers=_headers(),
    )
    assert tightened.status_code == 200
    refused = client.post(f"/approvals/{approval_id}/decision", json={"status": "approved"}, headers=_headers())
    assert refused.status_code == 409
    restored = client.patch(
        f"/policies/{policy['id']}",
        json={"effect": "REQUIRE_APPROVAL", "expected_revision": tightened.json()["revision"]},
        headers=_headers(),
    )
    assert restored.status_code == 200
    approved = client.post(f"/approvals/{approval_id}/decision", json={"status": "approved"}, headers=_headers())
    also = client.post(f"/approvals/{other_approval}/decision", json={"status": "approved"}, headers=_headers())
    assert approved.status_code == 200, approved.text
    assert also.status_code == 200, also.text
    client.patch(
        f"/policies/{policy['id']}",
        json={"effect": "BLOCK", "expected_revision": restored.json()["revision"]},
        headers=_headers(),
    )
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
    client.patch(
        f"/policies/{created['id']}",
        json={"enabled": False, "expected_revision": created["revision"]},
        headers=_headers(),
    )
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
    priority = client.patch(
        f"/policies/{created['id']}",
        json={"priority": 7, "expected_revision": created["revision"]},
        headers=_headers(),
    )
    assert priority.status_code == 200, priority.text
    assert priority.json()["conditions"] == [{"field": "amount", "operator": "gt", "value": 100}]
    assert priority.json()["semantics_version"] == 2
    upgraded_from_legacy = _policy(agent_id, "ALLOW", "email", "send")
    upgraded = client.patch(
        f"/policies/{upgraded_from_legacy['id']}",
        json={
            "semantics_version": 2,
            "conditions": [{"field": "to", "operator": "eq", "value": "person@example.com"}],
            "expected_revision": upgraded_from_legacy["revision"],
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
        json={"semantics_version": 1, "conditions": [], "expected_revision": current["revision"]},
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
    conflict = client.patch(
        f"/policies/{created['id']}",
        json={"priority": 11, "expected_revision": 1},
        headers=_headers(),
    )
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


def test_payment_recipient_is_a_simulated_label_and_fails_closed(monkeypatch):
    calls = {"count": 0}
    original = registry.invoke

    def wrapped(tool, action, arguments):
        calls["count"] += 1
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    agent_id = _agent("recipient")
    _policy(agent_id, "ALLOW", "payments", "charge", priority=1)
    cap = _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "recipient", "operator": "ne", "value": "Shop_1"}],
    )
    open_agent = _agent("legacy-pay")
    _policy(open_agent, "ALLOW", "payments", "charge")
    plain = _submit(open_agent, "payments", "charge", _payment())
    assert plain.status_code == 201, plain.text
    assert plain.json()["decision"] == "ALLOW"
    legacy = _submit(agent_id, "payments", "charge", _payment())
    assert legacy.json()["decision"] == "BLOCK"
    approved = _submit(agent_id, "payments", "charge", {**_payment(), "recipient": "Shop_1"})
    assert approved.status_code == 201, approved.text
    assert approved.json()["decision"] == "ALLOW"
    other = _submit(agent_id, "payments", "charge", {**_payment(), "recipient": "shop_1"})
    assert other.json()["decision"] == "BLOCK"
    missing = _submit(agent_id, "payments", "charge", _payment())
    assert missing.json()["decision"] == "BLOCK"
    invalid = _submit(agent_id, "payments", "charge", {**_payment(), "recipient": "shop 1"})
    assert invalid.json()["decision"] == "BLOCK"
    held = _policy(
        agent_id,
        "REQUIRE_APPROVAL",
        "payments",
        "charge",
        semantics_version=2,
        priority=5,
        conditions=[{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
    )
    # The BLOCK ne Shop_1 does not match Shop_1, so the approval rule can match.
    waiting = _submit(agent_id, "payments", "charge", {**_payment(40), "recipient": "Shop_1"})
    assert waiting.json()["decision"] == "REQUIRE_APPROVAL"
    approvals = client.get("/approvals", headers=_headers()).json()
    approval_id = next(item["id"] for item in approvals if item["action_request_id"] == waiting.json()["id"])
    client.patch(
        f"/policies/{cap['id']}",
        json={"enabled": False, "expected_revision": cap["revision"]},
        headers=_headers(),
    )
    # Disabling the block is a field that does not include conditions. The approval rule remains.
    decided = client.post(
        f"/approvals/{approval_id}/decision",
        json={"status": "approved"},
        headers=_headers(),
    )
    assert decided.status_code == 200, decided.text
    client.patch(
        f"/policies/{held['id']}",
        json={"effect": "BLOCK", "expected_revision": held["revision"]},
        headers=_headers(),
    )
    blocked_now = client.post(f"/actions/{waiting.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert blocked_now.status_code == 403
    client.patch(
        f"/policies/{held['id']}",
        json={"effect": "REQUIRE_APPROVAL", "expected_revision": held["revision"] + 1},
        headers=_headers(),
    )
    fresh = _submit(agent_id, "payments", "charge", {**_payment(41), "recipient": "Shop_1"})
    assert fresh.json()["decision"] == "REQUIRE_APPROVAL"
    fresh_approval = next(
        item["id"]
        for item in client.get("/approvals", headers=_headers()).json()
        if item["action_request_id"] == fresh.json()["id"]
    )
    assert client.post(
        f"/approvals/{fresh_approval}/decision",
        json={"status": "approved"},
        headers=_headers(),
    ).status_code == 200
    executed = client.post(f"/actions/{fresh.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert executed.status_code == 200, executed.text
    replay = client.post(f"/actions/{fresh.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert replay.status_code == 409
    assert calls["count"] == 1
    bound = _submit(agent_id, "payments", "charge", {**_payment(42), "recipient": "Shop_1"})
    bound_approval = next(
        item["id"]
        for item in client.get("/approvals", headers=_headers()).json()
        if item["action_request_id"] == bound.json()["id"]
    )
    assert client.post(
        f"/approvals/{bound_approval}/decision",
        json={"status": "approved"},
        headers=_headers(),
    ).status_code == 200
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(bound.json()["id"]))
        row.arguments = {**row.arguments, "recipient": "Other_1"}
        db.commit()
    changed = client.post(f"/actions/{bound.json()['id']}/execute", headers=bearer(_KEYS[agent_id]))
    assert changed.status_code == 403
    assert calls["count"] == 1


def test_stale_revision_cannot_replace_newer_conditions():
    agent_id = _agent("revision")
    created = _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
    )
    saved = client.patch(
        f"/policies/{created['id']}",
        json={
            "conditions": [{"field": "recipient", "operator": "eq", "value": "Shop_2"}],
            "expected_revision": created["revision"],
        },
        headers=_headers(),
    )
    assert saved.status_code == 200, saved.text
    stale = client.patch(
        f"/policies/{created['id']}",
        json={
            "conditions": [],
            "semantics_version": 1,
            "expected_revision": created["revision"],
        },
        headers=_headers(),
    )
    assert stale.status_code == 409, stale.text
    listed = client.get(f"/policies/{agent_id}", headers=_headers()).json()
    current = next(item for item in listed if item["id"] == created["id"])
    assert current["conditions"][0]["value"] == "Shop_2"
    assert current["semantics_version"] == 2


def test_policy_collection_stops_at_one_hundred_and_keeps_existing_rows():
    import threading

    from app.database.models import Policy

    agent_id = _agent("limit")
    with SessionLocal() as db:
        db.add_all(
            [
                Policy(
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
            headers=_headers(),
        )
        with lock:
            outcomes.append(response.status_code)

    threads = [threading.Thread(target=create, args=(f"race-{index}",)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(outcomes) == [201, 422]
    listed = client.get(f"/policies/{agent_id}", headers=_headers())
    assert listed.headers["x-total-count"] == "100"
    extra = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "one-more", "tool": "email", "action": "send", "effect": "BLOCK"},
        headers=_headers(),
    )
    assert extra.status_code == 422
    assert extra.json()["detail"] == "This agent already has 100 policies."
    seeded = next(item for item in listed.json() if item["name"] == "seed-0")
    edited = client.patch(
        f"/policies/{seeded['id']}",
        json={"priority": 3, "expected_revision": seeded["revision"]},
        headers=_headers(),
    )
    assert edited.status_code == 200, edited.text
    assert client.delete(
        f"/policies/{seeded['id']}",
        params={"expected_revision": edited.json()["revision"]},
        headers=_headers(),
    ).status_code == 204
    again = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "after-delete", "tool": "email", "action": "send", "effect": "BLOCK"},
        headers=_headers(),
    )
    assert again.status_code == 201, again.text


def test_recipient_bounds_operators_and_combined_restrictions():
    agent_id = _agent("recipient-bounds")
    _policy(
        agent_id,
        "ALLOW",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[
            {"field": "amount", "operator": "lte", "value": 100},
            {"field": "currency", "operator": "in", "value": ["USD", "EUR"]},
            {"field": "recipient", "operator": "in", "value": ["A", "B" * 64]},
        ],
    )
    _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "recipient", "operator": "not_in", "value": ["A", "B" * 64]}],
    )
    assert _submit(agent_id, "payments", "charge", {**_payment(100), "recipient": "A"}).json()["decision"] == "ALLOW"
    assert _submit(agent_id, "payments", "charge", {**_payment(100), "recipient": "B" * 64}).json()["decision"] == "ALLOW"
    assert _submit(agent_id, "payments", "charge", {**_payment(100), "recipient": "Other_1"}).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "payments", "charge", {**_payment(101), "recipient": "A"}).json()["decision"] == "BLOCK"
    assert _submit(agent_id, "payments", "charge", {**_payment(100, "GBP"), "recipient": "A"}).json()["decision"] == "BLOCK"
    explicit_null = _submit(agent_id, "payments", "charge", {**_payment(), "recipient": None})
    assert explicit_null.json()["decision"] == "BLOCK"
    for value in ("", "B" * 65, "shop 1", 12, True):
        rejected = _submit(agent_id, "payments", "charge", {**_payment(), "recipient": value})
        assert rejected.json()["decision"] == "BLOCK", value
    legacy_only = _agent("recipient-open")
    _policy(legacy_only, "ALLOW", "payments", "charge")
    assert _submit(legacy_only, "payments", "charge", _payment()).json()["decision"] == "ALLOW"
    broad = _agent("recipient-nonmatch")
    _policy(broad, "ALLOW", "payments", "charge", priority=1)
    _policy(
        broad,
        "ALLOW",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
    )
    other = _submit(broad, "payments", "charge", {**_payment(), "recipient": "Other_1"})
    assert other.json()["decision"] == "ALLOW"


def test_revisionless_effect_and_delete_cannot_weaken_a_newer_policy():
    agent_id = _agent("stale-effect")
    created = _policy(
        agent_id,
        "BLOCK",
        "payments",
        "charge",
        semantics_version=2,
        conditions=[{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
    )
    tightened = client.patch(
        f"/policies/{created['id']}",
        json={
            "conditions": [{"field": "recipient", "operator": "eq", "value": "Shop_2"}],
            "expected_revision": created["revision"],
        },
        headers=_headers(),
    )
    assert tightened.status_code == 200, tightened.text
    for field, value in (
        ("effect", "ALLOW"),
        ("priority", 1),
        ("enabled", False),
        ("tool", "email"),
        ("action", "send"),
    ):
        rejected = client.patch(
            f"/policies/{created['id']}",
            json={field: value},
            headers=_headers(),
        )
        assert rejected.status_code == 422, field
        assert rejected.json()["detail"] == "Send the policy revision with this update."
    missing_delete = client.delete(f"/policies/{created['id']}", headers=_headers())
    assert missing_delete.status_code == 422, missing_delete.text
    assert missing_delete.json()["detail"] == "Send the policy revision with this delete."
    stale_effect = client.patch(
        f"/policies/{created['id']}",
        json={"effect": "ALLOW", "expected_revision": created["revision"]},
        headers=_headers(),
    )
    assert stale_effect.status_code == 409, stale_effect.text
    stale_delete = client.delete(
        f"/policies/{created['id']}",
        params={"expected_revision": created["revision"]},
        headers=_headers(),
    )
    assert stale_delete.status_code == 409, stale_delete.text
    listed = client.get(f"/policies/{agent_id}", headers=_headers()).json()
    current = next(item for item in listed if item["id"] == created["id"])
    assert current["effect"] == "BLOCK"
    assert current["enabled"] is True
    assert current["tool"] == "payments"
    assert current["conditions"][0]["value"] == "Shop_2"
    removed = client.delete(
        f"/policies/{created['id']}",
        params={"expected_revision": current["revision"]},
        headers=_headers(),
    )
    assert removed.status_code == 204, removed.text


def test_sqlite_policy_trigger_holds_across_processes(tmp_path):
    import sqlite3
    import subprocess
    import sys

    from sqlalchemy import create_engine, text

    path = tmp_path / "cap.sqlite"
    local = create_engine(f"sqlite+pysqlite:///{path}", connect_args={"timeout": 30})
    Base.metadata.create_all(local)
    agent_id = uuid.uuid4().hex
    with local.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO agents (id, name, description, status, created_at, updated_at) "
                "VALUES (:id, 'cap', '', 'active', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            ),
            {"id": agent_id},
        )
        connection.execute(
            text(
                "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at) "
                "SELECT lower(hex(randomblob(16))), :agent, 'seed-' || value, '', 'ALLOW', 100, 1, '2026-01-01 00:00:00' "
                "FROM json_each(:names)"
            ),
            {"agent": agent_id, "names": "[" + ",".join(f'"{index}"' for index in range(99)) + "]"},
        )
    worker = r"""
import sqlite3, sys
path, agent, name = sys.argv[1:]
connection = sqlite3.connect(path, timeout=30)
try:
    connection.execute(
        "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at) "
        "VALUES (lower(hex(randomblob(16))), ?, ?, '', 'ALLOW', 100, 1, '2026-01-01 00:00:00')",
        (agent, name),
    )
    connection.commit()
    print("ok")
except sqlite3.IntegrityError as exc:
    print("limit" if "policy_limit" in str(exc) else "other")
"""
    script = tmp_path / "insert.py"
    script.write_text(worker)
    processes = [
        subprocess.Popen(
            [sys.executable, str(script), str(path), agent_id, name],
            stdout=subprocess.PIPE,
            text=True,
        )
        for name in ("race-a", "race-b")
    ]
    outputs = sorted(process.communicate(timeout=30)[0].strip() for process in processes)
    assert outputs == ["limit", "ok"], outputs
    with local.connect() as connection:
        count = connection.execute(
            text("SELECT COUNT(*) FROM policies WHERE agent_id = :agent"),
            {"agent": agent_id},
        ).scalar()
    assert count == 100
    above = sqlite3.connect(path, timeout=30)
    above.execute("DROP TRIGGER policies_limit_insert")
    above.execute(
        "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at) "
        "VALUES (lower(hex(randomblob(16))), ?, 'kept-over-limit', '', 'BLOCK', 4, 0, '2026-01-01 00:00:00')",
        (agent_id,),
    )
    above.execute(
        """
        CREATE TRIGGER policies_limit_insert
        BEFORE INSERT ON policies
        FOR EACH ROW
        WHEN (SELECT COUNT(*) FROM policies WHERE agent_id = NEW.agent_id) >= 100
        BEGIN
            SELECT RAISE(ABORT, 'policy_limit');
        END
        """
    )
    above.commit()
    try:
        above.execute(
            "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at) "
            "VALUES (lower(hex(randomblob(16))), ?, 'too-many', '', 'ALLOW', 100, 1, '2026-01-01 00:00:00')",
            (agent_id,),
        )
        above.commit()
        raise AssertionError("the 102nd policy was stored")
    except sqlite3.IntegrityError as exc:
        assert "policy_limit" in str(exc)
    above.execute(
        "UPDATE policies SET priority = 7 WHERE agent_id = ? AND name = 'kept-over-limit'",
        (agent_id,),
    )
    above.execute("DELETE FROM policies WHERE agent_id = ? AND name = 'seed-0'", (agent_id,))
    above.commit()
    remaining = above.execute("SELECT COUNT(*) FROM policies WHERE agent_id = ?", (agent_id,)).fetchone()[0]
    assert remaining == 100
    above.close()
