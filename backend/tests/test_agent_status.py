"""Agent-authenticated action status. Reads do not change stored rows."""

import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "agent-status.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["APPROVAL_TTL_HOURS"] = "24"

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import models  # noqa: F401
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Approval, AuditLog
from app.main import app
from app.routes import actions as action_routes
from app.schemas.actions import UNRECOGNIZED_STATUS
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)

SECRET_RESOURCE = "status-resource-secret"
SECRET_ARGUMENT = "status-argument-secret"
SECRET_COMMENT = "status-comment-secret"
SECRET_REVIEWER = "status-reviewer-secret"
SECRET_HASH = "c" * 64
SECRET_RESULT = "status-result-secret"
FIXED = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
STATUS_KEYS = {
    "action_request_id",
    "decision",
    "action_status",
    "approval_status",
    "approval_effectively_expired",
    "pending_expires_at",
    "expires_at",
    "execution_status",
    "execution_claimed_at",
    "executed_at",
    "execution_result",
}


def _client(name: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    return client, register_user(client, name)


def _agent(client: TestClient, account: dict[str, str], name: str) -> dict:
    response = client.post("/agents", json={"name": name}, headers=csrf_headers(account["csrf_token"]))
    assert response.status_code == 201, response.text
    return response.json()


def _policy(client: TestClient, account: dict[str, str], agent_id: str, tool: str, action: str, effect: str) -> None:
    response = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": f"{effect}-{tool}", "tool": tool, "action": action, "effect": effect, "priority": 10},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 201, response.text


def _submit(api_key: str, agent_id: str, tool: str, action: str) -> dict:
    response = TestClient(app).post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": tool,
            "action": action,
            "resource": SECRET_RESOURCE,
            "arguments": {"note": SECRET_ARGUMENT},
        },
        headers=bearer(api_key),
    )
    assert response.status_code == 201, response.text
    assert "execution_status" not in response.json()
    return response.json()


def _status(api_key: str, action_id: str) -> object:
    return TestClient(app).get(f"/actions/{action_id}/status", headers=bearer(api_key))


def _audit_total(action_id: str) -> int:
    assert SessionLocal is not None
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action_request_id == uuid.UUID(action_id))
        )
    return int(count or 0)


def _stored(action_id: str) -> tuple:
    assert SessionLocal is not None
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        assert action is not None
        approval = action.approval
        return (
            action.decision,
            action.status,
            action.execution_status,
            action.execution_claimed_at,
            action.execution_result,
            action.request_hash,
            None if approval is None else (approval.status, approval.expires_at, approval.comment),
        )


def _private(payload: object) -> bool:
    text = str(payload)
    return any(marker in text for marker in (SECRET_RESOURCE, SECRET_ARGUMENT, SECRET_COMMENT, SECRET_REVIEWER, SECRET_HASH, SECRET_RESULT))


