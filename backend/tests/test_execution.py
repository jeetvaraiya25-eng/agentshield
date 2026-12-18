"""API tests for one-time simulated tool execution. No external tool is called."""

import json
import os
import tempfile
import uuid

import pytest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "execution.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from pydantic import ValidationError

from app.config import Settings, settings
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Approval, AuditLog
from app.database import models  # noqa: F401
from app.main import app
from app.security import executor
from app.tools.registry import (
    REGISTRY,
    InvalidToolArguments,
    ToolExecutionFailed,
    ToolNotRegistered,
    UncertainToolOutcome,
    invoke,
    prepare,
)
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None
Base.metadata.create_all(engine)

client = TestClient(app)
_OPERATOR: dict[str, str] | None = None
_KEYS: dict[str, str] = {}
_CREDENTIALS: dict[str, str] = {}

_EMAIL = {"to": "person@example.com", "subject": "Hello", "body": "A short note"}


def _operator() -> dict[str, str]:
    global _OPERATOR
    if _OPERATOR is None:
        _OPERATOR = register_user(client, "Execution Operator")
    return _OPERATOR


def _agent(name: str) -> str:
    operator = _operator()
    response = client.post("/agents", json={"name": name}, headers=csrf_headers(operator["csrf_token"]))
    assert response.status_code == 201, response.text
    body = response.json()
    _KEYS[body["id"]] = body["api_key"]
    _CREDENTIALS[body["id"]] = body["credential_id"]
    return body["id"]


_POLICY_REVISIONS: dict[str, int] = {}


def _policy(agent_id: str, effect: str, tool: str = "email", action: str = "send") -> str:
    operator = _operator()
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": f"{effect}-{tool}-{action}-{uuid.uuid4().hex[:8]}",
            "tool": tool,
            "action": action,
            "effect": effect,
        },
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    _POLICY_REVISIONS[body["id"]] = body["revision"]
    return body["id"]


def _request(agent_id: str, tool: str = "email", action: str = "send", arguments: dict | None = None, **extra):
    body = {
        "agent_id": agent_id,
        "tool": tool,
        "action": action,
        "arguments": _EMAIL if arguments is None and tool == "email" and action == "send" else (arguments or {}),
    }
    body.update(extra)
    return client.post("/actions", json=body, headers=bearer(_KEYS[agent_id]))


def _execute(agent_id: str, action_id: str, **kwargs):
    return client.post(f"/actions/{action_id}/execute", headers=bearer(_KEYS[agent_id]), **kwargs)


def _row(action_id: str) -> ActionRequest:
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        db.expunge(row)
        return row


def _audits(action_id: str) -> list[AuditLog]:
    with SessionLocal() as db:
        rows = list(
            db.scalars(select(AuditLog).where(AuditLog.action_request_id == uuid.UUID(action_id))).all()
        )
        for row in rows:
            db.expunge(row)
        return rows


def _audit_text(action_id: str) -> str:
    return json.dumps([row.detail for row in _audits(action_id)], default=str)


def _allow_action(tool: str = "email", action: str = "send", arguments: dict | None = None) -> tuple[str, str]:
    agent_id = _agent(f"exec-{uuid.uuid4().hex[:8]}")
    _policy(agent_id, "ALLOW", tool, action)
    created = _request(agent_id, tool, action, arguments)
    assert created.status_code == 201, created.text
    assert created.json()["decision"] == "ALLOW"
    assert "request_hash" not in created.json()
    assert "execution_status" not in created.json()
    return agent_id, created.json()["id"]


def test_registry_contains_only_the_four_simulators():
    assert set(REGISTRY) == {
        ("email", "send"),
        ("files", "delete"),
        ("payments", "charge"),
        ("database", "read"),
    }
    try:
        prepare("database", "read", {"sql": "select 1", "table": "customers", "limit": 1})
        raise AssertionError("caller SQL must be rejected")
    except InvalidToolArguments:
        pass
    try:
        prepare("bash", "run", {"command": "rm -rf /"})
        raise AssertionError("shell commands must not be registered")
    except ToolNotRegistered:
        pass


