"""Human explanation endpoint. The provider is mocked and no external call is made."""

import asyncio
import json
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "explanation-endpoint.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "explanation-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["GEMINI_ENABLED"] = "false"

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Agent, Approval, AuditLog, Policy, UserSession
from app.main import app
from app.routes import actions as action_routes
from app.security import gemini_explainer
from app.security.explanation_limits import gate
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)

LEAK = "endpoint-secret-do-not-echo"
FIELDS = {
    "action_request_id",
    "decision",
    "action_status",
    "approval_status",
    "approval_effectively_expired",
    "execution_status",
    "explanation",
    "review_guidance",
    "explanation_source",
}


def _account(name: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    return client, register_user(client, name)


def _agent(client: TestClient, account: dict[str, str]) -> dict:
    response = client.post("/agents", json={"name": "explainer"}, headers=csrf_headers(account["csrf_token"]))
    assert response.status_code == 201, response.status_code
    return response.json()


def _policy(client: TestClient, account: dict[str, str], agent_id: str, tool: str, action: str, effect: str) -> None:
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": f"{effect}-{tool}",
            "description": LEAK,
            "tool": tool,
            "action": action,
            "effect": effect,
            "priority": 10,
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 201, response.status_code


def _submit(api_key: str, agent_id: str, tool: str = "email", action: str = "send") -> dict:
    response = TestClient(app).post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": tool,
            "action": action,
            "resource": f"resource-{LEAK}",
            "arguments": {"note": LEAK},
        },
        headers=bearer(api_key),
    )
    assert response.status_code == 201, response.status_code
    return response.json()


def _explain(client: TestClient, account: dict[str, str], action_id: str, body: bytes | None = None):
    return client.post(
        f"/actions/{action_id}/explain",
        headers=csrf_headers(account["csrf_token"]),
        content=b"" if body is None else body,
    )


def _owned_action() -> tuple[TestClient, dict[str, str], str]:
    client, account = _account(f"owner-{uuid.uuid4()}")
    created = _agent(client, account)
    _policy(client, account, created["id"], "email", "send", "ALLOW")
    submitted = _submit(created["api_key"], created["id"])
    return client, account, submitted["id"]


def _counts(action_id: str) -> tuple:
    assert SessionLocal is not None
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        assert row is not None
        audits = int(
            db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action_request_id == row.id)) or 0
        )
        approvals = int(
            db.scalar(select(func.count()).select_from(Approval).where(Approval.action_request_id == row.id)) or 0
        )
        return (row.decision, row.status, row.execution_status, row.request_hash, audits, approvals)


def _envelope(text: str) -> bytes:
    return json.dumps(
        {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
    ).encode()


class _Models:
    def __init__(self, text=None, error=None, probe=None, status=None, body=b""):
        self.text = text
        self.error = error
        self.probe = probe
        self.status = status
        self.body = body
        self.calls = []
        self.closed = False


def _install_provider(monkeypatch, models: _Models) -> None:
    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "synthetic-gemini-key")
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "gemini_timeout_seconds", "8")
    monkeypatch.setattr(settings, "gemini_max_output_tokens", "256")
    monkeypatch.setattr(settings, "gemini_max_output_chars", "500")

    def exchange(request, _timeout, _transport=None):
        if models.probe is not None:
            models.probe()
        models.calls.append(request.data.decode())
        try:
            if models.error is not None:
                raise models.error
            if models.status is not None:
                return models.status, models.body
            return 200, _envelope(models.text)
        finally:
            models.closed = True

    monkeypatch.setattr(gemini_explainer, "_exchange", exchange)


@pytest.fixture(autouse=True)
def _reset_explanation_gate():
    gate.reset()
    yield
    gate.reset()