def test_status_requires_the_owning_agent_key():
    owner, owner_account = _client("Status Owner")
    other, other_account = _client("Status Other")
    created = _agent(owner, owner_account, "status-owner")
    second = _agent(other, other_account, "status-other")
    _policy(owner, owner_account, created["id"], "email", "send", "ALLOW")
    _policy(other, other_account, second["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")
    foreign = _submit(second["api_key"], second["id"], "email", "send")
    missing = TestClient(app).get(f"/actions/{uuid.uuid4()}/status")
    invalid = TestClient(app).get(f"/actions/{submitted['id']}/status", headers=bearer("not-a-key"))
    session_only = owner.get(f"/actions/{submitted['id']}/status")
    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert session_only.status_code == 401
    owned = _status(created["api_key"], submitted["id"])
    assert owned.status_code == 200, owned.text
    assert set(owned.json()) == STATUS_KEYS
    assert owned.json()["action_request_id"] == submitted["id"]
    assert owned.json()["decision"] == "ALLOW"
    assert owned.json()["action_status"] == "allowed"
    assert owned.json()["execution_status"] == "not_started"
    assert owned.json()["execution_result"] is None
    assert owned.json()["approval_status"] is None
    assert owned.json()["approval_effectively_expired"] is None
    hidden = _status(second["api_key"], submitted["id"])
    absent = _status(created["api_key"], str(uuid.uuid4()))
    assert hidden.status_code == 404
    assert absent.status_code == 404
    assert hidden.json() == absent.json() == {"detail": "Action not found."}
    owner.post(
        f"/agents/{created['id']}/credentials/{created['credential_id']}/revoke",
        headers=csrf_headers(owner_account["csrf_token"]),
    )
    assert _status(created["api_key"], submitted["id"]).status_code == 401
    assert foreign["id"] not in hidden.text


def test_inactive_agent_cannot_probe_other_actions():
    owner, account = _client("Inactive Status")
    created = _agent(owner, account, "soon-inactive")
    other = _agent(owner, account, "still-active")
    _policy(owner, account, created["id"], "email", "send", "ALLOW")
    _policy(owner, account, other["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")
    foreign = _submit(other["api_key"], other["id"], "email", "send")
    changed = owner.patch(
        f"/agents/{created['id']}",
        json={"status": "inactive"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert changed.status_code == 200, changed.text
    own = _status(created["api_key"], submitted["id"])
    missing = _status(created["api_key"], str(uuid.uuid4()))
    hidden = _status(created["api_key"], foreign["id"])
    assert own.status_code == 403
    assert own.json()["detail"] == "This agent is inactive."
    assert missing.status_code == hidden.status_code == 404
    assert missing.json() == hidden.json()


def test_approval_windows_and_safe_fallbacks(monkeypatch):
    monkeypatch.setattr(action_routes, "_now", lambda: FIXED)
    monkeypatch.setattr(settings, "approval_ttl_hours", 24)
    owner, account = _client("Approval Status")
    created = _agent(owner, account, "approval-status")
    _policy(owner, account, created["id"], "files", "delete", "BLOCK")
    _policy(owner, account, created["id"], "payments", "charge", "REQUIRE_APPROVAL")
    blocked = _submit(created["api_key"], created["id"], "files", "delete")
    pending = _submit(created["api_key"], created["id"], "payments", "charge")
    approved = _submit(created["api_key"], created["id"], "payments", "charge")
    rejected = _submit(created["api_key"], created["id"], "payments", "charge")
    listed = owner.get("/approvals", params={"status": "pending"}).json()
    by_action = {item["action_request_id"]: item["id"] for item in listed}
    for action_id in (approved["id"], rejected["id"]):
        choice = "approved" if action_id == approved["id"] else "rejected"
        decided = owner.post(
            f"/approvals/{by_action[action_id]}/decision",
            json={"status": choice, "comment": SECRET_COMMENT},
            headers=csrf_headers(account["csrf_token"]),
        )
        assert decided.status_code == 200, decided.text
    assert SessionLocal is not None
    with SessionLocal() as db:
        pending_row = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(pending["id"])))
        approved_row = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(approved["id"])))
        rejected_row = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(rejected["id"])))
        assert pending_row is not None and approved_row is not None and rejected_row is not None
        pending_row.created_at = FIXED - timedelta(hours=24)
        approved_row.expires_at = FIXED
        approved_row.reviewer = SECRET_REVIEWER
        rejected_row.reviewer = SECRET_REVIEWER
        legacy = ActionRequest(
            agent_id=uuid.UUID(created["id"]),
            tool="marker-tool-name",
            action="marker-action-name",
            resource=SECRET_RESOURCE,
            arguments={"note": SECRET_ARGUMENT},
            decision=None,
            status="held",
            request_hash=None,
            execution_status="weird",
            execution_result={"password": SECRET_RESULT, "row_count": True},
        )
        unexpected = ActionRequest(
            agent_id=uuid.UUID(created["id"]),
            tool="database",
            action="read",
            decision="MAYBE",
            status="allowed",
            request_hash=SECRET_HASH,
            execution_status="succeeded",
            execution_result={"outcome": "read", "row_count": True, "note": SECRET_RESULT},
        )
        db.add(legacy)
        db.add(unexpected)
        db.flush()
        held = Approval(
            action_request_id=legacy.id,
            status="held",
            reviewer=SECRET_REVIEWER,
            comment=SECRET_COMMENT,
            request_hash=SECRET_HASH,
            created_at=FIXED,
        )
        db.add(held)
        db.commit()
        legacy_id = str(legacy.id)
        unexpected_id = str(unexpected.id)
    blocked_body = _status(created["api_key"], blocked["id"]).json()
    pending_body = _status(created["api_key"], pending["id"]).json()
    approved_body = _status(created["api_key"], approved["id"]).json()
    rejected_body = _status(created["api_key"], rejected["id"]).json()
    legacy_body = _status(created["api_key"], legacy_id).json()
    unexpected_body = _status(created["api_key"], unexpected_id).json()
    assert blocked_body["decision"] == "BLOCK"
    assert blocked_body["action_status"] == "blocked"
    assert blocked_body["approval_status"] is None
    assert pending_body["decision"] == "REQUIRE_APPROVAL"
    assert pending_body["action_status"] == "pending_approval"
    assert pending_body["approval_status"] == "pending"
    assert pending_body["approval_effectively_expired"] is True
    assert approved_body["approval_status"] == "approved"
    assert approved_body["approval_effectively_expired"] is True
    assert approved_body["expires_at"].startswith("2026-06-01T12:00:00")
    assert rejected_body["approval_status"] == "rejected"
    assert rejected_body["approval_effectively_expired"] is False
    assert legacy_body["decision"] is None
    assert legacy_body["action_status"] == UNRECOGNIZED_STATUS
    assert legacy_body["approval_status"] == UNRECOGNIZED_STATUS
    assert legacy_body["approval_effectively_expired"] is True
    assert legacy_body["execution_status"] == UNRECOGNIZED_STATUS
    assert legacy_body["execution_result"] == {"outcome": "unrecognized"}
    assert unexpected_body["decision"] is None
    assert unexpected_body["execution_result"] == {"outcome": "unrecognized"}
    for body in (blocked_body, pending_body, approved_body, rejected_body, legacy_body, unexpected_body):
        assert set(body) == STATUS_KEYS
        assert not _private(body)
        assert "marker-tool-name" not in str(body)
        assert "marker-action-name" not in str(body)


