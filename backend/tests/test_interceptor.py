"""API tests for the action interceptor, using a temporary SQLite file."""

import os
import tempfile
import uuid
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "interceptor.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Approval, AuditLog
from app.database import models  # noqa: F401
from app.main import app
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None
Base.metadata.create_all(engine)

client = TestClient(app)
_OPERATOR: dict[str, str] | None = None
_KEYS: dict[str, str] = {}


def _operator() -> dict[str, str]:
    global _OPERATOR
    if _OPERATOR is None:
        _OPERATOR = register_user(client, "Interceptor Operator")
    return _OPERATOR


def _agent(name: str) -> str:
    operator = _operator()
    response = client.post("/agents", json={"name": name}, headers=csrf_headers(operator["csrf_token"]))
    assert response.status_code == 201, response.text
    body = response.json()
    _KEYS[body["id"]] = body["api_key"]
    return body["id"]


def _policy(agent_id: str, effect: str, tool="email", action="send", enabled=True, priority=100) -> str:
    operator = _operator()
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": f"{effect}-{tool}-{action}",
            "tool": tool,
            "action": action,
            "effect": effect,
            "enabled": enabled,
            "priority": priority,
        },
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _request(agent_id: str, tool="email", action="send", **extra):
    body = {"agent_id": agent_id, "tool": tool, "action": action}
    body.update(extra)
    return client.post("/actions", json=body, headers=bearer(_KEYS[agent_id]))


def _approvals_for(action_id: str) -> list[Approval]:
    with SessionLocal() as db:
        return list(db.scalars(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id))).all())


def _decided_log(action_id: str) -> AuditLog:
    with SessionLocal() as db:
        log = db.scalar(
            select(AuditLog).where(
                AuditLog.action_request_id == uuid.UUID(action_id),
                AuditLog.event_type == "action_decided",
            )
        )
    assert log is not None
    return log


def test_exact_allow_has_no_approval():
    agent_id = _agent("allow-agent")
    _policy(agent_id, "ALLOW")
    response = _request(agent_id)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["decision"] == "ALLOW"
    assert body["status"] == "allowed"
    assert body["status"] not in {"approved", "executed"}
    assert _approvals_for(body["id"]) == []


def test_exact_block_has_no_approval():
    agent_id = _agent("block-agent")
    _policy(agent_id, "BLOCK")
    response = _request(agent_id)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["decision"] == "BLOCK"
    assert body["status"] == "blocked"
    assert _approvals_for(body["id"]) == []


def test_require_approval_creates_one_pending_approval():
    agent_id = _agent("hold-agent")
    _policy(agent_id, "REQUIRE_APPROVAL")
    response = _request(agent_id)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["decision"] == "REQUIRE_APPROVAL"
    assert body["status"] == "pending_approval"
    approvals = _approvals_for(body["id"])
    assert len(approvals) == 1
    assert approvals[0].status == "pending"
    assert approvals[0].reviewer is None
    assert approvals[0].decided_at is None


def test_disabled_policy_does_not_decide():
    agent_id = _agent("disabled-agent")
    _policy(agent_id, "BLOCK", priority=1, enabled=False)
    _policy(agent_id, "ALLOW", priority=5, enabled=True)
    response = _request(agent_id)
    assert response.status_code == 201, response.text
    assert response.json()["decision"] == "ALLOW"
    assert response.json()["status"] == "allowed"


def test_another_agents_policy_is_ignored():
    requester = _agent("requester")
    owner = _agent("other-owner")
    _policy(owner, "ALLOW")
    response = _request(requester)
    assert response.status_code == 201, response.text
    assert response.json()["decision"] == "BLOCK"
    assert response.json()["status"] == "blocked"
    assert _approvals_for(response.json()["id"]) == []


def test_no_matching_policy_blocks():
    agent_id = _agent("no-match-agent")
    _policy(agent_id, "ALLOW", tool="filesystem", action="read")
    response = _request(agent_id, tool="email", action="send")
    assert response.status_code == 201, response.text
    assert response.json()["decision"] == "BLOCK"
    assert response.json()["status"] == "blocked"


def test_submitted_status_cannot_bypass_the_engine():
    agent_id = _agent("status-agent")
    _policy(agent_id, "BLOCK")
    response = _request(agent_id, status="approved")
    assert response.status_code == 201, response.text
    assert response.json()["decision"] == "BLOCK"
    assert response.json()["status"] == "blocked"


def test_action_decided_audit_records_the_decision():
    agent_id = _agent("audit-agent")
    policy_id = _policy(agent_id, "BLOCK")
    response = _request(agent_id)
    assert response.status_code == 201, response.text
    log = _decided_log(response.json()["id"])
    assert log.decision == "BLOCK"
    assert log.detail["matched_policy_id"] == policy_id
    assert log.detail["tool"] == "email"
    assert log.detail["action"] == "send"


def test_database_failure_rolls_back_all_related_records(monkeypatch):
    agent_id = _agent("rollback-agent")
    _policy(agent_id, "REQUIRE_APPROVAL")

    def fail_commit(self):
        raise SQLAlchemyError("forced failure")

    monkeypatch.setattr(Session, "commit", fail_commit)
    response = _request(agent_id)
    assert response.status_code == 503

    with SessionLocal() as db:
        agent_uuid = uuid.UUID(agent_id)
        actions = db.scalar(
            select(func.count()).select_from(ActionRequest).where(ActionRequest.agent_id == agent_uuid)
        )
        logs = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.agent_id == agent_uuid))
        approvals = db.scalar(
            select(func.count())
            .select_from(Approval)
            .join(ActionRequest)
            .where(ActionRequest.agent_id == agent_uuid)
        )
    assert actions == 0
    assert logs == 0
    assert approvals == 0