def test_successful_allow_execution_is_claimed_before_the_simulator(monkeypatch):
    agent_id, action_id = _allow_action()
    calls: list[str] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        assert _row(action_id).execution_status == "executing"
        calls.append(tool)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    response = _execute(agent_id, action_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["decision"] == "ALLOW"
    assert body["approval_status"] is None
    assert body["action_status"] == "allowed"
    assert body["execution_status"] == "succeeded"
    assert body["tool"] == "email"
    assert body["action"] == "send"
    assert body["simulated"] is True
    assert body["result"] == {"outcome": "sent"}
    assert "arguments" not in body
    assert calls == ["email"]
    stored = _row(action_id)
    assert stored.decision == "ALLOW"
    assert stored.status == "allowed"
    assert stored.execution_status == "succeeded"
    assert stored.execution_result == {"outcome": "sent"}
    assert stored.request_hash
    assert len(stored.request_hash) == 64
    events = [row.event_type for row in _audits(action_id)]
    assert "execution_claimed" in events
    assert "execution_succeeded" in events


def test_registered_simulators_execute_once_each():
    cases = [
        ("files", "delete", {"path": "notes/report.txt"}, {"outcome": "deleted"}),
        ("payments", "charge", {"amount": 100, "currency": "USD"}, {"outcome": "charged"}),
        ("database", "read", {"table": "customers", "limit": 1}, {"outcome": "read", "row_count": 1}),
    ]
    for tool, action, arguments, expected in cases:
        agent_id, action_id = _allow_action(tool, action, arguments)
        response = _execute(agent_id, action_id)
        assert response.status_code == 200, response.text
        assert response.json()["result"] == expected
        assert invoke(tool, action, arguments) == expected


def test_block_never_invokes_a_simulator(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id = _agent("block-exec")
    _policy(agent_id, "BLOCK")
    created = _request(agent_id)
    assert created.status_code == 201, created.text
    action_id = created.json()["id"]
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    stored = _row(action_id)
    assert stored.decision == "BLOCK"
    assert stored.status == "blocked"
    assert stored.execution_status == "prevented"
    assert "execution_prevented" in [row.event_type for row in _audits(action_id)]


def test_require_approval_never_executes_and_stays_eligible(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id = _agent("hold-exec")
    _policy(agent_id, "REQUIRE_APPROVAL")
    created = _request(agent_id)
    assert created.status_code == 201, created.text
    action_id = created.json()["id"]
    first = _execute(agent_id, action_id)
    second = _execute(agent_id, action_id)
    assert first.status_code == 409, first.text
    assert second.status_code == 409, second.text
    assert calls == []
    stored = _row(action_id)
    assert stored.decision == "REQUIRE_APPROVAL"
    assert stored.status == "pending_approval"
    assert stored.execution_status == "not_started"
    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id)))
    assert approval is not None
    assert approval.status == "pending"
    assert "execution_deferred" in [row.event_type for row in _audits(action_id)]


def test_sequential_replay_returns_the_stored_result(monkeypatch):
    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    agent_id, action_id = _allow_action()
    first = _execute(agent_id, action_id)
    second = _execute(agent_id, action_id)
    assert first.status_code == 200, first.text
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["result"] == {"outcome": "sent"}
    assert second.json()["detail"]["execution_status"] == "succeeded"
    assert second.json()["detail"]["decision"] == "ALLOW"
    assert calls == [1]
    assert [row.event_type for row in _audits(action_id)].count("execution_succeeded") == 1
    assert "execution_replayed" in [row.event_type for row in _audits(action_id)]


def test_database_read_replay_does_not_invoke_the_simulator_twice(monkeypatch):
    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    agent_id, action_id = _allow_action("database", "read", {"table": "customers", "limit": 1})
    first = _execute(agent_id, action_id)
    second = _execute(agent_id, action_id)
    assert first.status_code == 200, first.text
    assert first.json()["result"] == {"outcome": "read", "row_count": 1}
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["message"] == "This action cannot be executed again."
    assert second.json()["detail"]["execution_status"] == "succeeded"
    assert calls == [1]
    assert _row(action_id).execution_status == "succeeded"
    assert "execution_replayed" in [row.event_type for row in _audits(action_id)]