def test_exact_approval_boundary_and_missing_expiry(monkeypatch):
    monkeypatch.setattr(action_routes, "_now", lambda: FIXED)
    monkeypatch.setattr(settings, "approval_ttl_hours", 24)
    owner, account = _client("Boundary Status")
    created = _agent(owner, account, "boundary")
    _policy(owner, account, created["id"], "payments", "charge", "REQUIRE_APPROVAL")
    fresh = _submit(created["api_key"], created["id"], "payments", "charge")
    closed = _submit(created["api_key"], created["id"], "payments", "charge")
    open_approval = _submit(created["api_key"], created["id"], "payments", "charge")
    missing_expiry = _submit(created["api_key"], created["id"], "payments", "charge")
    listed = {item["action_request_id"]: item["id"] for item in owner.get("/approvals", params={"status": "pending"}).json()}
    for action_id in (open_approval["id"], missing_expiry["id"]):
        decided = owner.post(
            f"/approvals/{listed[action_id]}/decision",
            json={"status": "approved"},
            headers=csrf_headers(account["csrf_token"]),
        )
        assert decided.status_code == 200, decided.text
    with SessionLocal() as db:
        fresh_row = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(fresh["id"])))
        closed_row = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(closed["id"])))
        open_row = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(open_approval["id"])))
        missing_row = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(missing_expiry["id"])))
        assert fresh_row is not None and closed_row is not None and open_row is not None and missing_row is not None
        fresh_row.created_at = FIXED - timedelta(hours=24) + timedelta(seconds=1)
        closed_row.created_at = FIXED - timedelta(hours=24)
        open_row.expires_at = FIXED + timedelta(seconds=1)
        missing_row.expires_at = None
        db.commit()
    assert _status(created["api_key"], fresh["id"]).json()["approval_effectively_expired"] is False
    assert _status(created["api_key"], closed["id"]).json()["approval_effectively_expired"] is True
    assert _status(created["api_key"], open_approval["id"]).json()["approval_effectively_expired"] is False
    missing_body = _status(created["api_key"], missing_expiry["id"]).json()
    assert missing_body["approval_status"] == "approved"
    assert missing_body["expires_at"] is None
    assert missing_body["approval_effectively_expired"] is True


