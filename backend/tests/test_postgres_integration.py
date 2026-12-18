"""Opt-in API tests against the local PostgreSQL database.

These tests are skipped unless TEST_DATABASE_URL names the local
agentshield_test database on port 5433. They use the FastAPI application and
its PostgreSQL connection. They do not create tables. Cleanup deletes only
rows created by the test, and only after confirming the connected database.
"""

import json
import os
import threading
import uuid
from urllib.parse import urlparse

import pytest

_RAW_TEST_URL = os.environ.get("TEST_DATABASE_URL", "").strip()
if not _RAW_TEST_URL:
    pytest.skip(
        "PostgreSQL integration tests are opt-in. Set TEST_DATABASE_URL to the local agentshield_test database.",
        allow_module_level=True,
    )


def _approved_database_url(url: str) -> str:
    """Accept only the local test database. The password is never included in errors."""
    parsed = urlparse(url)
    host = parsed.hostname
    database = parsed.path.lstrip("/").split("/", 1)[0]
    if parsed.scheme not in {"postgresql+psycopg", "postgresql"}:
        pytest.fail("Refusing tests: TEST_DATABASE_URL must be a PostgreSQL URL.", pytrace=False)
    if host not in {"localhost", "127.0.0.1"} or parsed.port != 5433:
        pytest.fail("Refusing tests: TEST_DATABASE_URL must target localhost port 5433.", pytrace=False)
    if database != "agentshield_test" or parsed.username != "agentshield" or not parsed.password:
        pytest.fail(
            "Refusing tests: TEST_DATABASE_URL must use the agentshield user and agentshield_test database.",
            pytrace=False,
        )
    if parsed.scheme == "postgresql":
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


os.environ["DATABASE_URL"] = _approved_database_url(_RAW_TEST_URL)
os.environ["API_KEY_PEPPER"] = "pg-integration-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text

from app.database.connection import SessionLocal, engine
from app.database.models import (
    ActionRequest,
    Agent,
    AgentCredential,
    Approval,
    AuditLog,
    BenchmarkResult,
    Policy,
    User,
    UserSession,
)
from app.main import app
from app.routes.approvals import decide_approval
from app.schemas.approvals import ApprovalDecision
from tests.auth_helpers import bearer, csrf_headers, register_user

_TABLES = (
    User,
    Agent,
    Policy,
    ActionRequest,
    Approval,
    AuditLog,
    AgentCredential,
    UserSession,
    BenchmarkResult,
)
_created_user_ids: list[uuid.UUID] = []


def _assert_connected_test_database() -> None:
    """Stop before any cleanup when the connection is not the approved database."""
    if engine is None or SessionLocal is None:
        raise RuntimeError("Refusing tests because the application database engine is not configured.")
    url = engine.url
    if (
        url.host not in {"localhost", "127.0.0.1"}
        or url.port != 5433
        or url.database != "agentshield_test"
        or url.username != "agentshield"
    ):
        raise RuntimeError("Refusing tests because the engine does not target the local agentshield_test database.")
    with SessionLocal() as db:
        identity = db.execute(text("SELECT current_database(), current_user")).one()
    if tuple(identity) != ("agentshield_test", "agentshield"):
        raise RuntimeError("Refusing tests because the connection is not agentshield_test as agentshield.")


def _table_counts() -> dict[str, int]:
    _assert_connected_test_database()
    assert SessionLocal is not None
    with SessionLocal() as db:
        return {
            model.__tablename__: int(db.scalar(select(func.count()).select_from(model)) or 0)
            for model in _TABLES
        }


def _delete_created_users(user_ids: list[uuid.UUID]) -> None:
    """Delete one test's rows in foreign-key order. Other rows are left alone."""
    if not user_ids:
        return
    _assert_connected_test_database()
    assert SessionLocal is not None
    with SessionLocal() as db:
        identity = db.execute(text("SELECT current_database(), current_user")).one()
        if tuple(identity) != ("agentshield_test", "agentshield"):
            db.rollback()
            raise RuntimeError("Refusing to delete rows from an unapproved database.")
        agent_ids = list(db.scalars(select(Agent.id).where(Agent.owner_user_id.in_(user_ids))).all())
        if agent_ids:
            request_ids = list(
                db.scalars(select(ActionRequest.id).where(ActionRequest.agent_id.in_(agent_ids))).all()
            )
            if request_ids:
                db.execute(delete(Approval).where(Approval.action_request_id.in_(request_ids)))
                db.execute(delete(AuditLog).where(AuditLog.action_request_id.in_(request_ids)))
            db.execute(delete(AuditLog).where(AuditLog.agent_id.in_(agent_ids)))
            db.execute(delete(ActionRequest).where(ActionRequest.agent_id.in_(agent_ids)))
            db.execute(delete(Policy).where(Policy.agent_id.in_(agent_ids)))
            db.execute(delete(AgentCredential).where(AgentCredential.agent_id.in_(agent_ids)))
            db.execute(delete(Agent).where(Agent.id.in_(agent_ids)))
        db.execute(delete(UserSession).where(UserSession.user_id.in_(user_ids)))
        result = db.execute(delete(User).where(User.id.in_(user_ids)))
        if result.rowcount != len(user_ids):
            db.rollback()
            raise RuntimeError("Refusing cleanup because the user delete did not match the created rows.")
        db.commit()


@pytest.fixture(scope="module", autouse=True)
def _require_empty_approved_database():
    _assert_connected_test_database()
    before = _table_counts()
    if any(before.values()):
        pytest.fail(f"Refusing to run because agentshield_test already has rows: {before}", pytrace=False)
    yield
    after = _table_counts()
    assert after == {model.__tablename__: 0 for model in _TABLES}


@pytest.fixture(autouse=True)
def _remove_rows_created_by_the_test():
    _created_user_ids.clear()
    yield
    created = list(_created_user_ids)
    _delete_created_users(created)
    _created_user_ids.clear()


def _register(client: TestClient, name: str) -> dict[str, str]:
    account = register_user(client, name)
    _created_user_ids.append(uuid.UUID(account["user_id"]))
    return account


def _create_agent(client: TestClient, account: dict[str, str], name: str) -> dict:
    response = client.post("/agents", json={"name": name}, headers=csrf_headers(account["csrf_token"]))
    assert response.status_code == 201, response.text
    return response.json()


def _create_policy(client: TestClient, account: dict[str, str], agent_id: str, tool: str, action: str, effect: str) -> dict:
    response = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": f"{effect}-{tool}", "tool": tool, "action": action, "effect": effect},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _submit(api_key: str, agent_id: str, tool: str, action: str):
    return TestClient(app).post(
        "/actions",
        json={"agent_id": agent_id, "tool": tool, "action": action},
        headers=bearer(api_key),
    )


def _approval_for(action_id: str) -> Approval:
    assert SessionLocal is not None
    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id)))
        assert approval is not None
        db.expunge(approval)
        return approval