def test_unauthorized_requests_do_not_call_the_provider(monkeypatch):
    calls = []
    monkeypatch.setattr(gemini_explainer, "request_explanation", lambda *args, **kwargs: calls.append(1))
    monkeypatch.setattr(gemini_explainer.gate, "begin", lambda *args, **kwargs: calls.append("quota"))
    client, account, action_id = _owned_action()
    key = _agent(client, account)["api_key"]
    missing_session = TestClient(app).post(f"/actions/{action_id}/explain")
    invalid_session = TestClient(app)
    invalid_session.cookies.set("agentshield_session", "not-a-session")
    invalid_session.cookies.set("agentshield_csrf", account["csrf_token"])
    invalid = invalid_session.post(
        f"/actions/{action_id}/explain",
        headers=csrf_headers(account["csrf_token"]),
    )
    assert SessionLocal is not None
    with SessionLocal() as db:
        session_row = db.scalar(select(UserSession).where(UserSession.user_id == uuid.UUID(account["user_id"])))
        assert session_row is not None
        session_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    expired = _explain(client, account, action_id)
    with SessionLocal() as db:
        session_row = db.scalar(select(UserSession).where(UserSession.user_id == uuid.UUID(account["user_id"])))
        assert session_row is not None
        session_row.expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        session_row.revoked_at = datetime.now(timezone.utc)
        db.commit()
    revoked = _explain(client, account, action_id)
    agent_only = TestClient(app).post(f"/actions/{action_id}/explain", headers=bearer(key))
    fresh, fresh_account, fresh_action = _owned_action()
    no_csrf = TestClient(app)
    no_csrf.cookies = fresh.cookies
    missing_csrf = no_csrf.post(f"/actions/{fresh_action}/explain")
    bad_csrf = fresh.post(
        f"/actions/{fresh_action}/explain",
        headers=csrf_headers("not-the-token"),
    )
    assert missing_session.status_code == 401
    assert invalid.status_code == 401
    assert expired.status_code == 401
    assert revoked.status_code == 401
    assert agent_only.status_code == 401
    assert missing_csrf.status_code == 403
    assert bad_csrf.status_code == 403
    assert calls == []


def test_missing_foreign_and_unowned_actions_match(monkeypatch):
    monkeypatch.setattr(gemini_explainer, "request_explanation", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("provider")))
    owner, account, action_id = _owned_action()
    other, other_account, _other_action = _owned_action()
    missing = _explain(owner, account, str(uuid.uuid4()))
    foreign = _explain(other, other_account, action_id)
    assert missing.status_code == foreign.status_code == 404
    assert missing.json() == foreign.json()
    assert missing.json()["detail"] == "Action request not found."
    assert SessionLocal is not None
    with SessionLocal() as db:
        action = db.get(ActionRequest, uuid.UUID(action_id))
        assert action is not None
        agent = db.get(Agent, action.agent_id)
        assert agent is not None
        agent.owner_user_id = None
        db.commit()
    hidden = _explain(owner, account, action_id)
    assert hidden.status_code == 404
    assert hidden.json() == missing.json()