def test_execution_states_are_read_without_changes(monkeypatch):
    calls = {"invoke": 0, "execute": 0}

    def _invoked(*_args, **_kwargs):
        calls["invoke"] += 1
        raise AssertionError("status read called the simulator")

    def _executed(*_args, **_kwargs):
        calls["execute"] += 1
        raise AssertionError("status read called the executor")

    monkeypatch.setattr("app.tools.registry.invoke", _invoked)
    monkeypatch.setattr("app.security.executor.execute_action", _executed)
    owner, account = _client("Execution Status")
    created = _agent(owner, account, "execution-status")
    _policy(owner, account, created["id"], "email", "send", "ALLOW")
    _policy(owner, account, created["id"], "database", "read", "ALLOW")
    email = _submit(created["api_key"], created["id"], "email", "send")
    read = _submit(created["api_key"], created["id"], "database", "read")
    before_audits = _audit_total(email["id"]) + _audit_total(read["id"])
    with SessionLocal() as db:
        email_row = db.get(ActionRequest, uuid.UUID(email["id"]))
        read_row = db.get(ActionRequest, uuid.UUID(read["id"]))
        assert email_row is not None and read_row is not None
        email_claimed_at = FIXED - timedelta(days=1)
        email_row.execution_status = "executing"
        email_row.execution_claimed_at = email_claimed_at
        email_row.execution_result = {"outcome": "sent", "password": SECRET_RESULT}
        read_row.execution_status = "succeeded"
        read_row.executed_at = FIXED
        read_row.execution_result = {"outcome": "read", "row_count": 1, "note": SECRET_RESULT}
        db.commit()
    first = _status(created["api_key"], email["id"])
    second = _status(created["api_key"], email["id"])
    read_body = _status(created["api_key"], read["id"]).json()
    assert first.status_code == 200
    assert first.json() == second.json()
    assert first.json()["execution_status"] == "executing"
    assert first.json()["execution_result"] == {"outcome": "unrecognized"}
    assert read_body["execution_status"] == "succeeded"
    assert read_body["execution_result"] == {"outcome": "read", "row_count": 1}
    assert not _private(first.json())
    assert not _private(read_body)
    assert _audit_total(email["id"]) + _audit_total(read["id"]) == before_audits
    with SessionLocal() as db:
        email_row = db.get(ActionRequest, uuid.UUID(email["id"]))
        assert email_row is not None
        email_row.execution_status = "succeeded"
        email_row.execution_result = {"outcome": "sent", "password": SECRET_RESULT, "row_count": 4}
        failed = ActionRequest(
            agent_id=uuid.UUID(created["id"]),
            tool="email",
            action="send",
            decision="ALLOW",
            status="allowed",
            execution_status="failed",
            execution_result={"outcome": "failed"},
        )
        unknown = ActionRequest(
            agent_id=uuid.UUID(created["id"]),
            tool="email",
            action="send",
            decision="ALLOW",
            status="allowed",
            execution_status="unknown",
            execution_result={"outcome": "unknown"},
        )
        prevented = ActionRequest(
            agent_id=uuid.UUID(created["id"]),
            tool="email",
            action="send",
            decision="BLOCK",
            status="blocked",
            execution_status="prevented",
            execution_result={"outcome": "sent", "password": SECRET_RESULT},
        )
        db.add_all([failed, unknown, prevented])
        db.commit()
        failed_id, unknown_id, prevented_id = str(failed.id), str(unknown.id), str(prevented.id)
    assert _status(created["api_key"], email["id"]).json()["execution_result"] == {"outcome": "sent"}
    assert _status(created["api_key"], failed_id).json()["execution_status"] == "failed"
    assert _status(created["api_key"], unknown_id).json()["execution_result"] == {"outcome": "unknown"}
    prevented_body = _status(created["api_key"], prevented_id).json()
    assert prevented_body["execution_status"] == "prevented"
    assert prevented_body["execution_result"] == {"outcome": "unrecognized"}
    assert calls == {"invoke": 0, "execute": 0}
    with SessionLocal() as db:
        current = db.get(ActionRequest, uuid.UUID(email["id"]))
        assert current is not None
        assert current.execution_status == "succeeded"
        claimed_at = current.execution_claimed_at
        if claimed_at is not None and claimed_at.tzinfo is None:
            claimed_at = claimed_at.replace(tzinfo=timezone.utc)
        assert claimed_at == email_claimed_at


def test_stale_claim_remains_executing(monkeypatch):
    monkeypatch.setattr("app.tools.registry.invoke", lambda *_args, **_kwargs: {"outcome": "sent"})
    owner, account = _client("Stale Status")
    created = _agent(owner, account, "stale-status")
    _policy(owner, account, created["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")
    claimed_at = datetime.now(timezone.utc) - timedelta(hours=1)
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(submitted["id"]))
        assert row is not None
        row.execution_status = "executing"
        row.execution_claimed_at = claimed_at
        db.commit()
    before = _stored(submitted["id"])
    audits = _audit_total(submitted["id"])
    seen = _status(created["api_key"], submitted["id"])
    assert seen.status_code == 200, seen.text
    assert seen.json()["execution_status"] == "executing"
    assert _stored(submitted["id"]) == before
    assert _audit_total(submitted["id"]) == audits


def test_database_errors_do_not_leak(monkeypatch):
    owner, account = _client("Status Database")
    created = _agent(owner, account, "status-database")
    _policy(owner, account, created["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")

    def _explode(*_args, **_kwargs):
        raise SQLAlchemyError("postgresql://status-user:status-secret@database.example/private")

    monkeypatch.setattr(action_routes, "_load_agent_action", _explode)
    failed = _status(created["api_key"], submitted["id"])
    assert failed.status_code == 503
    assert failed.json()["detail"] == "The database could not complete the request."
    assert "postgresql://" not in failed.text
    assert "status-secret" not in failed.text


def test_human_action_read_still_returns_its_existing_fields():
    owner, account = _client("Human Compatibility")
    created = _agent(owner, account, "human-still")
    _policy(owner, account, created["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")
    viewed = owner.get(f"/actions/{submitted['id']}")
    assert viewed.status_code == 200, viewed.text
    assert viewed.json()["resource"] == SECRET_RESOURCE
    assert "execution_status" in viewed.json()
    assert "action_request_id" not in viewed.json()
