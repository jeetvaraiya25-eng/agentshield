"""API tests for the human approval workflow, using a temporary SQLite file."""

import json
import os
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "approvals.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Approval, AuditLog
from app.database import models  # noqa: F401
from app.main import app
from app.routes.approvals import decide_approval
from app.schemas.approvals import ApprovalDecision
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)


@event.listens_for(engine, "connect")
def _wait_for_the_other_writer(dbapi_connection, _connection_record) -> None:
    """Give a competing decision time to wait instead of failing the lock."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA busy_timeout = 5000")
    cursor.close()


client = TestClient(app)
_OPERATOR: dict[str, str] | None = None
_KEYS: dict[str, str] = {}


def _operator() -> dict[str, str]:
    global _OPERATOR
    if _OPERATOR is None:
        _OPERATOR = register_user(client, "Ada Lovelace")
    return _OPERATOR


def _agent(name: str) -> str:
    operator = _operator()
    response = client.post("/agents", json={"name": name}, headers=csrf_headers(operator["csrf_token"]))
    assert response.status_code == 201, response.text
    body = response.json()
    _KEYS[body["id"]] = body["api_key"]
    return body["id"]


def _policy(agent_id: str, effect: str) -> None:
    operator = _operator()
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": f"{effect}-email-send",
            "tool": "email",
            "action": "send",
            "effect": effect,
        },
        headers=csrf_headers(operator["csrf_token"]),
    )
    assert response.status_code == 201, response.text


def _request(agent_id: str, **extra):
    body = {"agent_id": agent_id, "tool": "email", "action": "send", "resource": "inbox"}
    body.update(extra)
    return client.post("/actions", json=body, headers=bearer(_KEYS[agent_id]))


def _pending(name: str) -> dict[str, str]:
    agent_id = _agent(name)
    _policy(agent_id, "REQUIRE_APPROVAL")
    response = _request(agent_id)
    assert response.status_code == 201, response.text
    action_id = response.json()["id"]
    with SessionLocal() as db:
        approval = db.scalar(
            select(Approval).where(Approval.action_request_id == uuid.UUID(action_id))
        )
    assert approval is not None
    return {"approval_id": str(approval.id), "action_id": action_id}


def _decide(approval_id: str, status: str = "approved", reviewer: str | None = "Ada Lovelace", comment: str = "Looks safe"):
    operator = _operator()
    body = {"status": status, "comment": comment}
    if reviewer is not None:
        body["reviewer"] = reviewer
    return client.post(
        f"/approvals/{approval_id}/decision",
        json=body,
        headers=csrf_headers(operator["csrf_token"]),
    )


def _approval_log_count(action_id: str) -> int:
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.action_request_id == uuid.UUID(action_id),
                AuditLog.event_type == "approval_decided",
            )
        )
    return int(count or 0)


def test_pending_approvals_appear_newest_first():
    older = _pending("older-agent")
    newer = _pending("newer-agent")
    with SessionLocal() as db:
        row = db.get(Approval, uuid.UUID(older["approval_id"]))
        assert row is not None
        row.created_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()

    response = client.get("/approvals")
    assert response.status_code == 200, response.text
    ids = [row["id"] for row in response.json()]
    assert newer["approval_id"] in ids
    assert older["approval_id"] in ids
    assert ids.index(newer["approval_id"]) < ids.index(older["approval_id"])
    assert all(row["status"] == "pending" for row in response.json())


def test_approved_and_rejected_filters_and_invalid_filter():
    pending = _pending("filter-pending")
    approved = _pending("filter-approved")
    rejected = _pending("filter-rejected")
    assert _decide(approved["approval_id"], "approved").status_code == 200
    assert _decide(rejected["approval_id"], "rejected", reviewer="Bob").status_code == 200

    pending_ids = {row["id"] for row in client.get("/approvals").json()}
    assert pending["approval_id"] in pending_ids
    assert approved["approval_id"] not in pending_ids
    assert rejected["approval_id"] not in pending_ids

    explicit = {row["id"] for row in client.get("/approvals", params={"status": "pending"}).json()}
    assert pending["approval_id"] in explicit

    approved_ids = {row["id"] for row in client.get("/approvals", params={"status": "approved"}).json()}
    assert approved["approval_id"] in approved_ids
    assert pending["approval_id"] not in approved_ids

    rejected_ids = {row["id"] for row in client.get("/approvals", params={"status": "rejected"}).json()}
    assert rejected["approval_id"] in rejected_ids
    assert client.get("/approvals", params={"status": "executed"}).status_code == 422


def test_get_approval_by_id_and_unknown_id():
    pending = _pending("read-agent")
    response = client.get(f"/approvals/{pending['approval_id']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == pending["approval_id"]
    assert body["action_request_id"] == pending["action_id"]
    assert body["status"] == "pending"
    assert body["reviewer"] is None
    assert body["decided_at"] is None
    assert client.get(f"/approvals/{uuid.uuid4()}").status_code == 404


def test_approving_records_the_review_and_leaves_the_policy_decision():
    pending = _pending("approve-agent")
    response = _decide(pending["approval_id"], comment="Send it")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "approved"
    assert body["reviewer"] == "Ada Lovelace"
    assert body["comment"] == "Send it"
    assert body["decided_at"] is not None

    action = client.get(f"/actions/{pending['action_id']}")
    assert action.status_code == 200, action.text
    saved = action.json()
    assert saved["status"] == "approved"
    assert saved["decision"] == "REQUIRE_APPROVAL"
    assert saved["status"] != "executed"

    with SessionLocal() as db:
        log = db.scalar(
            select(AuditLog).where(
                AuditLog.action_request_id == uuid.UUID(pending["action_id"]),
                AuditLog.event_type == "approval_decided",
            )
        )
    assert log is not None
    assert log.decision == "REQUIRE_APPROVAL"
    assert log.detail["approval_id"] == pending["approval_id"]
    assert log.detail["human_decision"] == "approved"
    assert log.detail["reviewer"] == "Ada Lovelace"
    assert "comment" not in log.detail
    assert "Send it" not in json.dumps(log.detail)
    assert log.detail["tool"] == "email"
    assert log.detail["action"] == "send"
    assert "resource" not in log.detail
    assert log.detail["resource_present"] is True
    assert "inbox" not in json.dumps(log.detail)
    assert log.detail["request_hash_bound"] is True


def test_rejecting_stores_the_same_status_on_the_request():
    pending = _pending("reject-agent")
    response = _decide(pending["approval_id"], "rejected", reviewer="Bob", comment="No")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "rejected"
    assert response.json()["reviewer"] == "Ada Lovelace"
    assert response.json()["decided_at"] is not None

    action = client.get(f"/actions/{pending['action_id']}").json()
    assert action["status"] == "rejected"
    assert action["decision"] == "REQUIRE_APPROVAL"
    assert action["status"] != "executed"


def test_body_reviewer_does_not_override_the_authenticated_user():
    pending = _pending("reviewer-agent")
    missing_csrf = client.post(
        f"/approvals/{pending['approval_id']}/decision",
        json={"status": "approved", "comment": "No token"},
    )
    assert missing_csrf.status_code == 403
    assert client.get(f"/approvals/{pending['approval_id']}").json()["status"] == "pending"
    response = _decide(pending["approval_id"], reviewer="Eve")
    assert response.status_code == 200, response.text
    assert response.json()["reviewer"] == "Ada Lovelace"


def test_invalid_decision_status_is_rejected():
    pending = _pending("status-agent")
    pending_status = _decide(pending["approval_id"], "pending")
    executed = _decide(pending["approval_id"], "executed")
    assert pending_status.status_code == 422
    assert executed.status_code == 422
    assert client.get(f"/approvals/{pending['approval_id']}").json()["status"] == "pending"


def test_a_second_decision_conflicts_and_does_not_add_another_audit_row():
    pending = _pending("repeat-agent")
    first = _decide(pending["approval_id"], reviewer="Ada", comment="Once")
    assert first.status_code == 200, first.text
    decided_at = first.json()["decided_at"]
    second = _decide(pending["approval_id"], "rejected", reviewer="Eve", comment="Again")
    assert second.status_code == 409
    saved = client.get(f"/approvals/{pending['approval_id']}").json()
    assert saved["status"] == "approved"
    assert saved["reviewer"] == "Ada Lovelace"
    assert saved["comment"] == "Once"
    assert saved["decided_at"] == decided_at
    assert _approval_log_count(pending["action_id"]) == 1


def test_an_approval_for_a_request_that_does_not_require_approval_conflicts():
    agent_id = _agent("allowed-agent")
    _policy(agent_id, "ALLOW")
    created = _request(agent_id)
    assert created.status_code == 201, created.text
    action_id = created.json()["id"]
    with SessionLocal() as db:
        approval = Approval(action_request_id=uuid.UUID(action_id), status="pending")
        db.add(approval)
        db.commit()
        db.refresh(approval)
        approval_id = str(approval.id)

    response = _decide(approval_id)
    assert response.status_code == 409
    action = client.get(f"/actions/{action_id}").json()
    assert action["decision"] == "ALLOW"
    assert action["status"] == "allowed"
    saved = client.get(f"/approvals/{approval_id}").json()
    assert saved["status"] == "pending"
    assert saved["decided_at"] is None
    assert _approval_log_count(action_id) == 0


def test_deciding_one_approval_does_not_change_another_request():
    first = _pending("first-agent")
    second = _pending("second-agent")
    assert _decide(first["approval_id"]).status_code == 200
    other = client.get(f"/approvals/{second['approval_id']}").json()
    other_action = client.get(f"/actions/{second['action_id']}").json()
    assert other["status"] == "pending"
    assert other["decided_at"] is None
    assert other_action["status"] == "pending_approval"
    assert other_action["decision"] == "REQUIRE_APPROVAL"
    assert _approval_log_count(second["action_id"]) == 0


def test_database_failure_rolls_back_the_decision(monkeypatch):
    pending = _pending("rollback-agent")

    def fail_commit(self):
        raise SQLAlchemyError("forced failure")

    monkeypatch.setattr(Session, "commit", fail_commit)
    response = _decide(pending["approval_id"])
    assert response.status_code == 503
    assert "forced failure" not in response.text

    saved = client.get(f"/approvals/{pending['approval_id']}").json()
    action = client.get(f"/actions/{pending['action_id']}").json()
    assert saved["status"] == "pending"
    assert saved["reviewer"] is None
    assert saved["decided_at"] is None
    assert action["status"] == "pending_approval"
    assert action["decision"] == "REQUIRE_APPROVAL"
    assert _approval_log_count(pending["action_id"]) == 0


def test_competing_decisions_create_one_audit_entry():
    pending = _pending("race-agent")
    owner_id = uuid.UUID(_operator()["user_id"])
    barrier = threading.Barrier(2)
    outcomes: list[int] = []
    lock = threading.Lock()

    def attempt(reviewer: str, decision: str) -> None:
        barrier.wait(timeout=5)
        assert SessionLocal is not None
        db = SessionLocal()
        try:
            payload = ApprovalDecision(status=decision, comment="race")
            try:
                decide_approval(db, uuid.UUID(pending["approval_id"]), payload, reviewer, owner_id)
                code = 200
            except HTTPException as exc:
                code = exc.status_code
        finally:
            db.close()
        with lock:
            outcomes.append(code)

    threads = [
        threading.Thread(target=attempt, args=("Ada", "approved")),
        threading.Thread(target=attempt, args=("Bob", "rejected")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert sorted(outcomes) == [200, 409]
    assert _approval_log_count(pending["action_id"]) == 1
    approval = client.get(f"/approvals/{pending['approval_id']}").json()
    action = client.get(f"/actions/{pending['action_id']}").json()
    assert approval["status"] == action["status"]
    assert action["status"] in {"approved", "rejected"}
    assert action["decision"] == "REQUIRE_APPROVAL"
    assert action["status"] != "executed"
