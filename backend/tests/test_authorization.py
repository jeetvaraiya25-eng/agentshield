"""Ownership, origin, session, and interceptor hardening tests."""

import os
import tempfile
import uuid
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "authorization.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"

import pytest
from fastapi import HTTPException, Response
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select

from app.config import Settings, settings
from app.database import models  # noqa: F401
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Approval, AuditLog, User, UserSession
from app.main import app
from app.schemas.actions import ActionRequestCreate
from app.security.dependencies import attach_auth_cookies
from app.security.interceptor import intercept_action
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)

PASSWORD = "correct-horse-1"


def _count(agent_id: str) -> tuple[int, int, int]:
    agent_uuid = uuid.UUID(agent_id)
    with SessionLocal() as db:
        actions = db.scalar(
            select(func.count()).select_from(ActionRequest).where(ActionRequest.agent_id == agent_uuid)
        )
        audits = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.agent_id == agent_uuid))
        approvals = db.scalar(
            select(func.count())
            .select_from(Approval)
            .join(ActionRequest)
            .where(ActionRequest.agent_id == agent_uuid)
        )
    return int(actions or 0), int(audits or 0), int(approvals or 0)


def _register(client: TestClient, name: str) -> dict[str, str]:
    return register_user(client, name, password=PASSWORD)