def _audit_count(action_id: str, event_type: str) -> int:
    assert SessionLocal is not None
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action_request_id == uuid.UUID(action_id), AuditLog.event_type == event_type)
        )
    return int(count or 0)


def test_register_login_logout_csrf_and_unauthenticated_access():
    client = TestClient(app)
    email = f"pg-auth-{uuid.uuid4()}@example.com"
    registered = client.post(
        "/auth/register",
        json={"email": email, "name": "Postgres Owner", "password": "correct-horse-1"},
    )
    assert registered.status_code == 201, registered.text
    account = registered.json()
    _created_user_ids.append(uuid.UUID(account["user"]["id"]))
    cookies = [value.lower() for value in registered.headers.get_list("set-cookie")]
    session_cookie = next(value for value in cookies if "agentshield_session=" in value)
    csrf_cookie = next(value for value in cookies if "agentshield_csrf=" in value)
    assert "httponly" in session_cookie
    assert "samesite=lax" in session_cookie
    assert "httponly" not in csrf_cookie
    assert client.cookies.get("agentshield_session")
    assert client.cookies.get("agentshield_csrf") == account["csrf_token"]

    assert TestClient(app).get("/agents").status_code == 401
    assert client.post("/agents", json={"name": "missing-csrf"}).status_code == 403
    assert client.post(
        "/agents",
        json={"name": "wrong-csrf"},
        headers={"X-CSRF-Token": "not-the-token"},
    ).status_code == 403

    first_cookie = client.cookies.get("agentshield_session")
    client.cookies.clear()
    logged_in = client.post("/auth/login", json={"email": email, "password": "correct-horse-1"})
    assert logged_in.status_code == 200, logged_in.text
    assert logged_in.json()["user"]["id"] == account["user"]["id"]
    assert client.get("/agents").status_code == 200
    stale = TestClient(app)
    stale.cookies.set("agentshield_session", first_cookie)
    assert stale.get("/agents").status_code == 401

    current_cookie = client.cookies.get("agentshield_session")
    logged_out = client.post("/auth/logout", headers=csrf_headers(logged_in.json()["csrf_token"]))
    assert logged_out.status_code == 204
    revoked = TestClient(app)
    revoked.cookies.set("agentshield_session", current_cookie)
    assert revoked.get("/agents").status_code == 401


