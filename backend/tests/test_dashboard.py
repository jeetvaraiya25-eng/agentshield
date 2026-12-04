"""Dashboard counts and the human action response."""

import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "dashboard.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["APPROVAL_TTL_HOURS"] = "24"

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import models  # noqa: F401
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Agent, Approval, AuditLog
from app.main import app
from app.routes import dashboard
from app.schemas.actions import sanitize_execution_result
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
SECRET = "dashboard-secret-value"


def _client(name: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    return client, register_user(client, name)


def _agent(client: TestClient, account: dict[str, str], name: str, status: str = "active") -> str:
    response = client.post(
        "/agents",
        json={"name": name, "status": status},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _reconciles(body: dict) -> None:
    actions = body["actions"]
    decisions = actions["decisions"]
    lifecycle = actions["action_status"]
    executions = actions["executions"]
    approvals = body["approvals"]
    agents = body["agents"]
    assert agents["active"] + agents["inactive"] + agents["other"] == agents["total"]
    assert sum(decisions.values()) == actions["total"]
    assert sum(lifecycle.values()) == actions["total"]
    assert sum(executions.values()) == actions["total"]
    assert approvals["pending"] == approvals["actionable_pending"] + approvals["pending_expired"]
    assert approvals["approved"] == approvals["approved_unexpired"] + approvals["approved_expired"]
    assert (
        approvals["pending"] + approvals["approved"] + approvals["rejected"] + approvals["other"]
        == approvals["total"]
    )
    assert approvals["effectively_expired"] == approvals["pending_expired"] + approvals["approved_expired"]


def test_dashboard_requires_a_human_session_and_an_empty_account_is_zero():
    owner, account = _client("Dash Owner")
    created = owner.post("/agents", json={"name": "keyed"}, headers=csrf_headers(account["csrf_token"]))
    assert created.status_code == 201, created.text
    anonymous = TestClient(app).get("/dashboard")
    keyed = TestClient(app).get("/dashboard", headers=bearer(created.json()["api_key"]))
    assert anonymous.status_code == 401
    assert keyed.status_code == 401
    assert anonymous.json()["detail"] == "Authentication is required."
    empty, _account = _client("Dash Empty")
    response = empty.get("/dashboard")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["agents"]["total"] == 0
    assert body["actions"]["total"] == 0
    assert body["approvals"]["total"] == 0
    assert body["recent_activity"] == []
    _reconciles(body)


def test_counts_are_owner_scoped_and_reconcile(monkeypatch):
    monkeypatch.setattr(dashboard, "_now", lambda: NOW)
    monkeypatch.setattr(settings, "approval_ttl_hours", 24)
    owner, account = _client("Dash Counts")
    intruder, intruder_account = _client("Dash Intruder")
    active = uuid.UUID(_agent(owner, account, "active-agent"))
    inactive = uuid.UUID(_agent(owner, account, "inactive-agent", status="inactive"))
    other_user_agent = uuid.UUID(_agent(intruder, intruder_account, "other-agent"))
    cutoff = NOW - timedelta(hours=24)
    with SessionLocal() as db:
        paused = Agent(name="paused-agent", description="", status="paused", owner_user_id=uuid.UUID(account["user_id"]))
        unowned = Agent(name="unowned-agent", description="", status="active", owner_user_id=None)
        db.add_all([paused, unowned])
        db.flush()
        rows = [
            _request(active, "ALLOW", "allowed", "not_started"),
            _request(active, "BLOCK", "blocked", "prevented"),
            _request(active, "REQUIRE_APPROVAL", "pending_approval", "not_started"),
            _request(active, "REQUIRE_APPROVAL", "approved", "succeeded", tool="payments", action="charge"),
            _request(active, "REQUIRE_APPROVAL", "rejected", "prevented"),
            _request(active, None, "legacy", "not_started", request_hash=None),
            _request(active, "MAYBE", "allowed", "weird"),
            _request(inactive, "ALLOW", "allowed", "failed"),
            _request(inactive, "ALLOW", "allowed", "unknown"),
            _request(inactive, "ALLOW", "allowed", "executing"),
            _request(other_user_agent, "ALLOW", "allowed", "succeeded"),
            _request(unowned.id, "ALLOW", "allowed", "succeeded"),
        ]
        db.add_all([paused, unowned, *rows])
        db.flush()
        db.add_all(
            [
                Approval(action_request_id=rows[2].id, status="pending", created_at=cutoff + timedelta(seconds=1)),
                Approval(action_request_id=rows[3].id, status="approved", created_at=cutoff, expires_at=NOW + timedelta(seconds=1)),
                Approval(action_request_id=rows[4].id, status="rejected", created_at=cutoff),
                Approval(action_request_id=rows[0].id, status="pending", created_at=cutoff),
                Approval(
                    action_request_id=rows[5].id,
                    status="approved",
                    created_at=cutoff,
                    expires_at=NOW,
                ),
                Approval(action_request_id=rows[6].id, status="approved", created_at=cutoff, expires_at=None),
                Approval(action_request_id=rows[7].id, status="held", created_at=cutoff),
                Approval(action_request_id=rows[10].id, status="approved", created_at=cutoff, expires_at=NOW + timedelta(days=1)),
            ]
        )
        db.commit()
    response = owner.get("/dashboard")
    assert response.status_code == 200, response.text
    body = response.json()
    _reconciles(body)
    assert body["agents"] == {"total": 3, "active": 1, "inactive": 1, "other": 1}
    assert body["actions"]["total"] == 10
    decisions = body["actions"]["decisions"]
    assert decisions == {
        "allow": 4,
        "block": 1,
        "require_approval": 3,
        "undecided": 1,
        "other": 1,
    }
    assert body["actions"]["executions"]["succeeded"] == 1
    assert body["actions"]["executions"]["other"] == 1
    assert body["actions"]["action_status"]["other"] == 1
    approvals = body["approvals"]
    assert approvals["total"] == 7
    assert approvals["pending"] == 2
    assert approvals["actionable_pending"] == 1
    assert approvals["pending_expired"] == 1
    assert approvals["approved"] == 3
    assert approvals["approved_unexpired"] == 1
    assert approvals["approved_expired"] == 2
    assert approvals["rejected"] == 1
    assert approvals["other"] == 1
    assert approvals["effectively_expired"] == 3
    intruder_body = intruder.get("/dashboard").json()
    assert intruder_body["actions"]["total"] == 1
    assert intruder_body["actions"]["executions"]["succeeded"] == 1
    assert intruder_body["approvals"]["approved"] == 1


def _request(agent_id, decision, status, execution_status, tool="email", action="send", request_hash="abc"):
    return ActionRequest(
        agent_id=agent_id,
        tool=tool,
        action=action,
        arguments={},
        resource=None,
        decision=decision,
        status=status,
        request_hash=request_hash,
        execution_status=execution_status,
    )


def test_recent_activity_is_limited_and_sanitized(monkeypatch):
    monkeypatch.setattr(dashboard, "_now", lambda: NOW)
    owner, account = _client("Dash Activity")
    intruder, intruder_account = _client("Dash Activity Intruder")
    agent_id = uuid.UUID(_agent(owner, account, "activity-agent"))
    foreign_agent = uuid.UUID(_agent(intruder, intruder_account, "foreign-activity"))
    moment = datetime(2026, 4, 1, tzinfo=timezone.utc)
    with SessionLocal() as db:
        foreign_action = ActionRequest(
            agent_id=foreign_agent,
            tool="email",
            action="send",
            arguments={"body": SECRET},
            resource=SECRET,
            decision="ALLOW",
            status="allowed",
            execution_status="not_started",
        )
        db.add(foreign_action)
        db.flush()
        rows = []
        for number in range(12):
            rows.append(
                AuditLog(
                    id=uuid.UUID(f"22222222-2222-4222-8222-{number:012d}"),
                    agent_id=agent_id,
                    event_type="action_requested",
                    created_at=moment,
                    detail={"tool": "wire", "action": "transfer", "resource": SECRET, "comment": SECRET},
                )
            )
        mismatched = AuditLog(
            id=uuid.UUID("22222222-2222-4222-8222-000000000099"),
            agent_id=agent_id,
            action_request_id=foreign_action.id,
            event_type="execution_succeeded",
            created_at=moment,
            detail={"tool": "payments", "action": "charge", "resource": SECRET},
        )
        rows.append(mismatched)
        db.add_all(rows)
        db.commit()
        foreign_action_id = str(foreign_action.id)
    response = owner.get("/dashboard")
    assert response.status_code == 200, response.text
    activity = response.json()["recent_activity"]
    assert len(activity) == 10
    assert [item["id"] for item in activity] == [
        f"22222222-2222-4222-8222-{number:012d}" for number in range(11, 1, -1)
    ]
    assert all(item["action_request_id"] is None for item in activity)
    assert all(item["tool"] == "unrecognized_tool" for item in activity)
    assert foreign_action_id not in response.text
    assert "000000000099" not in response.text
    assert SECRET not in response.text
    assert response.json()["recent_actions"] == []


def test_recent_actions_keep_one_current_row_per_action(monkeypatch):
    monkeypatch.setattr(dashboard, "_now", lambda: NOW)
    owner, account = _client("Dash Current Actions")
    agent_id = uuid.UUID(_agent(owner, account, "current-agent"))
    older = datetime(2026, 5, 1, tzinfo=timezone.utc)
    newer = datetime(2026, 5, 2, tzinfo=timezone.utc)
    with SessionLocal() as db:
        first = ActionRequest(
            agent_id=agent_id,
            tool="database",
            action="read",
            arguments={"table": "customers", "limit": 1},
            decision="ALLOW",
            status="allowed",
            execution_status="succeeded",
            created_at=older,
        )
        second = ActionRequest(
            agent_id=agent_id,
            tool="payments",
            action="charge",
            arguments={"amount": 20, "currency": "USD"},
            decision="REQUIRE_APPROVAL",
            status="approved",
            execution_status="succeeded",
            created_at=newer,
        )
        db.add_all([first, second])
        db.flush()
        db.add_all([
            AuditLog(agent_id=agent_id, action_request_id=first.id, event_type="execution_claimed", created_at=older, detail={}),
            AuditLog(agent_id=agent_id, action_request_id=first.id, event_type="execution_succeeded", created_at=newer, detail={}),
        ])
        db.commit()
        first_id = str(first.id)
    body = owner.get("/dashboard").json()
    assert [item["tool"] for item in body["recent_actions"]] == ["payments", "database"]
    database_row = body["recent_actions"][1]
    assert database_row["id"] == first_id
    assert database_row["execution_status"] == "succeeded"
    assert database_row["decision"] == "ALLOW"
    assert "arguments" not in database_row
    assert len(body["recent_activity"]) >= 2


def test_human_action_response_adds_safe_execution_fields():
    owner, account = _client("Dash Actions")
    intruder, _intruder_account = _client("Dash Action Intruder")
    agent_id = _agent(owner, account, "action-view")
    policy = owner.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": "allow-email",
            "tool": "email",
            "action": "send",
            "effect": "ALLOW",
            "priority": 1,
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    assert policy.status_code == 201, policy.text
    created_agent = owner.get("/agents").json()[0]
    # The create response above did not return the key. Read it from a fresh agent response.
    created = owner.post("/agents", json={"name": "action-key"}, headers=csrf_headers(account["csrf_token"]))
    api_key = created.json()["api_key"]
    # Use the policy agent. Its key was only on the first create, so create the policy on this agent.
    agent_id = created.json()["id"]
    owner.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": "allow-mail",
            "tool": "email",
            "action": "send",
            "effect": "ALLOW",
            "priority": 1,
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    posted = TestClient(app).post(
        "/actions",
        json={"agent_id": agent_id, "tool": "email", "action": "send", "resource": SECRET, "arguments": {"body": SECRET}},
        headers=bearer(api_key),
    )
    assert posted.status_code == 201, posted.text
    assert "execution_status" not in posted.json()
    assert "execution_result" not in posted.json()
    assert "approval_status" not in posted.json()
    action_id = posted.json()["id"]
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        row.execution_status = "succeeded"
        row.execution_result = {"outcome": "sent", "password": SECRET, "row_count": True}
        db.commit()
    viewed = owner.get(f"/actions/{action_id}")
    assert viewed.status_code == 200, viewed.text
    body = viewed.json()
    assert body["execution_status"] == "succeeded"
    assert body["execution_result"] == {"outcome": "sent"}
    assert body["approval_status"] is None
    assert body["approval_effectively_expired"] is None
    assert body["pending_expires_at"] is None
    assert body["expires_at"] is None
    assert body["resource"] == SECRET
    assert SECRET not in str(body["execution_result"])
    listed = owner.get(f"/actions/agent/{agent_id}")
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["execution_status"] == "succeeded"
    assert intruder.get(f"/actions/{action_id}").status_code == 404
    del created_agent


def test_execution_result_rejects_invalid_row_counts_and_mismatches():
    assert sanitize_execution_result("database", "read", "succeeded", {"outcome": "read", "row_count": 1}) == {
        "outcome": "read",
        "row_count": 1,
    }
    assert sanitize_execution_result("database", "read", "succeeded", {"outcome": "read", "row_count": 0})["row_count"] == 0
    for invalid in (True, False, -1, 1.5, "1", {"count": 1}, "lots"):
        assert sanitize_execution_result(
            "database", "read", "succeeded", {"outcome": "read", "row_count": invalid}
        ) == {"outcome": "unrecognized"}
    assert sanitize_execution_result("email", "send", "succeeded", {"outcome": "sent", "row_count": 4}) == {
        "outcome": "sent"
    }
    assert sanitize_execution_result("email", "send", "succeeded", {"outcome": "read"}) == {"outcome": "unrecognized"}
    assert sanitize_execution_result("email", "send", "failed", {"outcome": "failed"}) == {"outcome": "failed"}
    assert sanitize_execution_result("email", "send", "unknown", {"outcome": "unknown"}) == {"outcome": "unknown"}
    assert sanitize_execution_result("email", "send", "not_started", None) is None
    assert sanitize_execution_result("email", "send", "succeeded", ["sent"]) == {"outcome": "unrecognized"}
    assert sanitize_execution_result("email", "send", "prevented", {"outcome": "sent", "resource": SECRET}) == {
        "outcome": "unrecognized"
    }


def test_dashboard_database_errors_are_safe(monkeypatch):
    owner, _account = _client("Dash Failure")

    def fail(*args, **kwargs):
        raise SQLAlchemyError("postgresql://dashboard-user:dashboard-secret@database.example/private")

    monkeypatch.setattr(dashboard, "_agent_counts", fail)
    response = owner.get("/dashboard")
    assert response.status_code == 503
    assert response.json()["detail"] == "The database could not complete the request."
    assert "dashboard-secret" not in response.text
    assert "postgresql://" not in response.text