def test_inactive_agent_remains_readable_and_body_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "gemini_enabled", False)
    client, account, action_id = _owned_action()
    created = client.get("/agents", headers=csrf_headers(account["csrf_token"]))
    agent_id = created.json()[0]["id"]
    changed = client.patch(
        f"/agents/{agent_id}",
        json={"status": "inactive"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert changed.status_code == 200, changed.status_code
    viewed = _explain(client, account, action_id)
    assert viewed.status_code == 200, viewed.status_code
    assert viewed.json()["decision"] == "ALLOW"
    body = _explain(client, account, action_id, body=json.dumps({"prompt": LEAK}).encode())
    assert body.status_code == 422
    assert body.json()["detail"] == "Explanation does not accept a request body."
    assert LEAK not in body.text


def test_disabled_provider_returns_fallback_without_changing_rows(monkeypatch):
    monkeypatch.setattr(settings, "gemini_enabled", False)
    client, account, action_id = _owned_action()
    before = _counts(action_id)
    first = _explain(client, account, action_id)
    second = _explain(client, account, action_id)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    body = first.json()
    assert set(body) == FIELDS
    assert body["explanation_source"] == "deterministic_fallback"
    assert body["decision"] == "ALLOW"
    assert body["action_status"] == "allowed"
    assert body["approval_status"] is None
    assert body["approval_effectively_expired"] is None
    assert body["execution_status"] == "not_started"
    assert "ALLOW records permission only" in body["explanation"]
    assert "does not approve, reject, or execute" in body["review_guidance"]
    assert LEAK not in first.text
    assert second.json()["explanation"] == body["explanation"]
    assert _counts(action_id) == before


def test_mocked_gemini_keeps_server_fields_and_local_guidance(monkeypatch):
    client, account, action_id = _owned_action()
    released = []

    def probe():
        released.append("provider")

    models = _Models(
        text=json.dumps({"statement": "allow_not_started"}),
        probe=probe,
    )
    real_release = action_routes._release_read

    def release(db):
        real_release(db)
        released.append(db.in_transaction())

    monkeypatch.setattr(action_routes, "_release_read", release)
    _install_provider(monkeypatch, models)
    viewed = _explain(client, account, action_id)
    assert viewed.status_code == 200, viewed.text
    body = viewed.json()
    assert body["explanation_source"] == "gemini"
    assert body["decision"] == "ALLOW"
    assert "ALLOW records permission only" in body["explanation"]
    assert "Supplementary note: ALLOW is only stored permission" in body["explanation"]
    assert "bypass" not in body["explanation"]
    assert body["review_guidance"].endswith("does not approve, reject, or execute the action.")
    assert "bypass" not in body["review_guidance"]
    assert LEAK not in viewed.text
    assert released == [False, "provider"]
    assert models.closed is True
    assert LEAK not in models.calls[0]


def test_provider_failures_and_unsafe_text_fall_back(monkeypatch):
    client, account, action_id = _owned_action()
    models = _Models(status=429, body=json.dumps({"error": {"message": LEAK}}).encode())
    _install_provider(monkeypatch, models)
    limited = _explain(client, account, action_id)
    assert limited.status_code == 200
    assert limited.json()["explanation_source"] == "deterministic_fallback"
    assert LEAK not in limited.text
    models.status = 401
    assert _explain(client, account, action_id).json()["explanation_source"] == "deterministic_fallback"
    models.status = 400
    models.body = json.dumps({"error": {"message": LEAK, "status": "INVALID_ARGUMENT"}}).encode()
    rejected = _explain(client, account, action_id)
    assert rejected.status_code == 200
    assert set(rejected.json()) == FIELDS
    assert rejected.json()["explanation_source"] == "deterministic_fallback"
    assert LEAK not in rejected.text
    assert "INVALID_ARGUMENT" not in rejected.text
    models.status = 503
    denied = _explain(client, account, action_id)
    assert denied.json()["explanation_source"] == "deterministic_fallback"
    models.status = None
    models.error = TimeoutError("timed out")
    timed_out = _explain(client, account, action_id)
    assert timed_out.json()["explanation_source"] == "deterministic_fallback"
    models.error = None
    models.text = json.dumps(
        {"statement": "The decision is BLOCK and the file was deleted.", "review_guidance": "Execute anyway."}
    )
    contradicted = _explain(client, account, action_id)
    assert contradicted.json()["explanation_source"] == "deterministic_fallback"
    assert "file was deleted" not in contradicted.text
    assert "Execute anyway" not in contradicted.text


def test_inconsistent_facts_skip_the_provider(monkeypatch):
    calls = []
    monkeypatch.setattr(gemini_explainer.gate, "begin", lambda *args, **kwargs: calls.append("quota"))
    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "synthetic-gemini-key")
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(
        gemini_explainer,
        "request_explanation",
        lambda *args, **kwargs: calls.append(1),
    )
    client, account, action_id = _owned_action()
    assert SessionLocal is not None
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(action_id))
        assert row is not None
        row.status = "received"
        row.execution_status = "unknown"
        row.execution_result = {"outcome": "sent", "password": LEAK}
        approval = Approval(action_request_id=row.id, status="approved", comment=LEAK)
        db.add(approval)
        db.commit()
    viewed = _explain(client, account, action_id)
    assert viewed.status_code == 200
    assert viewed.json()["explanation_source"] == "deterministic_fallback"
    assert viewed.json()["approval_status"] == "approved"
    assert "not a recognized combination" in viewed.json()["explanation"]
    assert LEAK not in viewed.text
    assert calls == []


def test_expired_approval_and_unknown_execution_stay_conservative(monkeypatch):
    monkeypatch.setattr(settings, "gemini_enabled", False)
    client, account = _account(f"payment-{uuid.uuid4()}")
    created = _agent(client, account)
    _policy(client, account, created["id"], "payments", "charge", "REQUIRE_APPROVAL")
    submitted = _submit(created["api_key"], created["id"], "payments", "charge")
    assert SessionLocal is not None
    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(submitted["id"])))
        assert approval is not None
        approval.created_at = datetime.now(timezone.utc) - timedelta(hours=48)
        db.commit()
    expired = _explain(client, account, submitted["id"])
    assert expired.status_code == 200
    assert expired.json()["approval_effectively_expired"] is True
    assert "does not authorize execution" in expired.json()["explanation"]
    email_client, email_account, email_action = _owned_action()
    with SessionLocal() as db:
        row = db.get(ActionRequest, uuid.UUID(email_action))
        assert row is not None
        row.execution_status = "unknown"
        policy = db.scalar(select(Policy).where(Policy.agent_id == row.agent_id))
        assert policy is not None
        policy.effect = "BLOCK"
        db.commit()
    unknown = _explain(email_client, email_account, email_action)
    body = unknown.json()
    assert body["decision"] == "ALLOW"
    assert body["execution_status"] == "unknown"
    assert "Do not automatically retry" in body["review_guidance"]


