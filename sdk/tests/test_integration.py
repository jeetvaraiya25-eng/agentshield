"""SDK calls against the real FastAPI app. The policy engine and executor are not mocked."""

import os
import tempfile
import uuid
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")

_DB_PATH = Path(tempfile.mkdtemp()) / "sdk-integration.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "sdk-integration-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["APPROVAL_TTL_HOURS"] = "24"

import httpx
import importlib.util
from sqlalchemy import func, select

from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Approval, AuditLog
from app.main import app

_TRANSPORT_SPEC = importlib.util.spec_from_file_location("app_transport", Path(__file__).with_name("app_transport.py"))
assert _TRANSPORT_SPEC is not None and _TRANSPORT_SPEC.loader is not None
_transport_module = importlib.util.module_from_spec(_TRANSPORT_SPEC)
_TRANSPORT_SPEC.loader.exec_module(_transport_module)
SyncAppTransport = _transport_module.SyncAppTransport

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)

BASE = "http://127.0.0.1:8000"


def _human() -> httpx.Client:
    return httpx.Client(transport=SyncAppTransport(app), base_url=BASE)


def _account(human: httpx.Client) -> dict:
    response = human.post(
        "/auth/register",
        json={"email": f"sdk-{uuid.uuid4()}@example.com", "name": "SDK Owner", "password": "correct-horse-1"},
    )
    assert response.status_code == 201, response.status_code
    body = response.json()
    return {"csrf": body["csrf_token"], "headers": {"X-CSRF-Token": body["csrf_token"]}}


def _agent(human: httpx.Client, account: dict, name: str) -> dict:
    response = human.post("/agents", json={"name": name}, headers=account["headers"])
    assert response.status_code == 201, response.status_code
    return response.json()


def _policy(human: httpx.Client, account: dict, agent_id: str, tool: str, action: str, effect: str) -> None:
    response = human.post(
        "/policies",
        json={"agent_id": agent_id, "name": f"{effect}-{tool}", "tool": tool, "action": action, "effect": effect, "priority": 10},
        headers=account["headers"],
    )
    assert response.status_code == 201, response.status_code


def _sdk(agent: dict, *, withhold_execute: bool = False):
    from agentshield import AgentShield

    transport = SyncAppTransport(app, withhold_execute=withhold_execute)
    client = AgentShield(agent["api_key"], BASE, agent_id=agent["id"], _transport=transport, approval_timeout=5, poll_interval=1)
    return client, transport


def _audits(action_id: str, event_type: str) -> int:
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.action_request_id == uuid.UUID(action_id),
                AuditLog.event_type == event_type,
            )
        )
    return int(count or 0)


def test_allow_executes_through_the_real_gateway():
    from agentshield import Execution

    human = _human()
    account = _account(human)
    created = _agent(human, account, "sdk-allow")
    _policy(human, account, created["id"], "email", "send", "ALLOW")
    client, transport = _sdk(created)
    finished = client.run("email", "send", {"to": "person@example.com", "subject": "Hello", "body": "A short note"})
    assert isinstance(finished, Execution)
    assert finished.result.outcome == "sent"
    assert finished.simulated is True
    assert transport.calls.count(("POST", "/actions")) == 1
    assert transport.calls.count(("POST", f"/actions/{finished.action_request_id}/execute")) == 1
    with SessionLocal() as db:
        row = db.get(ActionRequest, finished.action_request_id)
    assert row is not None
    assert row.execution_status == "succeeded"
    assert _audits(str(finished.action_request_id), "execution_succeeded") == 1
    client.close()
    human.close()


def test_block_does_not_call_the_simulator():
    from agentshield import PolicyDenied

    human = _human()
    account = _account(human)
    created = _agent(human, account, "sdk-block")
    _policy(human, account, created["id"], "files", "delete", "BLOCK")
    client, transport = _sdk(created)
    with pytest.raises(PolicyDenied):
        client.run("files", "delete", {"path": "demo/fictional-notes.txt"}, resource="demo/fictional-notes.txt")
    assert ("POST", "/actions") in transport.calls
    assert not any(path.endswith("/execute") for _method, path in transport.calls)
    submitted = transport.calls
    assert submitted.count(("POST", "/actions")) == 1
    with SessionLocal() as db:
        row = db.scalars(select(ActionRequest).where(ActionRequest.agent_id == uuid.UUID(created["id"]))).one()
    assert row.decision == "BLOCK"
    assert row.status == "blocked"
    assert row.execution_status == "not_started"
    assert _audits(str(row.id), "execution_succeeded") == 0
    assert _audits(str(row.id), "execution_claimed") == 0
    client.close()
    human.close()