def test_owner_can_manage_an_agent_and_another_user_cannot():
    owner = TestClient(app)
    other = TestClient(app)
    owner_account = _register(owner, "Owner")
    _register(other, "Intruder")
    created = owner.post(
        "/agents",
        json={"name": "owned-agent"},
        headers=csrf_headers(owner_account["csrf_token"]),
    )
    assert created.status_code == 201, created.text
    agent = created.json()
    agent_id = agent["id"]
    key_id = agent["api_key"].removeprefix("ash_agent_").split(".", 1)[0]
    secret = agent["api_key"].split(".", 1)[1]
    assert agent["key_hint"] == key_id[:4]

    assert owner.get(f"/agents/{agent_id}").status_code == 200
    assert agent_id in {row["id"] for row in owner.get("/agents").json()}
    assert other.get(f"/agents/{agent_id}").status_code == 404
    assert agent_id not in {row["id"] for row in other.get("/agents").json()}
    assert other.patch(
        f"/agents/{agent_id}",
        json={"status": "inactive"},
        headers=csrf_headers(_register(other, "Intruder Two")["csrf_token"]),
    ).status_code == 404

    other_account = _register(other, "Intruder Three")
    assert other.get(f"/agents/{agent_id}/credentials").status_code == 404
    assert other.post(
        f"/agents/{agent_id}/credentials",
        headers=csrf_headers(other_account["csrf_token"]),
    ).status_code == 404
    assert other.post(
        f"/agents/{agent_id}/credentials/{agent['credential_id']}/revoke",
        headers=csrf_headers(other_account["csrf_token"]),
    ).status_code == 404
    listed = owner.get(f"/agents/{agent_id}/credentials")
    assert listed.status_code == 200, listed.text
    assert secret not in listed.text
    assert agent["api_key"] not in listed.text
    assert listed.json()[0]["key_hint"] == key_id[:4]

    policy = owner.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": "hold-email",
            "tool": "email",
            "action": "send",
            "effect": "REQUIRE_APPROVAL",
        },
        headers=csrf_headers(owner_account["csrf_token"]),
    )
    assert policy.status_code == 201, policy.text
    policy_id = policy.json()["id"]
    assert other.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": "stolen",
            "tool": "email",
            "action": "send",
            "effect": "ALLOW",
        },
        headers=csrf_headers(other_account["csrf_token"]),
    ).status_code == 404
    assert other.get(f"/policies/{agent_id}").status_code == 404
    assert other.patch(
        f"/policies/{policy_id}",
        json={"enabled": False},
        headers=csrf_headers(other_account["csrf_token"]),
    ).status_code == 404
    assert other.delete(
        f"/policies/{policy_id}",
        headers=csrf_headers(other_account["csrf_token"]),
    ).status_code == 404
    assert owner.get(f"/policies/{agent_id}").status_code == 200

    submitted = TestClient(app).post(
        "/actions",
        json={"agent_id": agent_id, "tool": "email", "action": "send", "resource": "inbox"},
        headers=bearer(agent["api_key"]),
    )
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    assert owner.get(f"/actions/{action_id}").status_code == 200
    assert owner.get(f"/actions/agent/{agent_id}").status_code == 200
    assert other.get(f"/actions/{action_id}").status_code == 404
    assert other.get(f"/actions/agent/{agent_id}").status_code == 404

    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(action_id)))
    assert approval is not None
    approval_id = str(approval.id)
    assert other.get(f"/approvals/{approval_id}").status_code == 404
    assert approval_id not in {row["id"] for row in other.get("/approvals").json()}
    refused = other.post(
        f"/approvals/{approval_id}/decision",
        json={"status": "rejected", "reviewer": "Intruder"},
        headers=csrf_headers(other_account["csrf_token"]),
    )
    assert refused.status_code == 404
    with SessionLocal() as db:
        saved = db.get(Approval, approval.id)
    assert saved is not None
    assert saved.status == "pending"
    assert saved.reviewer_user_id is None

    decided = owner.post(
        f"/approvals/{approval_id}/decision",
        json={"status": "approved", "reviewer": "Eve"},
        headers=csrf_headers(owner_account["csrf_token"]),
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["reviewer"] == "Owner"
    assert decided.json()["reviewer_user_id"] == owner_account["user_id"]
    with SessionLocal() as db:
        log = db.scalar(
            select(AuditLog).where(
                AuditLog.action_request_id == uuid.UUID(action_id),
                AuditLog.event_type == "approval_decided",
            )
        )
    assert log is not None
    assert log.detail["reviewer_user_id"] == owner_account["user_id"]


def test_origin_is_checked_before_a_session_is_created():
    allowed = settings.cors_origin_list[0]
    email = f"origin-{uuid.uuid4()}@example.com"
    body = {"email": email, "name": "Origin User", "password": PASSWORD}

    rejected = TestClient(app).post("/auth/register", json=body, headers={"Origin": "https://evil.example"})
    assert rejected.status_code == 403
    assert "agentshield_session" not in rejected.headers.get("set-cookie", "")
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.email == email)) is None

    absent = TestClient(app).post("/auth/register", json=body)
    assert absent.status_code == 201, absent.text
    assert absent.cookies.get("agentshield_session")

    fresh = TestClient(app)
    fresh.cookies.clear()
    bad_login = fresh.post(
        "/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert bad_login.status_code == 403
    assert bad_login.cookies.get("agentshield_session") is None
    with SessionLocal() as db:
        sessions = db.scalar(
            select(func.count())
            .select_from(UserSession)
            .join(User)
            .where(User.email == email, UserSession.revoked_at.is_(None))
        )
    assert sessions == 1

    allowed_login = TestClient(app).post(
        "/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"Origin": allowed},
    )
    assert allowed_login.status_code == 200, allowed_login.text
    assert allowed_login.cookies.get("agentshield_session")


def test_login_replaces_only_that_users_sessions():
    first_client = TestClient(app)
    account = _register(first_client, "Session Owner")
    first_cookie = first_client.cookies.get("agentshield_session")
    assert first_cookie is not None

    other = TestClient(app)
    other_account = _register(other, "Unaffected User")
    other_cookie = other.cookies.get("agentshield_session")

    second_client = TestClient(app)
    logged_in = second_client.post(
        "/auth/login",
        json={"email": account["email"], "password": account["password"]},
    )
    assert logged_in.status_code == 200, logged_in.text
    second_cookie = second_client.cookies.get("agentshield_session")
    assert second_cookie and second_cookie != first_cookie
    assert second_client.get("/agents").status_code == 200

    stale = TestClient(app)
    stale.cookies.set("agentshield_session", first_cookie)
    assert stale.get("/agents").status_code == 401

    untouched = TestClient(app)
    untouched.cookies.set("agentshield_session", other_cookie)
    assert untouched.get("/agents").status_code == 200
    assert other_account["name"] == "Unaffected User"


def test_samesite_none_requires_secure_cookies(monkeypatch, tmp_path):
    with pytest.raises(ValidationError):
        Settings(cookie_samesite="none", environment="development")
    monkeypatch.delenv("REQUEST_LIMIT_PROFILE", raising=False)
    certificate = tmp_path / "prod-ca.crt"
    certificate.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")
    monkeypatch.setenv("PGSSLROOTCERT", str(certificate))
    configured = Settings(
        cookie_samesite="none",
        environment="production",
        api_key_pepper="p" * 40,
        database_url="postgresql+psycopg://app:fictional@db.example.invalid:5432/postgres?sslmode=verify-full",
        cors_origins="https://app.example.invalid",
    )
    assert configured.cookie_samesite == "none"

    monkeypatch.setattr(settings, "cookie_samesite", "none")
    monkeypatch.setattr(settings, "environment", "development")
    with pytest.raises(HTTPException) as refused:
        attach_auth_cookies(Response(), "ash_user_example.secret", "csrf-token")
    assert refused.value.status_code == 503

    monkeypatch.setattr(settings, "environment", "production")
    response = Response()
    attach_auth_cookies(response, "ash_user_example.secret", "csrf-token")
    cookies = [value.lower() for value in response.headers.getlist("set-cookie")]
    session = next(value for value in cookies if "agentshield_session=" in value)
    assert "samesite=none" in session
    assert "secure" in session


def test_interceptor_rejects_an_inactive_agent_before_writing():
    owner = TestClient(app)
    account = _register(owner, "Inactive Owner")
    created = owner.post("/agents", json={"name": "sleepy"}, headers=csrf_headers(account["csrf_token"]))
    assert created.status_code == 201, created.text
    agent_id = created.json()["id"]
    changed = owner.patch(
        f"/agents/{agent_id}",
        json={"status": "inactive"},
        headers=csrf_headers(account["csrf_token"]),
    )
    assert changed.status_code == 200, changed.text
    before = _count(agent_id)
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as refused:
            intercept_action(
                db,
                ActionRequestCreate(agent_id=uuid.UUID(agent_id), tool="email", action="send"),
            )
    assert refused.value.status_code == 403
    assert _count(agent_id) == before == (0, 0, 0)