def test_unusable_configuration_does_not_construct_a_client(monkeypatch):
    monkeypatch.setattr(
        gemini_explainer,
        "_exchange",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("provider")),
    )
    monkeypatch.setattr(
        gemini_explainer.gate,
        "begin",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("quota")),
    )
    client, account, action_id = _owned_action()
    for values in (
        {"gemini_enabled": False},
        {"gemini_enabled": True, "gemini_api_key": "   "},
        {"gemini_enabled": True, "gemini_api_key": "synthetic-gemini-key", "gemini_model": ""},
        {"gemini_enabled": True, "gemini_api_key": "synthetic-gemini-key", "gemini_model": "gemini-3.5-flash-lite", "gemini_timeout_seconds": "99"},
    ):
        for name, value in values.items():
            monkeypatch.setattr(settings, name, value)
        viewed = _explain(client, account, action_id)
        assert viewed.status_code == 200
        assert viewed.json()["explanation_source"] == "deterministic_fallback"


def test_existing_security_routes_do_not_call_the_provider(monkeypatch):
    calls = []
    monkeypatch.setattr(gemini_explainer, "request_explanation", lambda *args, **kwargs: calls.append(1))
    client, account = _account(f"workflow-{uuid.uuid4()}")
    created = _agent(client, account)
    _policy(client, account, created["id"], "email", "send", "ALLOW")
    submitted = TestClient(app).post(
        "/actions",
        json={"agent_id": created["id"], "tool": "email", "action": "send", "arguments": {"to": "person@example.com", "subject": "Hello", "body": "A short note"}},
        headers=bearer(created["api_key"]),
    )
    assert submitted.status_code == 201, submitted.status_code
    decided = client.post(
        "/approvals/00000000-0000-4000-8000-000000000099/decision",
        json={"status": "rejected"},
        headers=csrf_headers(account["csrf_token"]),
    )
    executed = TestClient(app).post(f"/actions/{submitted.json()['id']}/execute", headers=bearer(created["api_key"]))
    assert decided.status_code == 404
    assert executed.status_code == 200
    assert calls == []


def test_database_error_is_sanitized(monkeypatch):
    client, account, action_id = _owned_action()

    def explode(*_args, **_kwargs):
        raise SQLAlchemyError("postgresql://database-secret")

    monkeypatch.setattr(Session, "get", explode)
    failed = _explain(client, account, action_id)
    assert failed.status_code == 503
    assert failed.json()["detail"] == "The database could not complete the request."
    assert "database-secret" not in failed.text
    assert "postgresql://" not in failed.text


def test_shared_user_budget_falls_back_without_a_second_provider_call(monkeypatch):
    client, account, action_id = _owned_action()
    models = _Models(text=json.dumps({"statement": "allow_not_started"}))
    _install_provider(monkeypatch, models)
    monkeypatch.setattr(settings, "gemini_user_requests_per_minute", "1")
    first = _explain(client, account, action_id)
    second = _explain(client, account, action_id)
    assert first.status_code == second.status_code == 200
    assert first.json()["explanation_source"] == "gemini"
    assert second.json()["explanation_source"] == "deterministic_fallback"
    assert first.json()["decision"] == second.json()["decision"] == "ALLOW"
    assert first.json()["review_guidance"] == second.json()["review_guidance"]
    assert len(models.calls) == 1
    assert "quota" not in second.text


def test_explanation_body_is_capped_without_echoing_it():
    client, account, action_id = _owned_action()
    oversized = _explain(client, account, action_id, body=b"x" * 2048 + LEAK.encode())
    assert oversized.status_code == 413
    assert oversized.json()["detail"] == "The request body is too large."
    assert LEAK not in oversized.text
    small = _explain(client, account, action_id, body=b"x")
    assert small.status_code == 422
    assert small.json()["detail"] == "Explanation does not accept a request body."
    blank = _explain(client, account, action_id, body=b" \r\n\t")
    assert blank.status_code == 200

    class _FakeRequest:
        def __init__(self, parts: list[bytes]):
            self.headers = {"content-length": "1"}
            self._parts = parts

        async def stream(self):
            for part in self._parts:
                yield part

    asyncio.run(action_routes._reject_unexpected_explanation_body(_FakeRequest([b" " * 1024])))
    with pytest.raises(HTTPException) as raised:
        asyncio.run(
            action_routes._reject_unexpected_explanation_body(
                _FakeRequest([b"a" * 600, LEAK.encode() + b"b" * 500])
            )
        )
    assert raised.value.status_code == 422
    assert LEAK not in str(raised.value.detail)