def test_human_approval_is_required_before_the_sdk_executes():
    human = _human()
    account = _account(human)
    created = _agent(human, account, "sdk-approval")
    _policy(human, account, created["id"], "payments", "charge", "REQUIRE_APPROVAL")
    client, transport = _sdk(created)
    submitted = client.submit("payments", "charge", {"amount": 20, "currency": "USD"})
    assert submitted.decision == "REQUIRE_APPROVAL"
    pending = human.get("/approvals", params={"status": "pending"})
    assert pending.status_code == 200, pending.status_code
    approval_id = next(item["id"] for item in pending.json() if item["action_request_id"] == str(submitted.id))
    decided = human.post(
        f"/approvals/{approval_id}/decision",
        json={"status": "approved"},
        headers=account["headers"],
    )
    assert decided.status_code == 200, decided.status_code
    observed = client.resume(submitted.id)
    assert observed.approval_status == "approved"
    assert observed.approval_effectively_expired is False
    finished = client.execute(submitted.id)
    assert finished.result.outcome == "charged"
    assert transport.calls.count(("POST", "/actions")) == 1
    assert transport.calls.count(("POST", f"/actions/{submitted.id}/execute")) == 1
    client.close()
    human.close()


def test_rejected_and_expired_approvals_are_not_executed():
    from agentshield import ApprovalExpired, ApprovalRejected
    from datetime import datetime, timedelta, timezone

    human = _human()
    account = _account(human)
    created = _agent(human, account, "sdk-rejected")
    _policy(human, account, created["id"], "payments", "charge", "REQUIRE_APPROVAL")
    client, transport = _sdk(created)
    rejected = client.submit("payments", "charge", {"amount": 21, "currency": "USD"})
    pending = human.get("/approvals", params={"status": "pending"}).json()
    approval_id = next(item["id"] for item in pending if item["action_request_id"] == str(rejected.id))
    decision = human.post(
        f"/approvals/{approval_id}/decision",
        json={"status": "rejected"},
        headers=account["headers"],
    )
    assert decision.status_code == 200, decision.status_code
    with pytest.raises(ApprovalRejected):
        client.resume(rejected.id)
    expired = client.submit("payments", "charge", {"amount": 22, "currency": "USD"})
    with SessionLocal() as db:
        row = db.scalar(select(Approval).where(Approval.action_request_id == expired.id))
        assert row is not None
        row.created_at = datetime.now(timezone.utc) - timedelta(hours=48)
        db.commit()
        stored_status = row.status
    with pytest.raises(ApprovalExpired):
        client.resume(expired.id)
    with SessionLocal() as db:
        row = db.scalar(select(Approval).where(Approval.action_request_id == expired.id))
    assert row is not None
    assert row.status == stored_status == "pending"
    assert not any(path.endswith("/execute") for _method, path in transport.calls)
    client.close()
    human.close()


def test_another_agent_cannot_read_or_execute_the_action():
    from agentshield import ActionNotFound

    human = _human()
    other_human = _human()
    owner = _account(human)
    first = _agent(human, owner, "sdk-owner")
    _policy(human, owner, first["id"], "email", "send", "ALLOW")
    other_account = _account(other_human)
    second = _agent(other_human, other_account, "sdk-other")
    owner_client, _transport = _sdk(first)
    submitted = owner_client.submit("email", "send", {"to": "person@example.com", "subject": "Hello", "body": "A short note"})
    other_client, other_transport = _sdk(second)
    with pytest.raises(ActionNotFound):
        other_client.status(submitted.id)
    with pytest.raises(ActionNotFound):
        other_client.execute(submitted.id)
    assert other_transport.calls.count(("POST", f"/actions/{submitted.id}/execute")) == 1
    with SessionLocal() as db:
        row = db.get(ActionRequest, submitted.id)
    assert row is not None
    assert row.execution_status == "not_started"
    owner_client.close()
    other_client.close()
    human.close()
    other_human.close()