def test_invalid_and_revoked_credentials_are_rejected(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    missing = client.post(f"/actions/{action_id}/execute")
    invalid = client.post(
        f"/actions/{action_id}/execute",
        headers={"Authorization": "Bearer not-a-key"},
    )
    assert missing.status_code == 401
    assert invalid.status_code == 401
    operator = _operator()
    revoked = client.post(
        f"/agents/{agent_id}/credentials/{_CREDENTIALS[agent_id]}/revoke",
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert revoked.status_code == 200, revoked.text
    reused = _execute(agent_id, action_id)
    assert reused.status_code == 401, reused.text
    assert calls == []
    assert _row(action_id).execution_status == "not_started"


def test_inactive_agent_cannot_execute(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    operator = _operator()
    paused = client.patch(
        f"/agents/{agent_id}",
        json={"status": "inactive"},
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert paused.status_code == 200, paused.text
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    stored = _row(action_id)
    assert stored.execution_status == "not_started"
    assert stored.status == "allowed"


def test_cross_agent_execution_cannot_change_or_reveal_the_action(monkeypatch):
    calls: list[str] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(tool)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner_id = _agent("owner-exec")
    _policy(owner_id, "ALLOW")
    created = _request(
        owner_id,
        arguments={"to": "person@example.com", "subject": "Hello", "body": "secret-body-value"},
        resource="secret-resource-value",
    )
    assert created.status_code == 201, created.text
    action_id = created.json()["id"]
    audit_count = len(_audits(action_id))
    intruder_id = _agent("intruder-exec")
    response = _execute(intruder_id, action_id)
    missing = client.post(f"/actions/{uuid.uuid4()}/execute", headers=bearer(_KEYS[intruder_id]))
    assert response.status_code == 404, response.text
    assert missing.status_code == 404
    assert response.json() == missing.json()
    assert "secret-body-value" not in response.text
    assert "secret-resource-value" not in response.text
    assert "execution_status" not in response.text
    assert calls == []
    stored = _row(action_id)
    assert stored.execution_status == "not_started"
    assert stored.execution_result is None
    assert stored.status == "allowed"
    assert len(_audits(action_id)) == audit_count

    completed = _execute(owner_id, action_id)
    assert completed.status_code == 200, completed.text
    assert completed.json()["result"] == {"outcome": "sent"}
    assert calls == ["email"]
    assert owner_id != intruder_id

    leaked = _execute(intruder_id, action_id)
    assert leaked.status_code == 404, leaked.text
    assert "sent" not in leaked.text
    assert "secret-body-value" not in leaked.text
    assert _row(action_id).execution_status == "succeeded"
    assert calls == ["email"]


def test_unexpected_execution_body_is_rejected(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    response = client.post(
        f"/actions/{action_id}/execute",
        json={"tool": "files", "arguments": {"path": "other.txt"}},
        headers=bearer(_KEYS[agent_id]),
    )
    assert response.status_code == 422, response.text
    assert calls == []
    assert _row(action_id).execution_status == "not_started"


def test_request_hash_mismatch_is_rejected(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        row.request_hash = "a" * 64
        db.commit()
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "prevented"


def test_legacy_action_without_a_hash_stays_readable_and_cannot_execute(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        row.request_hash = None
        db.commit()
    operator = _operator()
    readable = client.get(f"/actions/{action_id}", headers=csrf_headers(operator["csrf_token"]))
    assert readable.status_code == 200, readable.text
    assert readable.json()["id"] == action_id
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "not_started"


def test_unknown_tool_and_action_are_rejected(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id = _agent("unknown-tool")
    _policy(agent_id, "ALLOW", "bash", "run")
    created = _request(agent_id, "bash", "run", {"command": "rm -rf /"})
    assert created.status_code == 201, created.text
    action_id = created.json()["id"]
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "prevented"
    assert "rm -rf /" not in _audit_text(action_id)

    email_agent, email_action = _allow_action("email", "delete", {"path": "notes/report.txt"})
    rejected = _execute(email_agent, email_action)
    assert rejected.status_code == 403, rejected.text
    assert _row(email_action).execution_status == "prevented"


def test_policy_change_from_allow_prevents_execution(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    operator = _operator()
    for effect in ("BLOCK", "REQUIRE_APPROVAL"):
        agent_id = _agent(f"policy-{effect}")
        policy_id = _policy(agent_id, "ALLOW")
        created = _request(agent_id)
        assert created.status_code == 201, created.text
        changed = client.patch(
            f"/policies/{policy_id}",
            json={"effect": effect, "expected_revision": _POLICY_REVISIONS[policy_id]},
            headers=csrf_headers(operator["csrf_token"]),
        )
        assert changed.status_code == 200, changed.text
        response = _execute(agent_id, created.json()["id"])
        assert response.status_code == 403, response.text
        stored = _row(created.json()["id"])
        assert stored.decision == "ALLOW"
        assert stored.execution_status == "prevented"
    assert calls == []


def test_database_failure_before_the_claim_does_not_execute(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))

    def fail(db):
        raise SQLAlchemyError("boom-database")

    monkeypatch.setattr(executor, "_commit", fail)
    agent_id, action_id = _allow_action()
    response = _execute(agent_id, action_id)
    assert response.status_code == 503, response.text
    assert "boom-database" not in response.text
    assert calls == []
    assert _row(action_id).execution_status == "not_started"


def test_simulator_failure_and_uncertain_outcome_are_not_retried(monkeypatch):
    failure_calls: list[int] = []

    def fail(tool, action, arguments):
        failure_calls.append(1)
        raise ToolExecutionFailed()

    monkeypatch.setattr(executor, "invoke", fail)
    agent_id, action_id = _allow_action()
    failed = _execute(agent_id, action_id)
    replayed = _execute(agent_id, action_id)
    assert failed.status_code == 502, failed.text
    assert failed.json()["detail"]["execution_status"] == "failed"
    assert failed.json()["detail"]["result"] == {"outcome": "failed"}
    assert replayed.status_code == 409, replayed.text
    assert failure_calls == [1]
    assert "ToolExecutionFailed" not in failed.text

    uncertain_calls: list[int] = []

    def uncertain(tool, action, arguments):
        uncertain_calls.append(1)
        raise UncertainToolOutcome()

    monkeypatch.setattr(executor, "invoke", uncertain)
    other_agent, other_action = _allow_action()
    first = _execute(other_agent, other_action)
    second = _execute(other_agent, other_action)
    assert first.status_code == 503, first.text
    assert first.json()["detail"]["execution_status"] == "unknown"
    assert second.status_code == 409, second.text
    assert uncertain_calls == [1]
    assert _row(other_action).execution_status == "unknown"


def test_audit_logs_do_not_include_argument_values_or_the_api_key():
    agent_id, action_id = _allow_action(
        arguments={"to": "person@example.com", "subject": "Hello", "body": "super-secret-value"}
    )
    response = _execute(agent_id, action_id)
    assert response.status_code == 200, response.text
    blob = _audit_text(action_id)
    assert "super-secret-value" not in blob
    assert _KEYS[agent_id] not in blob
    assert "super-secret-value" not in response.text
    claimed = next(row for row in _audits(action_id) if row.event_type == "execution_claimed")
    assert claimed.decision == "ALLOW"
    assert claimed.detail["argument_names"] == ["body", "subject", "to"]
    assert "body" in claimed.detail["argument_names"]
    assert claimed.detail["execution_status"] == "executing"


def test_post_claim_policy_change_does_not_call_the_simulator(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    decisions = iter(["ALLOW", "BLOCK"])
    monkeypatch.setattr(executor, "_current_decision", lambda db, action: next(decisions))
    agent_id, action_id = _allow_action()
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "prevented"


def _held(tool: str = "email", action: str = "send", arguments: dict | None = None, resource: str | None = None):
    agent_id = _agent(f"held-{uuid.uuid4().hex[:8]}")
    policy_id = _policy(agent_id, "REQUIRE_APPROVAL", tool, action)
    extra = {} if resource is None else {"resource": resource}
    created = _request(agent_id, tool, action, arguments, **extra)
    assert created.status_code == 201, created.text
    assert created.json()["decision"] == "REQUIRE_APPROVAL"
    action_id = created.json()["id"]
    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id)))
        assert approval is not None
        approval_id = str(approval.id)
    return agent_id, action_id, approval_id, policy_id


def _decide(approval_id: str, decision: str = "approved", **extra):
    operator = _operator()
    body = {"status": decision, "comment": "Reviewed"}
    body.update(extra)
    return client.post(
        f"/approvals/{approval_id}/decision",
        json=body,
        headers=csrf_headers(operator["csrf_token"]),
    )


def _approval_row(approval_id: str) -> Approval:
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(approval_id))
        db.expunge(row)
        return row


def test_approval_ttl_must_be_positive():
    for value in (0, -1):
        try:
            Settings(approval_ttl_hours=value)
        except ValidationError:
            continue
        raise AssertionError("a non-positive approval duration was accepted")


def test_approved_require_approval_executes_once(monkeypatch):
    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    agent_id, action_id, approval_id, _policy_id = _held(resource="secret-resource-value")
    overridden = _decide(
        approval_id,
        request_hash="f" * 64,
        expires_at="2099-01-01T00:00:00Z",
        reviewer="Eve",
        reviewer_user_id=str(uuid.uuid4()),
    )
    assert overridden.status_code == 200, overridden.text
    assert overridden.json()["reviewer"] == "Execution Operator"
    assert overridden.json()["status"] == "approved"
    assert overridden.json()["expires_at"] is not None
    assert overridden.json()["pending_expires_at"] is not None
    assert not overridden.json()["expires_at"].startswith("2099")
    saved = _approval_row(approval_id)
    assert saved.request_hash == _row(action_id).request_hash
    assert saved.request_hash != "f" * 64
    assert saved.expires_at is not None
    decided_at = saved.decided_at
    assert decided_at is not None
    delta = saved.expires_at - decided_at
    assert abs(delta - timedelta(hours=settings.approval_ttl_hours)) < timedelta(seconds=2)

    first = _execute(agent_id, action_id)
    second = _execute(agent_id, action_id)
    assert first.status_code == 200, first.text
    assert first.json()["decision"] == "REQUIRE_APPROVAL"
    assert first.json()["approval_status"] == "approved"
    assert first.json()["action_status"] == "approved"
    assert first.json()["execution_status"] == "succeeded"
    assert second.status_code == 409, second.text
    assert calls == [1]
    assert _approval_row(approval_id).status == "approved"
    assert _row(action_id).decision == "REQUIRE_APPROVAL"


def test_pending_approval_never_executes_and_stays_eligible(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id, approval_id, policy_id = _held()
    operator = _operator()
    changed = client.patch(
        f"/policies/{policy_id}",
        json={"effect": "ALLOW", "expected_revision": _POLICY_REVISIONS[policy_id]},
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert changed.status_code == 200, changed.text
    response = _execute(agent_id, action_id)
    assert response.status_code == 409, response.text
    assert calls == []
    assert _row(action_id).execution_status == "not_started"
    assert _row(action_id).status == "pending_approval"
    assert _approval_row(approval_id).status == "pending"
    approved = _decide(approval_id)
    assert approved.status_code == 200, approved.text
    assert _approval_row(approval_id).status == "approved"


def test_rejected_approval_never_executes(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id, approval_id, _policy_id = _held()
    assert _decide(approval_id, "rejected").status_code == 200
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "prevented"
    assert _row(action_id).decision == "REQUIRE_APPROVAL"
    assert _row(action_id).status == "rejected"
    assert _approval_row(approval_id).status == "rejected"
    assert _approval_row(approval_id).request_hash is None
    assert _approval_row(approval_id).expires_at is None


def test_expired_pending_approval_cannot_be_approved():
    _agent_id, action_id, approval_id, _policy_id = _held()
    now = datetime.now(timezone.utc)
    ttl = timedelta(hours=settings.approval_ttl_hours)
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(approval_id))
        row.created_at = now - ttl
        db.commit()
    expired = _decide(approval_id)
    assert expired.status_code == 409, expired.text
    assert _approval_row(approval_id).status == "pending"
    assert _approval_row(approval_id).decided_at is None
    assert _row(action_id).status == "pending_approval"
    assert _row(action_id).decision == "REQUIRE_APPROVAL"
    assert not any(row.event_type == "approval_decided" for row in _audits(action_id))


def test_expiry_boundary_allows_a_pending_approval_just_inside_the_window():
    _agent_id, _action_id, approval_id, _policy_id = _held()
    now = datetime.now(timezone.utc)
    ttl = timedelta(hours=settings.approval_ttl_hours)
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(approval_id))
        row.created_at = now - ttl + timedelta(seconds=30)
        db.commit()
    response = _decide(approval_id)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    assert response.json()["expires_at"] is not None


def test_expired_approved_action_cannot_execute(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id, approval_id, _policy_id = _held()
    assert _decide(approval_id).status_code == 200
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(approval_id))
        row.expires_at = datetime.now(timezone.utc)
        db.commit()
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "prevented"
    assert _row(action_id).decision == "REQUIRE_APPROVAL"
    saved = _approval_row(approval_id)
    assert saved.status == "approved"
    assert saved.decided_at is not None
    later = _execute(agent_id, action_id)
    assert later.status_code == 409, later.text
    assert calls == []


def test_approved_action_just_before_expiry_can_execute(monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append(1) or {"outcome": "sent"})
    agent_id, action_id, approval_id, _policy_id = _held()
    assert _decide(approval_id).status_code == 200
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(approval_id))
        row.expires_at = datetime.now(timezone.utc) + timedelta(seconds=30)
        db.commit()
    response = _execute(agent_id, action_id)
    assert response.status_code == 200, response.text
    assert calls == [1]


def test_missing_and_mismatched_approval_binding_never_executes(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id, approval_id, _policy_id = _held()
    with SessionLocal() as db:
        approval = db.get(Approval, uuid.UUID(approval_id))
        approval.status = "approved"
        approval.request_hash = None
        approval.expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        action = db.get(ActionRequest, uuid.UUID(action_id))
        action.status = "approved"
        db.commit()
    missing = _execute(agent_id, action_id)
    assert missing.status_code == 403, missing.text
    assert calls == []
    assert _approval_row(approval_id).status == "approved"

    other_agent, other_action, other_approval, _other_policy = _held()
    assert _decide(other_approval).status_code == 200
    with SessionLocal() as db:
        approval = db.get(Approval, uuid.UUID(other_approval))
        approval.request_hash = "b" * 64
        db.commit()
    mismatched = _execute(other_agent, other_action)
    assert mismatched.status_code == 403, mismatched.text
    assert _row(other_action).execution_status == "prevented"
    assert _row(other_action).decision == "REQUIRE_APPROVAL"
    assert calls == []


def test_modified_resource_or_arguments_after_approval_cannot_execute(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id, approval_id, _policy_id = _held(resource="inbox")
    assert _decide(approval_id).status_code == 200
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        action.resource = "other-inbox"
        db.commit()
    changed_resource = _execute(agent_id, action_id)
    assert changed_resource.status_code == 403, changed_resource.text
    assert _row(action_id).execution_status == "prevented"

    other_agent, other_action, other_approval, _other_policy = _held()
    assert _decide(other_approval).status_code == 200
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(other_action))
        action.arguments = {"to": "other@example.com", "subject": "Hello", "body": "Changed"}
        db.commit()
    changed_arguments = _execute(other_agent, other_action)
    assert changed_arguments.status_code == 403, changed_arguments.text
    assert calls == []
    assert _approval_row(other_approval).status == "approved"


def test_policy_changes_after_approval(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    operator = _operator()
    blocked_agent, blocked_action, blocked_approval, blocked_policy = _held()
    assert _decide(blocked_approval).status_code == 200
    blocked = client.patch(
        f"/policies/{blocked_policy}",
        json={"effect": "BLOCK", "expected_revision": _POLICY_REVISIONS[blocked_policy]},
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert blocked.status_code == 200, blocked.text
    refused = _execute(blocked_agent, blocked_action)
    assert refused.status_code == 403, refused.text
    assert _row(blocked_action).execution_status == "prevented"
    assert _row(blocked_action).decision == "REQUIRE_APPROVAL"
    assert _approval_row(blocked_approval).status == "approved"

    allowed_agent, allowed_action, allowed_approval, allowed_policy = _held()
    assert _decide(allowed_approval).status_code == 200
    allowed = client.patch(
        f"/policies/{allowed_policy}",
        json={"effect": "ALLOW", "expected_revision": _POLICY_REVISIONS[allowed_policy]},
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert allowed.status_code == 200, allowed.text
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("ran") or {"outcome": "sent"})
    accepted = _execute(allowed_agent, allowed_action)
    assert accepted.status_code == 200, accepted.text
    assert calls == ["ran"]
    assert accepted.json()["decision"] == "REQUIRE_APPROVAL"
    assert accepted.json()["approval_status"] == "approved"


def test_revoked_and_inactive_agents_cannot_execute_an_approved_action(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    operator = _operator()
    revoked_agent, revoked_action, revoked_approval, _policy_id = _held()
    assert _decide(revoked_approval).status_code == 200
    revoked = client.post(
        f"/agents/{revoked_agent}/credentials/{_CREDENTIALS[revoked_agent]}/revoke",
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert revoked.status_code == 200, revoked.text
    assert _execute(revoked_agent, revoked_action).status_code == 401
    assert _row(revoked_action).execution_status == "not_started"

    inactive_agent, inactive_action, inactive_approval, _inactive_policy = _held()
    assert _decide(inactive_approval).status_code == 200
    paused = client.patch(
        f"/agents/{inactive_agent}",
        json={"status": "inactive"},
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert paused.status_code == 200, paused.text
    assert _execute(inactive_agent, inactive_action).status_code == 403
    assert _row(inactive_action).execution_status == "not_started"
    assert calls == []


def test_legacy_approval_without_a_hash_cannot_execute(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id, approval_id, _policy_id = _held()
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        approval = db.get(Approval, uuid.UUID(approval_id))
        action.status = "approved"
        action.request_hash = None
        approval.status = "approved"
        approval.request_hash = None
        approval.expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.commit()
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "not_started"
    assert _row(action_id).decision == "REQUIRE_APPROVAL"
    assert _approval_row(approval_id).status == "approved"


def test_approval_and_execution_audits_omit_sensitive_values():
    agent_id, action_id, approval_id, _policy_id = _held(
        arguments={"to": "person@example.com", "subject": "Hello", "body": "secret-body-value"},
        resource="secret-resource-value",
    )
    approved = _decide(approval_id)
    assert approved.status_code == 200, approved.text
    executed = _execute(agent_id, action_id)
    assert executed.status_code == 200, executed.text
    private = [row.detail for row in _audits(action_id)]
    blob = json.dumps(private)
    assert "secret-body-value" not in blob
    assert "secret-resource-value" not in blob
    assert _KEYS[agent_id] not in blob
    assert '"resource":' not in blob
    assert "Reviewed" not in blob
    assert any(detail.get("resource_present") is True for detail in private)


def test_post_claim_expiry_does_not_call_the_simulator(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    seen = {"count": 0}
    real = executor._approval_execution_reason

    def wrapped(db, action):
        seen["count"] += 1
        if seen["count"] >= 2:
            return "approval_expired"
        return real(db, action)

    monkeypatch.setattr(executor, "_approval_execution_reason", wrapped)
    agent_id, action_id, approval_id, _policy_id = _held()
    assert _decide(approval_id).status_code == 200
    response = _execute(agent_id, action_id)
    assert response.status_code == 403, response.text
    assert calls == []
    assert _row(action_id).execution_status == "prevented"
    assert _approval_row(approval_id).status == "approved"
    assert seen["count"] >= 2


def test_a_missing_or_mismatched_action_hash_cannot_be_approved():
    _agent_id, action_id, approval_id, _policy_id = _held()
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        action.request_hash = None
        db.commit()
    missing = _decide(approval_id)
    assert missing.status_code == 409, missing.text
    assert _approval_row(approval_id).status == "pending"
    assert _approval_row(approval_id).request_hash is None
    assert _row(action_id).status == "pending_approval"

    other_agent, other_action, other_approval, _other_policy = _held()
    del other_agent
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(other_action))
        action.request_hash = "a" * 64
        db.commit()
    mismatched = _decide(other_approval)
    assert mismatched.status_code == 409, mismatched.text
    assert _approval_row(other_approval).status == "pending"
    assert not any(row.event_type == "approval_decided" for row in _audits(other_action))


def _age_execution(action_id: str, *, stale: bool) -> None:
    offset = settings.execution_claim_timeout_seconds + 5 if stale else 0
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        row.execution_status = "executing"
        row.execution_claimed_at = datetime.now(timezone.utc) - timedelta(seconds=offset)
        db.commit()


def test_effective_approval_expiry_is_visible_without_changing_status():
    _agent_id, _action_id, approval_id, _policy_id = _held()
    fresh = client.get(f"/approvals/{approval_id}")
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["status"] == "pending"
    assert fresh.json()["effectively_expired"] is False
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(approval_id))
        row.created_at = datetime.now(timezone.utc) - timedelta(hours=settings.approval_ttl_hours)
        db.commit()
    expired = client.get(f"/approvals/{approval_id}")
    assert expired.json()["status"] == "pending"
    assert expired.json()["effectively_expired"] is True
    assert expired.json()["expires_at"] is None

    other_agent, _other_action, other_approval, _other_policy = _held()
    del other_agent
    assert _decide(other_approval).status_code == 200
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(other_approval))
        row.expires_at = datetime.now(timezone.utc)
        db.commit()
    closed = client.get(f"/approvals/{other_approval}")
    assert closed.json()["status"] == "approved"
    assert closed.json()["effectively_expired"] is True
    assert closed.json()["comment"] == "Reviewed"


def test_stale_execution_is_reconciled_to_unknown_and_not_rerun(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    _age_execution(action_id, stale=True)
    recovered = _execute(agent_id, action_id)
    replayed = _execute(agent_id, action_id)
    assert recovered.status_code == 409, recovered.text
    assert recovered.json()["detail"]["execution_status"] == "unknown"
    assert recovered.json()["detail"]["result"] == {"outcome": "unknown"}
    assert replayed.status_code == 409, replayed.text
    assert calls == []
    assert _row(action_id).execution_status == "unknown"
    assert [row.event_type for row in _audits(action_id)].count("execution_recovered") == 1
    assert "not_started" != _row(action_id).execution_status


def test_a_fresh_execution_claim_is_not_reconciled(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    _age_execution(action_id, stale=False)
    response = _execute(agent_id, action_id)
    assert response.status_code == 409, response.text
    assert calls == []
    assert _row(action_id).execution_status == "executing"
    assert not any(row.event_type == "execution_recovered" for row in _audits(action_id))


def test_crash_after_the_claim_can_be_reconciled_without_another_call(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))

    def crash(db, action):
        raise KeyboardInterrupt()

    monkeypatch.setattr(executor, "_run_simulator", crash)
    agent_id, action_id = _allow_action()
    from app.security.credentials import parse_agent_key
    from app.security.executor import execute_action

    parsed = parse_agent_key(_KEYS[agent_id])
    assert parsed is not None
    db = SessionLocal()
    try:
        try:
            execute_action(db, uuid.UUID(action_id), uuid.UUID(agent_id), parsed[0], parsed[1])
            raise AssertionError("the crash was swallowed")
        except KeyboardInterrupt:
            pass
    finally:
        db.close()
    assert calls == []
    assert _row(action_id).execution_status == "executing"
    _age_execution(action_id, stale=True)
    recovered = _execute(agent_id, action_id)
    assert recovered.status_code == 409, recovered.text
    assert _row(action_id).execution_status == "unknown"
    assert calls == []


def test_result_write_failure_does_not_run_the_simulator_again(monkeypatch):
    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    commits = {"count": 0}
    real_commit = executor._commit

    def fail_result_commit(db):
        commits["count"] += 1
        if commits["count"] >= 2:
            raise SQLAlchemyError("result-write-failed")
        real_commit(db)

    monkeypatch.setattr(executor, "_commit", fail_result_commit)
    agent_id, action_id = _allow_action()
    failed = _execute(agent_id, action_id)
    assert failed.status_code == 503, failed.text
    assert "result-write-failed" not in failed.text
    assert calls == [1]
    assert _row(action_id).execution_status == "executing"
    monkeypatch.setattr(executor, "_commit", real_commit)
    replayed = _execute(agent_id, action_id)
    assert replayed.status_code == 409, replayed.text
    assert calls == [1]
    assert _row(action_id).execution_status == "executing"


def test_a_late_result_cannot_overwrite_unknown(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append("called"))
    agent_id, action_id = _allow_action()
    _age_execution(action_id, stale=True)
    assert _execute(agent_id, action_id).status_code == 409
    from fastapi import HTTPException

    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        try:
            executor._record_outcome(
                db,
                action,
                "succeeded",
                {"outcome": "sent"},
                "execution_succeeded",
                "simulator_completed",
            )
            raise AssertionError("a late result overwrote the recovered status")
        except HTTPException as exc:
            assert exc.status_code == 409
    assert calls == []
    assert _row(action_id).execution_status == "unknown"
    assert _row(action_id).execution_result == {"outcome": "unknown"}


def test_execution_responses_drop_unexpected_result_fields():
    agent_id, action_id = _allow_action()
    succeeded = _execute(agent_id, action_id)
    assert succeeded.status_code == 200, succeeded.text
    assert succeeded.json()["result"] == {"outcome": "sent"}
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        row.execution_result = {"outcome": "sent", "password": "execute-secret", "row_count": 4}
        db.commit()
    replayed = _execute(agent_id, action_id)
    assert replayed.status_code == 409, replayed.text
    assert replayed.json()["detail"]["result"] == {"outcome": "sent"}
    assert "execute-secret" not in replayed.text
    human = client.get(f"/actions/{action_id}")
    assert human.status_code == 200
    assert human.json()["execution_result"] == {"outcome": "sent"}
    status_response = client.get(f"/actions/{action_id}/status", headers=bearer(_KEYS[agent_id]))
    assert status_response.status_code == 200
    assert status_response.json()["execution_result"] == {"outcome": "sent"}
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        row.execution_result = ["not-a-result", "execute-secret"]
        db.commit()
    again = _execute(agent_id, action_id)
    assert again.status_code == 409
    assert again.json()["detail"]["result"] == {"outcome": "unrecognized"}
    assert "execute-secret" not in again.text

    read_agent, read_action = _allow_action(
        "database",
        "read",
        {"table": "customers", "limit": 1},
    )
    read = _execute(read_agent, read_action)
    assert read.status_code == 200, read.text
    assert read.json()["result"]["outcome"] == "read"
    assert isinstance(read.json()["result"]["row_count"], int)
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(read_action))
        row.execution_result = {"outcome": "read", "row_count": True, "password": "row-secret"}
        db.commit()
    bad_count = client.get(f"/actions/{read_action}")
    assert bad_count.json()["execution_result"] == {"outcome": "unrecognized"}
    assert "row-secret" not in bad_count.text
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(read_action))
        row.execution_status = "failed"
        row.execution_result = {"outcome": "sent", "password": "status-secret"}
        db.commit()
    inconsistent = client.get(f"/actions/{read_action}/status", headers=bearer(_KEYS[read_agent]))
    assert inconsistent.json()["execution_result"] == {"outcome": "unrecognized"}
    assert "status-secret" not in inconsistent.text


def test_session_open_failure_returns_sanitized_503_without_a_claim(monkeypatch):
    import app.database.connection as connection
    from sqlalchemy.exc import OperationalError

    agent_id, action_id = _allow_action()
    calls: list[int] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append(1))
    original = connection.SessionLocal

    def broken(*args, **kwargs):
        raise OperationalError("select raw-sql-secret", {}, Exception("driver-message-secret"))

    monkeypatch.setattr(connection, "SessionLocal", broken)
    response = _execute(agent_id, action_id)
    monkeypatch.setattr(connection, "SessionLocal", original)
    assert response.status_code == 503, response.text
    assert response.json()["detail"] == "The database could not complete the request."
    assert "raw-sql-secret" not in response.text
    assert "driver-message-secret" not in response.text
    assert "OperationalError" not in response.text
    assert "08006" not in response.text
    assert calls == []
    assert _row(action_id).execution_status == "not_started"


def test_session_open_programming_error_is_not_converted_to_503(monkeypatch):
    import app.database.connection as connection

    agent_id, action_id = _allow_action()

    def broken(*args, **kwargs):
        raise RuntimeError("not-a-database-error")

    monkeypatch.setattr(connection, "SessionLocal", broken)
    with pytest.raises(RuntimeError, match="not-a-database-error"):
        _execute(agent_id, action_id)


def test_database_failure_after_claim_and_before_simulator(monkeypatch):
    from sqlalchemy.exc import OperationalError

    calls: list[int] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append(1))

    def fail(_db):
        raise OperationalError("update secret_table", {}, Exception("driver-message-secret"))

    monkeypatch.setattr(executor, "_release_before_simulator", fail)
    agent_id, action_id = _allow_action()
    failed = _execute(agent_id, action_id)
    assert failed.status_code == 503, failed.text
    assert failed.json()["detail"] == "The database could not complete the request."
    assert "secret_table" not in failed.text
    assert "driver-message-secret" not in failed.text
    assert "OperationalError" not in failed.text
    assert calls == []
    assert _row(action_id).execution_status == "executing"
    replayed = _execute(agent_id, action_id)
    assert replayed.status_code == 409, replayed.text
    assert calls == []
    assert _row(action_id).execution_status == "executing"
    _age_execution(action_id, stale=True)
    recovered = _execute(agent_id, action_id)
    assert recovered.status_code == 409, recovered.text
    assert recovered.json()["detail"]["execution_status"] == "unknown"
    assert calls == []
    assert _row(action_id).execution_status == "unknown"


def test_release_rollback_failure_is_sanitized_503():
    from fastapi import HTTPException
    from sqlalchemy.exc import OperationalError

    class Boom:
        def rollback(self):
            raise OperationalError("select raw-sql-secret", {}, Exception("driver-message-secret"))

    with pytest.raises(HTTPException) as caught:
        executor._release_before_simulator(Boom())
    assert caught.value.status_code == 503
    assert caught.value.detail == "The database could not complete the request."
    assert "raw-sql-secret" not in str(caught.value.detail)


def test_programming_error_before_simulator_is_not_swallowed(monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append(1))

    def fail(_db):
        raise RuntimeError("programming-bug")

    monkeypatch.setattr(executor, "_release_before_simulator", fail)
    agent_id, action_id = _allow_action()
    with pytest.raises(RuntimeError, match="programming-bug"):
        _execute(agent_id, action_id)
    assert calls == []
    assert _row(action_id).execution_status == "executing"


def test_unexpected_simulator_exception_is_uncertain_and_not_retried(monkeypatch):
    calls: list[int] = []

    def explode(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("simulator-bug-secret")

    monkeypatch.setattr(executor, "invoke", explode)
    agent_id, action_id = _allow_action()
    first = _execute(agent_id, action_id)
    second = _execute(agent_id, action_id)
    assert first.status_code == 503, first.text
    assert "simulator-bug-secret" not in first.text
    assert first.json()["detail"]["execution_status"] == "unknown"
    assert second.status_code == 409, second.text
    assert calls == [1]
    assert _row(action_id).execution_status == "unknown"