def test_agent_ownership_and_api_key_rotation():
    owner = TestClient(app)
    account = _register(owner, "Key Owner")
    created = _create_agent(owner, account, "postgres-agent")
    agent_id = created["id"]
    first_key = created["api_key"]
    secret = first_key.split(".", 1)[1]
    assert first_key.startswith("ash_agent_")
    assert SessionLocal is not None
    with SessionLocal() as db:
        agent = db.get(Agent, uuid.UUID(agent_id))
    assert agent is not None
    assert str(agent.owner_user_id) == account["user_id"]

    listed = owner.get(f"/agents/{agent_id}")
    credentials = owner.get(f"/agents/{agent_id}/credentials")
    assert listed.status_code == 200
    assert first_key not in listed.text
    assert secret not in listed.text
    assert secret not in credentials.text
    assert "secret_hash" not in credentials.text

    _create_policy(owner, account, agent_id, "email", "send", "ALLOW")
    rotated = owner.post(
        f"/agents/{agent_id}/credentials",
        headers=csrf_headers(account["csrf_token"]),
    )
    assert rotated.status_code == 201, rotated.text
    second_key = rotated.json()["api_key"]
    assert second_key != first_key
    assert _submit(second_key, agent_id, "email", "send").status_code == 201

    revoked = owner.post(
        f"/agents/{agent_id}/credentials/{rotated.json()['id']}/revoke",
        headers=csrf_headers(account["csrf_token"]),
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"
    with SessionLocal() as db:
        before = db.scalar(
            select(func.count()).select_from(ActionRequest).where(ActionRequest.agent_id == uuid.UUID(agent_id))
        )
    assert _submit(second_key, agent_id, "email", "send").status_code == 401
    with SessionLocal() as db:
        after = db.scalar(
            select(func.count()).select_from(ActionRequest).where(ActionRequest.agent_id == uuid.UUID(agent_id))
        )
    assert after == before
    assert _submit(first_key, agent_id, "email", "send").status_code == 201


def test_policy_decisions_statuses_and_audit_records():
    owner = TestClient(app)
    account = _register(owner, "Policy Owner")
    created = _create_agent(owner, account, "policy-agent")
    agent_id = created["id"]
    _create_policy(owner, account, agent_id, "email", "send", "ALLOW")
    _create_policy(owner, account, agent_id, "files", "delete", "BLOCK")
    _create_policy(owner, account, agent_id, "payments", "charge", "REQUIRE_APPROVAL")

    allowed = _submit(created["api_key"], agent_id, "email", "send")
    blocked = _submit(created["api_key"], agent_id, "files", "delete")
    held = _submit(created["api_key"], agent_id, "payments", "charge")
    unmatched = _submit(created["api_key"], agent_id, "calendar", "create")
    assert allowed.status_code == blocked.status_code == held.status_code == unmatched.status_code == 201

    assert allowed.json()["decision"] == "ALLOW"
    assert allowed.json()["status"] == "allowed"
    assert blocked.json()["decision"] == "BLOCK"
    assert blocked.json()["status"] == "blocked"
    assert held.json()["decision"] == "REQUIRE_APPROVAL"
    assert held.json()["status"] == "pending_approval"
    assert unmatched.json()["decision"] == "BLOCK"
    assert unmatched.json()["status"] == "blocked"

    for action_id, decision in (
        (allowed.json()["id"], "ALLOW"),
        (blocked.json()["id"], "BLOCK"),
        (held.json()["id"], "REQUIRE_APPROVAL"),
        (unmatched.json()["id"], "BLOCK"),
    ):
        assert _audit_count(action_id, "action_requested") == 1
        assert _audit_count(action_id, "action_decided") == 1
        assert SessionLocal is not None
        with SessionLocal() as db:
            decided = db.scalar(
                select(AuditLog).where(
                    AuditLog.action_request_id == uuid.UUID(action_id),
                    AuditLog.event_type == "action_decided",
                )
            )
        assert decided is not None
        assert decided.decision == decision

    approval = _approval_for(held.json()["id"])
    assert approval.status == "pending"
    assert approval.reviewer_user_id is None
    with SessionLocal() as db:
        unmatched_log = db.scalar(
            select(AuditLog).where(
                AuditLog.action_request_id == uuid.UUID(unmatched.json()["id"]),
                AuditLog.event_type == "action_decided",
            )
        )
    assert unmatched_log is not None
    assert unmatched_log.detail["matched_policy_id"] is None


def test_approve_reject_and_repeat_decision():
    owner = TestClient(app)
    account = _register(owner, "Reviewer Owner")
    created = _create_agent(owner, account, "approval-agent")
    agent_id = created["id"]
    _create_policy(owner, account, agent_id, "payments", "charge", "REQUIRE_APPROVAL")
    first = _submit(created["api_key"], agent_id, "payments", "charge")
    second = _submit(created["api_key"], agent_id, "payments", "charge")
    assert first.status_code == second.status_code == 201
    approve_id = str(_approval_for(first.json()["id"]).id)
    reject_id = str(_approval_for(second.json()["id"]).id)

    approved = owner.post(
        f"/approvals/{approve_id}/decision",
        json={"status": "approved", "reviewer": "Eve"},
        headers=csrf_headers(account["csrf_token"]),
    )
    rejected = owner.post(
        f"/approvals/{reject_id}/decision",
        json={"status": "rejected", "reviewer": "Eve"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert approved.status_code == rejected.status_code == 200
    assert approved.json()["reviewer"] == "Reviewer Owner"
    assert approved.json()["reviewer_user_id"] == account["user_id"]
    assert rejected.json()["reviewer_user_id"] == account["user_id"]

    repeated = owner.post(
        f"/approvals/{approve_id}/decision",
        json={"status": "rejected"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert repeated.status_code == 409

    for action_id, human_status in ((first.json()["id"], "approved"), (second.json()["id"], "rejected")):
        stored = owner.get(f"/actions/{action_id}")
        assert stored.status_code == 200
        assert stored.json()["decision"] == "REQUIRE_APPROVAL"
        assert stored.json()["status"] == human_status
        assert _audit_count(action_id, "approval_decided") == 1


def test_second_user_cannot_access_another_users_resources():
    owner = TestClient(app)
    intruder = TestClient(app)
    owner_account = _register(owner, "Resource Owner")
    intruder_account = _register(intruder, "Intruder")
    created = _create_agent(owner, owner_account, "private-agent")
    agent_id = created["id"]
    policy = _create_policy(owner, owner_account, agent_id, "payments", "charge", "REQUIRE_APPROVAL")
    submitted = _submit(created["api_key"], agent_id, "payments", "charge")
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    approval_id = str(_approval_for(action_id).id)

    assert intruder.get(f"/agents/{agent_id}").status_code == 404
    assert agent_id not in {row["id"] for row in intruder.get("/agents").json()}
    assert intruder.get(f"/policies/{agent_id}").status_code == 404
    assert intruder.patch(
        f"/policies/{policy['id']}",
        json={"enabled": False},
        headers=csrf_headers(intruder_account["csrf_token"]),
    ).status_code == 404
    assert intruder.get(f"/agents/{agent_id}/credentials").status_code == 404
    assert intruder.post(
        f"/agents/{agent_id}/credentials",
        headers=csrf_headers(intruder_account["csrf_token"]),
    ).status_code == 404
    assert intruder.post(
        f"/agents/{agent_id}/credentials/{created['credential_id']}/revoke",
        headers=csrf_headers(intruder_account["csrf_token"]),
    ).status_code == 404
    assert intruder.get(f"/actions/{action_id}").status_code == 404
    assert intruder.get(f"/actions/agent/{agent_id}").status_code == 404
    assert intruder.get(f"/approvals/{approval_id}").status_code == 404
    assert approval_id not in {row["id"] for row in intruder.get("/approvals").json()}
    refused = intruder.post(
        f"/approvals/{approval_id}/decision",
        json={"status": "approved"},
        headers=csrf_headers(intruder_account["csrf_token"]),
    )
    assert refused.status_code == 404
    assert _approval_for(action_id).status == "pending"


def test_inactive_agent_submission_writes_nothing():
    owner = TestClient(app)
    account = _register(owner, "Inactive Owner")
    created = _create_agent(owner, account, "inactive-agent")
    agent_id = created["id"]
    changed = owner.patch(
        f"/agents/{agent_id}",
        json={"status": "inactive"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert changed.status_code == 200, changed.text
    before = _table_counts()
    rejected = _submit(created["api_key"], agent_id, "email", "send")
    assert rejected.status_code == 403
    assert _table_counts() == before


def test_competing_approval_decisions_create_one_audit_record():
    owner = TestClient(app)
    account = _register(owner, "Race Owner")
    created = _create_agent(owner, account, "race-agent")
    agent_id = created["id"]
    _create_policy(owner, account, agent_id, "payments", "charge", "REQUIRE_APPROVAL")
    submitted = _submit(created["api_key"], agent_id, "payments", "charge")
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    approval_id = _approval_for(action_id).id
    barrier = threading.Barrier(2)
    outcomes: list[int] = []
    lock = threading.Lock()

    def attempt(decision: str) -> None:
        barrier.wait(timeout=5)
        assert SessionLocal is not None
        db = SessionLocal()
        try:
            try:
                decide_approval(
                    db,
                    approval_id,
                    ApprovalDecision(status=decision, comment="race"),
                    "Race Owner",
                    uuid.UUID(account["user_id"]),
                )
                code = 200
            except HTTPException as exc:
                code = exc.status_code
        finally:
            db.close()
        with lock:
            outcomes.append(code)

    threads = [
        threading.Thread(target=attempt, args=("approved",)),
        threading.Thread(target=attempt, args=("rejected",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert sorted(outcomes) == [200, 409]
    assert _audit_count(action_id, "approval_decided") == 1
    stored = owner.get(f"/actions/{action_id}")
    assert stored.json()["decision"] == "REQUIRE_APPROVAL"
    assert stored.json()["status"] in {"approved", "rejected"}


def _email_arguments() -> dict[str, str]:
    return {"to": "person@example.com", "subject": "Hello", "body": "A short note"}


def _submit_email(api_key: str, agent_id: str):
    return TestClient(app).post(
        "/actions",
        json={"agent_id": agent_id, "tool": "email", "action": "send", "arguments": _email_arguments()},
        headers=bearer(api_key),
    )


def _race_execution(action_id: str, agent_id: str, api_key: str) -> list[int]:
    from app.security.credentials import parse_agent_key
    from app.security.executor import execute_action

    parsed = parse_agent_key(api_key)
    assert parsed is not None
    key_id, secret = parsed
    barrier = threading.Barrier(2)
    outcomes: list[int] = []
    lock = threading.Lock()

    def attempt() -> None:
        barrier.wait(timeout=5)
        assert SessionLocal is not None
        db = SessionLocal()
        try:
            try:
                execute_action(db, uuid.UUID(action_id), uuid.UUID(agent_id), key_id, secret)
                code = 200
            except HTTPException as exc:
                code = exc.status_code
        finally:
            db.close()
        with lock:
            outcomes.append(code)

    threads = [threading.Thread(target=attempt), threading.Thread(target=attempt)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    return outcomes


def test_concurrent_allow_execution_invokes_the_simulator_once(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    lock = threading.Lock()
    original = executor.invoke

    def wrapped(tool, action, arguments):
        with lock:
            calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner = TestClient(app)
    account = _register(owner, "Concurrent Allow")
    created = _create_agent(owner, account, "allow-race")
    agent_id = created["id"]
    _create_policy(owner, account, agent_id, "email", "send", "ALLOW")
    submitted = _submit_email(created["api_key"], agent_id)
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    outcomes = _race_execution(action_id, agent_id, created["api_key"])
    assert sorted(outcomes) == [200, 409]
    assert calls == [1]
    assert _audit_count(action_id, "execution_succeeded") == 1
    replay = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
    assert replay.status_code == 409, replay.text
    assert calls == [1]
    assert SessionLocal is not None
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
    assert row is not None
    assert row.execution_status == "succeeded"
    assert row.execution_result == {"outcome": "sent"}


def test_concurrent_approved_execution_invokes_the_simulator_once(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    lock = threading.Lock()
    original = executor.invoke

    def wrapped(tool, action, arguments):
        with lock:
            calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner = TestClient(app)
    account = _register(owner, "Concurrent Approval")
    created = _create_agent(owner, account, "approval-race")
    agent_id = created["id"]
    _create_policy(owner, account, agent_id, "email", "send", "REQUIRE_APPROVAL")
    submitted = _submit_email(created["api_key"], agent_id)
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    approval = _approval_for(action_id)
    decided = owner.post(
        f"/approvals/{approval.id}/decision",
        json={"status": "approved", "comment": "Ship it"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert decided.status_code == 200, decided.text
    outcomes = _race_execution(action_id, agent_id, created["api_key"])
    assert sorted(outcomes) == [200, 409]
    assert calls == [1]
    assert _audit_count(action_id, "execution_succeeded") == 1
    replay = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
    assert replay.status_code == 409, replay.text
    assert calls == [1]
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
    assert row is not None
    assert row.execution_status == "succeeded"
    assert row.decision == "REQUIRE_APPROVAL"


def test_concurrent_stale_claim_reconciliation_records_one_recovery(monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.config import settings
    from app.security import executor

    calls: list[int] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append(1))
    owner = TestClient(app)
    account = _register(owner, "Recovery Race")
    created = _create_agent(owner, account, "recovery-race")
    agent_id = created["id"]
    _create_policy(owner, account, agent_id, "email", "send", "ALLOW")
    submitted = _submit_email(created["api_key"], agent_id)
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        assert row is not None
        row.execution_status = "executing"
        row.execution_claimed_at = datetime.now(timezone.utc) - timedelta(
            seconds=settings.execution_claim_timeout_seconds + 5
        )
        db.commit()
    outcomes = _race_execution(action_id, agent_id, created["api_key"])
    assert outcomes == [409, 409]
    assert calls == []
    assert _audit_count(action_id, "execution_recovered") == 1
    assert _audit_count(action_id, "execution_succeeded") == 0
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
    assert row is not None
    assert row.execution_status == "unknown"
    assert row.execution_result == {"outcome": "unknown"}
    replay = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
    assert replay.status_code == 409, replay.text
    assert calls == []


def test_audit_retrieval_is_owner_scoped_and_paginated():
    owner = TestClient(app)
    intruder = TestClient(app)
    owner_account = _register(owner, "Audit Owner")
    _register(intruder, "Audit Intruder")
    created = _create_agent(owner, owner_account, "audit-pg")
    _create_policy(owner, owner_account, created["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    first = owner.get("/audit-logs", params={"action_request_id": action_id, "limit": 1, "offset": 0})
    second = owner.get("/audit-logs", params={"action_request_id": action_id, "limit": 1, "offset": 1})
    assert first.status_code == 200, first.text
    assert first.json()["total"] == 2
    assert second.json()["total"] == 2
    assert len(first.json()["items"]) == 1
    assert len(second.json()["items"]) == 1
    assert first.json()["items"][0]["id"] != second.json()["items"][0]["id"]
    assert first.json()["items"][0]["tool"] == "email"
    assert first.json()["items"][0]["action"] == "send"
    audit_id = first.json()["items"][0]["id"]
    missing = owner.get(f"/audit-logs/{uuid.uuid4()}")
    foreign = intruder.get(f"/audit-logs/{audit_id}")
    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json() == missing.json()
    assert intruder.get("/audit-logs", params={"agent_id": created["id"]}).status_code == 404
    assert intruder.get("/audit-logs").json()["total"] == 0
    keyed = TestClient(app).get("/audit-logs", headers=bearer(created["api_key"]))
    assert keyed.status_code == 401


def test_dashboard_counts_and_human_action_fields_stay_owner_scoped():
    from datetime import datetime, timezone

    owner = TestClient(app)
    intruder = TestClient(app)
    owner_account = _register(owner, "Dashboard Owner")
    intruder_account = _register(intruder, "Dashboard Intruder")
    created = _create_agent(owner, owner_account, "dashboard-pg")
    other = _create_agent(intruder, intruder_account, "dashboard-other")
    _create_policy(owner, owner_account, created["id"], "email", "send", "ALLOW")
    _create_policy(intruder, intruder_account, other["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")
    assert submitted.status_code == 201, submitted.text
    assert "execution_status" not in submitted.json()
    _submit(other["api_key"], other["id"], "email", "send")
    action_id = submitted.json()["id"]
    boundary = datetime.now(timezone.utc)
    assert SessionLocal is not None
    with SessionLocal() as db:
        approval = Approval(
            action_request_id=uuid.UUID(action_id),
            status="approved",
            expires_at=boundary,
        )
        db.add(approval)
        row = db.get(ActionRequest, uuid.UUID(action_id))
        assert row is not None
        row.execution_status = "succeeded"
        row.execution_result = {"outcome": "sent", "password": "pg-result-secret"}
        db.commit()
    dashboard = owner.get("/dashboard")
    assert dashboard.status_code == 200, dashboard.text
    body = dashboard.json()
    assert body["actions"]["total"] == 1
    assert body["actions"]["decisions"]["allow"] == 1
    assert body["actions"]["executions"]["succeeded"] == 1
    assert body["approvals"]["approved"] == 1
    assert body["approvals"]["approved_expired"] == 1
    assert body["approvals"]["approved_unexpired"] == 0
    assert intruder.get("/dashboard").json()["actions"]["total"] == 1
    viewed = owner.get(f"/actions/{action_id}")
    assert viewed.status_code == 200, viewed.text
    assert viewed.json()["execution_status"] == "succeeded"
    assert viewed.json()["execution_result"] == {"outcome": "sent"}
    assert viewed.json()["approval_status"] == "approved"
    assert viewed.json()["approval_effectively_expired"] is True
    assert "pg-result-secret" not in viewed.text
    assert intruder.get(f"/actions/{action_id}").status_code == 404
    recent = body["recent_actions"]
    assert [item["id"] for item in recent] == [action_id]
    assert recent[0]["execution_status"] == "succeeded"
    assert "arguments" not in recent[0]
    assert "pg-result-secret" not in json.dumps(recent)
    foreign_recent = intruder.get("/dashboard").json()["recent_actions"]
    assert action_id not in {item["id"] for item in foreign_recent}


def test_recent_actions_are_ordered_bounded_and_owner_scoped():
    from datetime import datetime, timedelta, timezone

    owner = TestClient(app)
    intruder = TestClient(app)
    owner_account = _register(owner, "Recent Owner")
    intruder_account = _register(intruder, "Recent Intruder")
    created = _create_agent(owner, owner_account, "recent-pg")
    other = _create_agent(intruder, intruder_account, "recent-other")
    moment = datetime(2026, 5, 1, tzinfo=timezone.utc)
    owned_ids = []
    assert SessionLocal is not None
    with SessionLocal() as db:
        for number in range(9):
            row = ActionRequest(
                agent_id=uuid.UUID(created["id"]),
                tool="database",
                action="read",
                arguments={"table": "customers", "limit": 1, "secret": "pg-argument-secret"},
                decision="ALLOW",
                status="allowed",
                execution_status="succeeded",
                created_at=moment + timedelta(minutes=number),
            )
            db.add(row)
            db.flush()
            owned_ids.append(str(row.id))
        foreign = ActionRequest(
            agent_id=uuid.UUID(other["id"]),
            tool="payments",
            action="charge",
            arguments={"secret": "pg-argument-secret"},
            decision="BLOCK",
            status="blocked",
            execution_status="prevented",
            created_at=moment + timedelta(hours=1),
        )
        db.add(foreign)
        db.commit()
        foreign_id = str(foreign.id)
    dashboard = owner.get("/dashboard")
    assert dashboard.status_code == 200, dashboard.text
    recent = dashboard.json()["recent_actions"]
    assert [item["id"] for item in recent] == list(reversed(owned_ids[1:]))
    assert len(recent) == 8
    assert all(item["agent_id"] == created["id"] for item in recent)
    assert all("arguments" not in item for item in recent)
    assert "pg-argument-secret" not in dashboard.text
    assert foreign_id not in dashboard.text
    intruder_recent = intruder.get("/dashboard").json()["recent_actions"]
    assert [item["id"] for item in intruder_recent] == [foreign_id]


def test_database_read_replay_invokes_the_simulator_once(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner = TestClient(app)
    account = _register(owner, "Database Replay")
    created = _create_agent(owner, account, "database-replay")
    _create_policy(owner, account, created["id"], "database", "read", "ALLOW")
    submitted = TestClient(app).post(
        "/actions",
        json={
            "agent_id": created["id"],
            "tool": "database",
            "action": "read",
            "arguments": {"table": "customers", "limit": 1},
        },
        headers=bearer(created["api_key"]),
    )
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    first = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
    second = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
    assert first.status_code == 200, first.text
    assert first.json()["result"] == {"outcome": "read", "row_count": 1}
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["message"] == "This action cannot be executed again."
    assert second.json()["detail"]["execution_status"] == "succeeded"
    assert calls == [1]


def test_agent_status_is_owner_key_scoped_and_read_only():
    from datetime import datetime, timedelta, timezone

    owner = TestClient(app)
    intruder = TestClient(app)
    owner_account = _register(owner, "Status Owner")
    intruder_account = _register(intruder, "Status Intruder")
    created = _create_agent(owner, owner_account, "status-pg")
    other = _create_agent(intruder, intruder_account, "status-other")
    _create_policy(owner, owner_account, created["id"], "payments", "charge", "REQUIRE_APPROVAL")
    _create_policy(intruder, intruder_account, other["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "payments", "charge")
    assert submitted.status_code == 201, submitted.text
    foreign = _submit(other["api_key"], other["id"], "email", "send")
    action_id = submitted.json()["id"]
    anonymous = TestClient(app).get(f"/actions/{action_id}/status")
    session_only = owner.get(f"/actions/{action_id}/status")
    assert anonymous.status_code == 401
    assert session_only.status_code == 401
    missing = TestClient(app).get(f"/actions/{uuid.uuid4()}/status", headers=bearer(created["api_key"]))
    hidden = TestClient(app).get(f"/actions/{action_id}/status", headers=bearer(other["api_key"]))
    assert missing.status_code == 404
    assert hidden.status_code == 404
    assert missing.json() == hidden.json()
    assert SessionLocal is not None
    boundary = datetime.now(timezone.utc) - timedelta(hours=24)
    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id)))
        row = db.get(ActionRequest, uuid.UUID(action_id))
        assert approval is not None and row is not None
        approval.created_at = boundary
        approval.comment = "pg-status-comment"
        row.execution_status = "executing"
        row.execution_claimed_at = boundary
        row.execution_result = {"outcome": "charged", "password": "pg-status-secret"}
        db.commit()
        audits = int(
            db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action_request_id == uuid.UUID(action_id))) or 0
        )
    viewed = TestClient(app).get(f"/actions/{action_id}/status", headers=bearer(created["api_key"]))
    assert viewed.status_code == 200, viewed.text
    body = viewed.json()
    assert body["decision"] == "REQUIRE_APPROVAL"
    assert body["action_status"] == "pending_approval"
    assert body["approval_status"] == "pending"
    assert body["approval_effectively_expired"] is True
    assert body["execution_status"] == "executing"
    assert body["execution_result"] == {"outcome": "unrecognized"}
    assert "pg-status-secret" not in viewed.text
    assert "pg-status-comment" not in viewed.text
    assert foreign.json()["id"] not in viewed.text
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id)))
        after = int(
            db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action_request_id == uuid.UUID(action_id))) or 0
        )
        assert row is not None and approval is not None
        assert row.execution_status == "executing"
        assert approval.status == "pending"
        assert after == audits
    changed = owner.patch(
        f"/agents/{created['id']}",
        json={"status": "inactive"},
        headers=csrf_headers(owner_account["csrf_token"]),
    )
    assert changed.status_code == 200, changed.text
    own = TestClient(app).get(f"/actions/{action_id}/status", headers=bearer(created["api_key"]))
    absent = TestClient(app).get(f"/actions/{uuid.uuid4()}/status", headers=bearer(created["api_key"]))
    foreign_status = TestClient(app).get(f"/actions/{foreign.json()['id']}/status", headers=bearer(created["api_key"]))
    assert own.status_code == 403
    assert absent.status_code == foreign_status.status_code == 404
    assert absent.json() == foreign_status.json()


def test_explanation_is_owner_scoped_and_releases_the_database_before_the_provider(monkeypatch):
    import json

    from app.config import settings
    from app.security import gemini_explainer

    owner = TestClient(app)
    intruder = TestClient(app)
    owner_account = _register(owner, "Explain Owner")
    intruder_account = _register(intruder, "Explain Intruder")
    created = _create_agent(owner, owner_account, "explain-pg")
    other = _create_agent(intruder, intruder_account, "explain-other")
    _create_policy(owner, owner_account, created["id"], "email", "send", "ALLOW")
    _create_policy(intruder, intruder_account, other["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"], "email", "send")
    foreign = _submit(other["api_key"], other["id"], "email", "send")
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    hidden = intruder.post(
        f"/actions/{action_id}/explain",
        headers=csrf_headers(intruder_account["csrf_token"]),
    )
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Action request not found."
    before = _audit_count(action_id, "action_decided")
    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "synthetic-gemini-key")
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "gemini_timeout_seconds", "8")
    monkeypatch.setattr(settings, "gemini_max_output_tokens", "256")
    monkeypatch.setattr(settings, "gemini_max_output_chars", "500")
    seen = {}

    def exchange(request, _timeout, _transport=None):
        seen["checked_out"] = engine.pool.checkedout()
        seen["body"] = request.data.decode()
        try:
            return 200, json.dumps(
                {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": '{"statement":"allow_not_started"}'}]},
                            "finishReason": "STOP",
                        }
                    ]
                }
            ).encode()
        finally:
            seen["closed"] = True

    monkeypatch.setattr(gemini_explainer, "_exchange", exchange)
    viewed = owner.post(f"/actions/{action_id}/explain", headers=csrf_headers(owner_account["csrf_token"]))
    assert viewed.status_code == 200, viewed.text
    assert viewed.json()["explanation_source"] == "gemini"
    assert "Supplementary note: ALLOW is only stored permission" in viewed.json()["explanation"]
    assert viewed.json()["decision"] == "ALLOW"
    assert "ignore" not in viewed.json()["review_guidance"]
    assert seen["checked_out"] == 0
    assert seen["closed"] is True
    assert foreign.json()["id"] not in seen["body"]
    assert _audit_count(action_id, "action_decided") == before
    assert SessionLocal is not None
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
    assert row is not None and row.decision == "ALLOW" and row.execution_status == "not_started"


def _conditional_payment(client: TestClient, account: dict[str, str], agent_id: str, effect: str, conditions: list) -> dict:
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": f"conditional-{effect}",
            "tool": "payments",
            "action": "charge",
            "effect": effect,
            "priority": 10,
            "semantics_version": 2,
            "conditions": conditions,
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _submit_charge(api_key: str, agent_id: str):
    return TestClient(app).post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": "payments",
            "action": "charge",
            "arguments": {"amount": 20, "currency": "USD"},
        },
        headers=bearer(api_key),
    )


def test_conditional_allow_execution_invokes_the_simulator_once(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner = TestClient(app)
    account = _register(owner, "Conditional Allow")
    created = _create_agent(owner, account, "conditional-allow")
    _conditional_payment(
        owner,
        account,
        created["id"],
        "ALLOW",
        [{"field": "amount", "operator": "lte", "value": 100}, {"field": "currency", "operator": "eq", "value": "USD"}],
    )
    submitted = _submit_charge(created["api_key"], created["id"])
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["decision"] == "ALLOW"
    outcomes = _race_execution(submitted.json()["id"], created["id"], created["api_key"])
    assert sorted(outcomes) == [200, 409]
    assert calls == [1]


def test_conditional_approval_decisions_create_one_record():
    from app.routes.approvals import decide_approval
    from app.schemas.approvals import ApprovalDecision

    owner = TestClient(app)
    account = _register(owner, "Conditional Approval")
    created = _create_agent(owner, account, "conditional-approval")
    _conditional_payment(
        owner,
        account,
        created["id"],
        "REQUIRE_APPROVAL",
        [{"field": "amount", "operator": "lte", "value": 100}, {"field": "currency", "operator": "eq", "value": "USD"}],
    )
    submitted = _submit_charge(created["api_key"], created["id"])
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["decision"] == "REQUIRE_APPROVAL"
    action_id = submitted.json()["id"]
    approval_id = _approval_for(action_id).id
    barrier = threading.Barrier(2)
    outcomes: list[int] = []
    lock = threading.Lock()

    def attempt(decision: str) -> None:
        barrier.wait(timeout=5)
        assert SessionLocal is not None
        db = SessionLocal()
        try:
            try:
                decide_approval(
                    db,
                    approval_id,
                    ApprovalDecision(status=decision, comment="conditional race"),
                    "Conditional Approval",
                    uuid.UUID(account["user_id"]),
                )
                code = 200
            except HTTPException as exc:
                code = exc.status_code
        finally:
            db.close()
        with lock:
            outcomes.append(code)

    threads = [
        threading.Thread(target=attempt, args=("approved",)),
        threading.Thread(target=attempt, args=("rejected",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(outcomes) == [200, 409]
    assert _audit_count(action_id, "approval_decided") == 1


def test_conditional_approved_execution_invokes_the_simulator_once(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner = TestClient(app)
    account = _register(owner, "Conditional Execute")
    created = _create_agent(owner, account, "conditional-execute")
    _conditional_payment(
        owner,
        account,
        created["id"],
        "REQUIRE_APPROVAL",
        [{"field": "amount", "operator": "lte", "value": 100}, {"field": "currency", "operator": "eq", "value": "USD"}],
    )
    submitted = _submit_charge(created["api_key"], created["id"])
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    approval = _approval_for(action_id)
    decided = owner.post(
        f"/approvals/{approval.id}/decision",
        json={"status": "approved", "comment": "Within the cap"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert decided.status_code == 200, decided.text
    outcomes = _race_execution(action_id, created["id"], created["api_key"])
    assert sorted(outcomes) == [200, 409]
    assert calls == [1]
    replay = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
    assert replay.status_code == 409
    assert calls == [1]


def test_conditional_block_execution_does_not_invoke_the_simulator(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    monkeypatch.setattr(executor, "invoke", lambda *args, **kwargs: calls.append(1))
    owner = TestClient(app)
    account = _register(owner, "Conditional Block")
    created = _create_agent(owner, account, "conditional-block")
    _conditional_payment(
        owner,
        account,
        created["id"],
        "BLOCK",
        [{"field": "amount", "operator": "gt", "value": 10}],
    )
    submitted = _submit_charge(created["api_key"], created["id"])
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["decision"] == "BLOCK"
    outcomes = _race_execution(submitted.json()["id"], created["id"], created["api_key"])
    assert sorted(outcomes) == [403, 409]
    assert calls == []


def test_postgres_policy_creation_stops_at_one_hundred():
    from app.database.models import Policy

    owner = TestClient(app)
    account = _register(owner, "Policy Limit")
    created = _create_agent(owner, account, "policy-limit")
    agent_id = created["id"]
    assert SessionLocal is not None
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
                )
                for index in range(99)
            ]
        )
        db.commit()
    barrier = threading.Barrier(2)
    outcomes: list[int] = []
    lock = threading.Lock()

    def create(name: str) -> None:
        barrier.wait(timeout=5)
        response = owner.post(
            "/policies",
            json={"agent_id": agent_id, "name": name, "tool": "email", "action": "send", "effect": "ALLOW"},
            headers=csrf_headers(account["csrf_token"]),
        )
        with lock:
            outcomes.append(response.status_code)

    threads = [threading.Thread(target=create, args=(f"race-{index}",)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(outcomes) == [201, 422]


def test_postgres_trigger_blocks_another_connection_and_rolls_back():
    from sqlalchemy.exc import DBAPIError, IntegrityError

    owner = TestClient(app)
    account = _register(owner, "Trigger Probe")
    created = _create_agent(owner, account, "trigger-probe")
    agent_id = created["id"]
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
                for index in range(100)
            ]
        )
        db.commit()
    assert engine is not None
    with engine.connect() as connection:
        security = connection.execute(
            text("SELECT prosecdef FROM pg_proc WHERE proname = 'agentshield_reject_policy_overflow'")
        ).scalar()
        assert security is False
        row_security = connection.execute(
            text("SELECT relrowsecurity FROM pg_class WHERE relname = 'policies'")
        ).scalar()
        connection.commit()
        try:
            with connection.begin():
                connection.execute(
                    text(
                        "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at) "
                        "VALUES (gen_random_uuid(), :agent, 'direct', '', 'ALLOW', 100, true, now())"
                    ),
                    {"agent": agent_id},
                )
            raise AssertionError("a direct insert passed the trigger")
        except (IntegrityError, DBAPIError) as exc:
            assert "policy_limit" in str(exc)
        if not row_security:
            connection.execute(text("DROP ROLE IF EXISTS agentshield_cap_probe"))
            connection.execute(text("CREATE ROLE agentshield_cap_probe NOLOGIN NOSUPERUSER NOBYPASSRLS"))
            connection.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.agents, public.policies "
                    "TO agentshield_cap_probe"
                )
            )
            connection.execute(text("GRANT agentshield_cap_probe TO CURRENT_USER"))
            connection.commit()
            try:
                nested = connection.begin()
                connection.execute(text("SET LOCAL ROLE agentshield_cap_probe"))
                try:
                    connection.execute(
                        text(
                            "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at) "
                            "VALUES (gen_random_uuid(), :agent, 'probe', '', 'ALLOW', 100, true, now())"
                        ),
                        {"agent": agent_id},
                    )
                    nested.commit()
                    raise AssertionError("the runtime-like role passed the trigger")
                except (IntegrityError, DBAPIError) as exc:
                    nested.rollback()
                    assert "policy_limit" in str(exc)
            finally:
                connection.execute(text("DROP OWNED BY agentshield_cap_probe"))
                connection.execute(text("DROP ROLE agentshield_cap_probe"))
                connection.commit()
        transaction = connection.begin()
        connection.execute(text("DROP TRIGGER policies_limit_insert ON policies"))
        try:
            connection.execute(text("SELECT 1/0"))
            raise AssertionError("the failure statement succeeded")
        except DBAPIError:
            transaction.rollback()
        present = connection.execute(
            text("SELECT count(*) FROM pg_trigger WHERE tgname = 'policies_limit_insert'")
        ).scalar()
        assert present == 1
        connection.execute(text("ALTER TABLE policies DISABLE TRIGGER policies_limit_insert"))
        connection.commit()
    try:
        with SessionLocal() as db:
            db.add(
                Policy(
                    agent_id=uuid.UUID(agent_id),
                    name="kept-over-limit",
                    effect="BLOCK",
                    tool="email",
                    action="send",
                    priority=0,
                    enabled=False,
                )
            )
            db.commit()
    finally:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE policies ENABLE TRIGGER policies_limit_insert"))
    listed = owner.get(f"/policies/{agent_id}", headers=csrf_headers(account["csrf_token"]))
    assert listed.headers["x-total-count"] == "101"
    extra = owner.post(
        "/policies",
        json={"agent_id": agent_id, "name": "one-more", "tool": "email", "action": "send", "effect": "ALLOW"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert extra.status_code == 422
    assert extra.json()["detail"] == "This agent already has 100 policies."
    kept = next(item for item in listed.json() if item["name"] == "kept-over-limit")
    edited = owner.patch(
        f"/policies/{kept['id']}",
        json={"priority": 7, "expected_revision": kept["revision"]},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert edited.status_code == 200, edited.text
    assert owner.delete(
        f"/policies/{kept['id']}",
        params={"expected_revision": edited.json()["revision"]},
        headers=csrf_headers(account["csrf_token"]),
    ).status_code == 204


_OVERFLOW_FUNCTION = """
CREATE OR REPLACE FUNCTION agentshield_reject_policy_overflow()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM 1 FROM agents WHERE id = NEW.agent_id FOR UPDATE;
    IF (SELECT COUNT(*) FROM policies WHERE agent_id = NEW.agent_id) >= 100 THEN
        RAISE EXCEPTION 'policy_limit' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$
"""


def test_postgres_readiness_rejects_a_disabled_or_replaced_trigger():
    from app.security.schema_readiness import schema_ready

    owner = TestClient(app)
    account = _register(owner, "Readiness Trigger")
    created = _create_agent(owner, account, "readiness-trigger")
    assert owner.get("/ready").status_code == 200
    assert engine is not None and SessionLocal is not None
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE policies DISABLE TRIGGER policies_limit_insert"))
    try:
        ready = owner.get("/ready")
        assert ready.status_code == 503
        assert "policies_limit" not in ready.text
        assert "agentshield_reject" not in ready.text
        with SessionLocal() as db:
            before = db.scalar(
                select(func.count()).select_from(ActionRequest).where(ActionRequest.agent_id == uuid.UUID(created["id"]))
            )
        submitted = TestClient(app).post(
            "/actions",
            json={
                "agent_id": created["id"],
                "tool": "payments",
                "action": "charge",
                "arguments": {"amount": 20, "currency": "USD"},
            },
            headers=bearer(created["api_key"]),
        )
        assert submitted.status_code == 503, submitted.text
        with SessionLocal() as db:
            after = db.scalar(
                select(func.count()).select_from(ActionRequest).where(ActionRequest.agent_id == uuid.UUID(created["id"]))
            )
        assert after == before
    finally:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE policies ENABLE TRIGGER policies_limit_insert"))
    assert owner.get("/ready").status_code == 200
    with engine.begin() as connection:
        connection.execute(text("CREATE OR REPLACE FUNCTION agentshield_reject_policy_overflow() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END; $$"))
    try:
        with SessionLocal() as db:
            assert schema_ready(db) is False
        assert owner.get("/ready").status_code == 503
    finally:
        with engine.begin() as connection:
            connection.execute(text(_OVERFLOW_FUNCTION))
    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER policies_limit_insert ON policies"))
        connection.execute(text("CREATE TABLE IF NOT EXISTS phase81_other (id integer)"))
        connection.execute(
            text(
                "CREATE TRIGGER policies_limit_insert BEFORE INSERT ON phase81_other "
                "FOR EACH ROW EXECUTE FUNCTION agentshield_reject_policy_overflow()"
            )
        )
    try:
        with SessionLocal() as db:
            assert schema_ready(db) is False
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TRIGGER IF EXISTS policies_limit_insert ON phase81_other"))
            connection.execute(text("DROP TABLE IF EXISTS phase81_other"))
            connection.execute(
                text(
                    "CREATE TRIGGER policies_limit_insert BEFORE INSERT ON policies "
                    "FOR EACH ROW EXECUTE FUNCTION agentshield_reject_policy_overflow()"
                )
            )
    assert owner.get("/ready").status_code == 200


def test_conditional_recipient_and_tightening_do_not_execute(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner = TestClient(app)
    account = _register(owner, "Conditional Recipient")
    created = _create_agent(owner, account, "conditional-recipient")
    _create_policy(owner, account, created["id"], "payments", "charge", "ALLOW")
    _conditional_payment(
        owner,
        account,
        created["id"],
        "BLOCK",
        [{"field": "recipient", "operator": "eq", "value": "Shop_1"}],
    )
    blocked = TestClient(app).post(
        "/actions",
        json={
            "agent_id": created["id"],
            "tool": "payments",
            "action": "charge",
            "arguments": {"amount": 20, "currency": "USD", "recipient": "Shop_1"},
        },
        headers=bearer(created["api_key"]),
    )
    assert blocked.status_code == 201, blocked.text
    assert blocked.json()["decision"] == "BLOCK"
    blocked_execute = TestClient(app).post(
        f"/actions/{blocked.json()['id']}/execute",
        headers=bearer(created["api_key"]),
    )
    assert blocked_execute.status_code == 403
    assert calls == []
    allowed = TestClient(app).post(
        "/actions",
        json={
            "agent_id": created["id"],
            "tool": "payments",
            "action": "charge",
            "arguments": {"amount": 20, "currency": "USD", "recipient": "Other_1"},
        },
        headers=bearer(created["api_key"]),
    )
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["decision"] == "ALLOW"
    allowed_execute = TestClient(app).post(
        f"/actions/{allowed.json()['id']}/execute",
        headers=bearer(created["api_key"]),
    )
    assert allowed_execute.status_code == 200, allowed_execute.text
    assert calls == [1]

    second = _create_agent(owner, account, "conditional-tighten")
    policy = _conditional_payment(
        owner,
        account,
        second["id"],
        "ALLOW",
        [{"field": "amount", "operator": "lte", "value": 100}],
    )
    submitted = TestClient(app).post(
        "/actions",
        json={
            "agent_id": second["id"],
            "tool": "payments",
            "action": "charge",
            "arguments": {"amount": 20, "currency": "USD"},
        },
        headers=bearer(second["api_key"]),
    )
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["decision"] == "ALLOW"
    tightened = owner.patch(
        f"/policies/{policy['id']}",
        json={
            "conditions": [{"field": "amount", "operator": "lte", "value": 1}],
            "expected_revision": policy["revision"],
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    assert tightened.status_code == 200, tightened.text
    prevented = TestClient(app).post(
        f"/actions/{submitted.json()['id']}/execute",
        headers=bearer(second["api_key"]),
    )
    assert prevented.status_code == 403, prevented.text
    assert calls == [1]


def test_concurrent_policy_revision_and_execution_stay_single(monkeypatch):
    from app.security import executor

    calls: list[int] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(1)
        return original(tool, action, arguments)

    monkeypatch.setattr(executor, "invoke", wrapped)
    owner = TestClient(app)
    account = _register(owner, "Conditional Race")
    created = _create_agent(owner, account, "conditional-race")
    policy = _conditional_payment(
        owner,
        account,
        created["id"],
        "ALLOW",
        [{"field": "amount", "operator": "lte", "value": 100}, {"field": "currency", "operator": "eq", "value": "USD"}],
    )
    submitted = _submit_charge(created["api_key"], created["id"])
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["decision"] == "ALLOW"
    action_id = submitted.json()["id"]
    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, int]] = []
    lock = threading.Lock()

    def patch() -> None:
        barrier.wait(timeout=5)
        response = owner.patch(
            f"/policies/{policy['id']}",
            json={"effect": "BLOCK", "expected_revision": policy["revision"]},
            headers=csrf_headers(account["csrf_token"]),
        )
        with lock:
            outcomes.append(("patch", response.status_code))

    def execute() -> None:
        barrier.wait(timeout=5)
        response = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
        with lock:
            outcomes.append(("execute", response.status_code))

    threads = [threading.Thread(target=patch), threading.Thread(target=execute)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(item[0] for item in outcomes) == ["execute", "patch"]
    execute_code = next(code for kind, code in outcomes if kind == "execute")
    patch_code = next(code for kind, code in outcomes if kind == "patch")
    assert patch_code == 200, outcomes
    assert execute_code in {200, 403}, outcomes
    assert calls == ([1] if execute_code == 200 else [])
    replay = TestClient(app).post(f"/actions/{action_id}/execute", headers=bearer(created["api_key"]))
    assert replay.status_code in {403, 409}
    assert calls == ([1] if execute_code == 200 else [])

    other = _create_agent(owner, account, "conditional-delete-race")
    fresh = _conditional_payment(
        owner,
        account,
        other["id"],
        "ALLOW",
        [{"field": "amount", "operator": "lte", "value": 50}],
    )
    waiting = _submit_charge(other["api_key"], other["id"])
    assert waiting.status_code == 201, waiting.text
    assert waiting.json()["decision"] == "ALLOW"
    barrier = threading.Barrier(2)
    pair: list[tuple[str, int]] = []

    def delete() -> None:
        barrier.wait(timeout=5)
        response = owner.delete(
            f"/policies/{fresh['id']}",
            params={"expected_revision": fresh["revision"]},
            headers=csrf_headers(account["csrf_token"]),
        )
        with lock:
            pair.append(("delete", response.status_code))

    def execute_again() -> None:
        barrier.wait(timeout=5)
        response = TestClient(app).post(
            f"/actions/{waiting.json()['id']}/execute",
            headers=bearer(other["api_key"]),
        )
        with lock:
            pair.append(("execute", response.status_code))

    threads = [threading.Thread(target=delete), threading.Thread(target=execute_again)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    delete_code = next(code for kind, code in pair if kind == "delete")
    second_code = next(code for kind, code in pair if kind == "execute")
    assert delete_code == 204, pair
    assert second_code in {200, 403}, pair
    expected_calls = (1 if execute_code == 200 else 0) + (1 if second_code == 200 else 0)
    assert len(calls) == expected_calls