def test_invalid_stored_arguments_are_refused_without_calling_the_simulator():
    from agentshield import RequestRejected
    from app.security import executor

    calls: list[str] = []
    original = executor.invoke

    def wrapped(tool, action, arguments):
        calls.append(tool)
        return original(tool, action, arguments)

    human = _human()
    account = _account(human)
    created = _agent(human, account, "sdk-invalid-arguments")
    _policy(human, account, created["id"], "email", "send", "ALLOW")
    client, transport = _sdk(created)
    submitted = client.submit("email", "send", {"to": "not-an-email", "subject": "Hello", "body": "A short note"})
    executor.invoke = wrapped
    try:
        with pytest.raises(RequestRejected) as raised:
            client.execute(submitted.id)
    finally:
        executor.invoke = original
    assert raised.value.status_code == 403
    assert raised.value.action_id == submitted.id
    assert str(raised.value) == "The backend rejected the stored arguments."
    assert calls == []
    assert transport.calls.count(("POST", f"/actions/{submitted.id}/execute")) == 1
    with SessionLocal() as db:
        row = db.get(ActionRequest, submitted.id)
        audits = db.scalars(select(AuditLog).where(AuditLog.action_request_id == submitted.id)).all()
    assert row is not None
    assert row.execution_status == "prevented"
    assert any(item.event_type == "execution_prevented" and item.detail.get("reason") == "invalid_arguments" for item in audits)
    client.close()
    human.close()


def test_resume_is_read_only_and_a_withheld_execute_is_not_retried():
    from agentshield import UncertainExecution

    human = _human()
    account = _account(human)
    created = _agent(human, account, "sdk-resume")
    _policy(human, account, created["id"], "email", "send", "ALLOW")
    client, transport = _sdk(created)
    submitted = client.submit("email", "send", {"to": "person@example.com", "subject": "Hello", "body": "A short note"})
    before = list(transport.calls)
    observed = client.resume(submitted.id, approval_timeout=1)
    assert observed.decision == "ALLOW"
    assert transport.calls == before + [("GET", f"/actions/{submitted.id}/status")]
    client.close()

    withheld, withheld_transport = _sdk(created, withhold_execute=True)
    with pytest.raises(UncertainExecution) as raised:
        withheld.execute(submitted.id)
    assert raised.value.action_id == submitted.id
    assert withheld_transport.calls.count(("POST", f"/actions/{submitted.id}/execute")) == 1
    follow_up = withheld.status(submitted.id)
    assert follow_up.execution_status == "succeeded"
    resumed, resume_transport = _sdk(created)
    again = resumed.resume(submitted.id, approval_timeout=1)
    assert again.execution_status == "succeeded"
    assert all(method == "GET" for method, _path in resume_transport.calls)
    withheld.close()
    resumed.close()
    human.close()


def test_sdk_payment_recipient_uses_the_backend_decision():
    human = _human()
    account = _account(human)
    created = _agent(human, account, "sdk-recipient")
    _policy(human, account, created["id"], "payments", "charge", "ALLOW")
    response = human.post(
        "/policies",
        json={
            "agent_id": created["id"],
            "name": "recipient-block",
            "tool": "payments",
            "action": "charge",
            "effect": "BLOCK",
            "semantics_version": 2,
            "conditions": [{"field": "recipient", "operator": "ne", "value": "Shop_1"}],
        },
        headers=account["headers"],
    )
    assert response.status_code == 201, response.text
    from agentshield import ExecutionConflict

    client, transport = _sdk(created)
    legacy = client.submit("payments", "charge", {"amount": 20, "currency": "USD"})
    assert legacy.decision == "BLOCK"
    allowed = client.submit("payments", "charge", {"amount": 20, "currency": "USD", "recipient": "Shop_1"})
    assert allowed.decision == "ALLOW"
    finished = client.execute(allowed.id)
    assert finished.result.outcome == "charged"
    with pytest.raises(ExecutionConflict):
        client.execute(allowed.id)
    assert transport.calls.count(("POST", f"/actions/{allowed.id}/execute")) == 2
    denied = client.submit("payments", "charge", {"amount": 20, "currency": "USD", "recipient": "shop_1"})
    assert denied.decision == "BLOCK"
    client.close()
    human.close()
