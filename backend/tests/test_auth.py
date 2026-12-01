"""API tests for agent API keys and human cookie sessions."""

import hashlib
import hmac
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "auth.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"

from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import settings
from app.database import models  # noqa: F401
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, AgentCredential, Approval, AuditLog, User, UserSession
from app.main import app
from app.security.dependencies import attach_auth_cookies
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)

client = TestClient(app)
_PEPPER = b"test-pepper-not-a-secret"


def _cookies(response) -> list[str]:
    return [value for key, value in response.headers.multi_items() if key.lower() == "set-cookie"]


def _secret(api_key: str) -> str:
    return api_key.removeprefix("ash_agent_").split(".", 1)[1]


def _count(model, agent_id: str) -> int:
    with SessionLocal() as db:
        column = ActionRequest.agent_id if model is not Approval else None
        if model is Approval:
            count = db.scalar(
                select(func.count())
                .select_from(Approval)
                .join(ActionRequest)
                .where(ActionRequest.agent_id == uuid.UUID(agent_id))
            )
        elif model is AuditLog:
            count = db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.agent_id == uuid.UUID(agent_id))
            )
        else:
            count = db.scalar(
                select(func.count()).select_from(model).where(column == uuid.UUID(agent_id))
            )
    return int(count or 0)


def _setup(name: str = "Ada Lovelace") -> tuple[dict[str, str], dict]:
    account = register_user(client, name)
    response = client.post(
        "/agents",
        json={"name": f"agent-{uuid.uuid4()}"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 201, response.text
    return account, response.json()


def test_health_is_public():
    fresh = TestClient(app)
    response = fresh.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_registration_hashes_the_password_and_sets_session_cookies():
    email = f"ada-{uuid.uuid4()}@example.com"
    response = client.post(
        "/auth/register",
        json={"email": email, "name": "Ada Lovelace", "password": "correct-horse-1"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user"]["email"] == email
    assert body["user"]["name"] == "Ada Lovelace"
    assert "password" not in body["user"]
    assert "correct-horse-1" not in response.text
    assert not body["csrf_token"].startswith("ash_user_")
    cookies = _cookies(response)
    session = next(value for value in cookies if value.startswith("agentshield_session="))
    csrf = next(value for value in cookies if value.startswith("agentshield_csrf="))
    assert "httponly" in session.lower()
    assert "samesite=lax" in session.lower()
    assert "secure" not in session.lower()
    assert "httponly" not in csrf.lower()
    session_token = client.cookies.get("agentshield_session")
    assert session_token is not None
    assert session_token.split(".", 1)[1] not in response.text
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    assert user.password_hash.startswith("$argon2")
    assert "correct-horse-1" not in user.password_hash


def test_production_cookies_are_secure(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    response = Response()
    attach_auth_cookies(response, "ash_user_example.secret", "csrf-token")
    cookies = [value.lower() for value in response.headers.getlist("set-cookie")]
    session = next(value for value in cookies if "agentshield_session=" in value)
    csrf = next(value for value in cookies if "agentshield_csrf=" in value)
    assert "secure" in session
    assert "httponly" in session
    assert "samesite=lax" in session
    assert "secure" in csrf
    assert "httponly" not in csrf


def test_login_logout_and_expired_session():
    account = register_user(client, "Grace Hopper")
    client.cookies.clear()
    logged_out = client.get("/agents")
    assert logged_out.status_code == 401
    login = client.post(
        "/auth/login",
        json={"email": account["email"], "password": account["password"]},
    )
    assert login.status_code == 200, login.text
    assert login.json()["user"]["name"] == "Grace Hopper"
    assert client.get("/agents").status_code == 200
    csrf_token = login.json()["csrf_token"]
    wrong = client.post(
        "/auth/login",
        json={"email": account["email"], "password": "wrong-password"},
    )
    assert wrong.status_code == 401
    token = client.cookies.get("agentshield_session")
    assert token is not None
    session_id = uuid.UUID(token.removeprefix("ash_user_").split(".", 1)[0])
    with SessionLocal() as db:
        row = db.get(UserSession, session_id)
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert client.get("/agents").status_code == 401
    with SessionLocal() as db:
        row = db.get(UserSession, session_id)
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.commit()
    assert client.get("/agents").status_code == 200
    old_cookie = client.cookies.get("agentshield_session")
    logout = client.post("/auth/logout", headers=csrf_headers(csrf_token))
    assert logout.status_code == 204
    fresh = TestClient(app)
    fresh.cookies.set("agentshield_session", old_cookie)
    assert fresh.get("/agents").status_code == 401
    malformed = TestClient(app)
    malformed.cookies.set("agentshield_session", "not-a-session")
    assert malformed.get("/agents").status_code == 401


def test_agent_key_is_returned_once_and_only_its_hash_is_stored():
    _account, agent = _setup()
    api_key = agent["api_key"]
    secret = _secret(api_key)
    assert api_key.startswith("ash_agent_")
    listed = client.get(f"/agents/{agent['id']}")
    assert listed.status_code == 200, listed.text
    assert api_key not in listed.text
    assert secret not in listed.text
    credentials = client.get(f"/agents/{agent['id']}/credentials")
    assert credentials.status_code == 200, credentials.text
    assert api_key not in credentials.text
    assert secret not in credentials.text
    assert "secret_hash" not in credentials.text
    with SessionLocal() as db:
        row = db.get(AgentCredential, uuid.UUID(agent["credential_id"]))
    assert row is not None
    assert row.secret_hash == hmac.new(_PEPPER, secret.encode(), hashlib.sha256).hexdigest()
    assert secret not in row.secret_hash
    assert api_key not in row.secret_hash


def test_key_authentication_rotation_and_revocation():
    account, agent = _setup()
    first = agent["api_key"]
    policy = client.post(
        "/policies",
        json={
            "agent_id": agent["id"],
            "name": "allow-email",
            "tool": "email",
            "action": "send",
            "effect": "ALLOW",
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    assert policy.status_code == 201, policy.text
    body = {"agent_id": agent["id"], "tool": "email", "action": "send"}
    assert client.post("/actions", json=body, headers=bearer(first)).status_code == 201
    rotated = client.post(
        f"/agents/{agent['id']}/credentials",
        headers=csrf_headers(account["csrf_token"]),
    )
    assert rotated.status_code == 201, rotated.text
    second = rotated.json()["api_key"]
    assert second != first
    assert client.post("/actions", json=body, headers=bearer(first)).status_code == 201
    assert client.post("/actions", json=body, headers=bearer(second)).status_code == 201
    listed = client.get(f"/agents/{agent['id']}/credentials")
    assert first not in listed.text
    assert second not in listed.text
    revoke = client.post(
        f"/agents/{agent['id']}/credentials/{agent['credential_id']}/revoke",
        headers=csrf_headers(account["csrf_token"]),
    )
    assert revoke.status_code == 200, revoke.text
    assert revoke.json()["status"] == "revoked"
    assert revoke.json()["revoked_at"] is not None
    assert client.post("/actions", json=body, headers=bearer(first)).status_code == 401
    assert client.post("/actions", json=body, headers=bearer(second)).status_code == 201


def test_missing_malformed_and_wrong_keys_are_rejected():
    _account, agent = _setup()
    body = {"agent_id": agent["id"], "tool": "email", "action": "send"}
    assert client.post("/actions", json=body).status_code == 401
    assert client.post("/actions", json=body, headers=bearer("not-a-key")).status_code == 401
    assert client.post("/actions", json=body, headers=bearer("ash_agent_zzzz.secret")).status_code == 401
    wrong = agent["api_key"][:-1] + ("a" if agent["api_key"][-1] != "a" else "b")
    assert client.post("/actions", json=body, headers=bearer(wrong)).status_code == 401
    unknown = "ash_agent_" + "ab" * 8 + ".abcdefghijklmnopqrstuvwxyz"
    assert client.post("/actions", json=body, headers=bearer(unknown)).status_code == 401


def test_credential_types_cannot_be_swapped():
    account, agent = _setup()
    fresh = TestClient(app)
    denied = fresh.post(
        "/policies",
        json={
            "agent_id": agent["id"],
            "name": "blocked",
            "tool": "email",
            "action": "send",
            "effect": "BLOCK",
        },
        headers=bearer(agent["api_key"]),
    )
    assert denied.status_code == 401
    session = client.cookies.get("agentshield_session")
    assert session is not None
    before = _count(ActionRequest, agent["id"])
    swapped = fresh.post(
        "/actions",
        json={"agent_id": agent["id"], "tool": "email", "action": "send"},
        headers=bearer(session),
    )
    assert swapped.status_code == 401
    assert _count(ActionRequest, agent["id"]) == before
    cookie_only = client.post(
        "/actions",
        json={"agent_id": agent["id"], "tool": "email", "action": "send"},
    )
    assert cookie_only.status_code == 401
    assert _count(ActionRequest, agent["id"]) == before
    assert account["name"] == "Ada Lovelace"


def test_inactive_agent_and_mismatched_id_write_nothing():
    account, agent = _setup()
    other = client.post(
        "/agents",
        json={"name": "other"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert other.status_code == 201, other.text
    other_body = other.json()
    before = _count(ActionRequest, agent["id"])
    mismatch = client.post(
        "/actions",
        json={"agent_id": other_body["id"], "tool": "email", "action": "send"},
        headers=bearer(agent["api_key"]),
    )
    assert mismatch.status_code == 403
    assert _count(ActionRequest, agent["id"]) == before
    assert _count(ActionRequest, other_body["id"]) == 0
    assert _count(AuditLog, agent["id"]) == 0
    assert _count(Approval, agent["id"]) == 0
    changed = client.patch(
        f"/agents/{agent['id']}",
        json={"status": "inactive"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert changed.status_code == 200, changed.text
    rejected = client.post(
        "/actions",
        json={"agent_id": agent["id"], "tool": "email", "action": "send"},
        headers=bearer(agent["api_key"]),
    )
    assert rejected.status_code == 403
    assert _count(ActionRequest, agent["id"]) == before
    assert _count(AuditLog, agent["id"]) == 0
    assert _count(Approval, agent["id"]) == 0


def test_reviewer_comes_from_the_authenticated_user():
    account, agent = _setup("Grace Hopper")
    policy = client.post(
        "/policies",
        json={
            "agent_id": agent["id"],
            "name": "hold",
            "tool": "email",
            "action": "send",
            "effect": "REQUIRE_APPROVAL",
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    assert policy.status_code == 201, policy.text
    created = client.post(
        "/actions",
        json={"agent_id": agent["id"], "tool": "email", "action": "send", "resource": "inbox"},
        headers=bearer(agent["api_key"]),
    )
    assert created.status_code == 201, created.text
    action_id = created.json()["id"]
    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id)))
    assert approval is not None
    response = client.post(
        f"/approvals/{approval.id}/decision",
        json={"status": "approved", "reviewer": "Eve", "comment": "Send it"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 200, response.text
    assert response.json()["reviewer"] == "Grace Hopper"
    action = client.get(f"/actions/{action_id}").json()
    assert action["decision"] == "REQUIRE_APPROVAL"
    assert action["status"] == "approved"
    assert action["status"] != "executed"
    with SessionLocal() as db:
        log = db.scalar(
            select(AuditLog).where(
                AuditLog.action_request_id == uuid.UUID(action_id),
                AuditLog.event_type == "approval_decided",
            )
        )
    assert log is not None
    assert log.detail["reviewer"] == "Grace Hopper"
    assert agent["api_key"] not in str(log.detail)


def test_csrf_token_is_required_for_cookie_changes():
    account = register_user(client, "CSRF Reviewer")
    missing = client.post("/agents", json={"name": "no-csrf"})
    assert missing.status_code == 403
    wrong = client.post("/agents", json={"name": "bad-csrf"}, headers={"X-CSRF-Token": "not-the-token"})
    assert wrong.status_code == 403
    saved = client.cookies.get("agentshield_csrf")
    assert saved is not None
    client.cookies.delete("agentshield_csrf")
    without_cookie = client.post(
        "/agents",
        json={"name": "header-only"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert without_cookie.status_code == 403
    client.cookies.set("agentshield_csrf", saved)
    created = client.post("/agents", json={"name": "with-csrf"}, headers=csrf_headers(account["csrf_token"]))
    assert created.status_code == 201, created.text


def test_missing_pepper_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "api_key_pepper", " ")
    response = client.post(
        "/auth/register",
        json={"email": f"pepper-{uuid.uuid4()}@example.com", "name": "Pepper", "password": "correct-horse-1"},
    )
    assert response.status_code == 503
    assert "test-pepper" not in response.text
    anonymous = TestClient(app)
    assert anonymous.get("/agents").status_code == 401
    presented = anonymous.post(
        "/actions",
        json={"agent_id": str(uuid.uuid4()), "tool": "email", "action": "send"},
        headers={"Authorization": "Bearer ash_agent_" + ("ab" * 8) + ".abcdefghijklmnopqrstuvwxyz"},
    )
    assert presented.status_code == 503
