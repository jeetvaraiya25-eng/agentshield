"""One SDK workflow against the local PostgreSQL test database.

Run this file by itself. It refuses every database except the local test database.
"""

import importlib.util
import os
import uuid
from pathlib import Path
from urllib.parse import urlparse

import pytest

_RAW = os.environ.get("TEST_DATABASE_URL", "").strip()
if not _RAW:
    pytest.skip("Set TEST_DATABASE_URL to the local agentshield_test database.", allow_module_level=True)

_PARSED = urlparse(_RAW)
if (
    _PARSED.scheme not in {"postgresql+psycopg", "postgresql"}
    or _PARSED.hostname not in {"localhost", "127.0.0.1"}
    or _PARSED.port != 5433
    or _PARSED.path.lstrip("/").split("/", 1)[0] != "agentshield_test"
    or _PARSED.username != "agentshield"
):
    pytest.fail("Refusing SDK PostgreSQL test: the URL is not the local test database.", pytrace=False)

os.environ["DATABASE_URL"] = (
    _RAW if _RAW.startswith("postgresql+psycopg") else "postgresql+psycopg://" + _RAW.removeprefix("postgresql://")
)
os.environ["API_KEY_PEPPER"] = "pg-integration-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"

import httpx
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

_SPEC = importlib.util.spec_from_file_location("app_transport", Path(__file__).with_name("app_transport.py"))
assert _SPEC is not None and _SPEC.loader is not None
_transport_module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_transport_module)
SyncAppTransport = _transport_module.SyncAppTransport

_TABLES = (User, Agent, Policy, ActionRequest, Approval, AuditLog, AgentCredential, UserSession, BenchmarkResult)
_USER_IDS: list[uuid.UUID] = []


def _counts() -> dict[str, int]:
    assert SessionLocal is not None
    with SessionLocal() as db:
        identity = db.execute(text("SELECT current_database(), current_user")).one()
        if tuple(identity) != ("agentshield_test", "agentshield"):
            raise RuntimeError("Refusing to continue because the connection is not the local test database.")
        return {model.__tablename__: int(db.scalar(select(func.count()).select_from(model)) or 0) for model in _TABLES}


def _cleanup(user_ids: list[uuid.UUID]) -> None:
    if not user_ids or SessionLocal is None:
        return
    with SessionLocal() as db:
        identity = db.execute(text("SELECT current_database(), current_user")).one()
        if tuple(identity) != ("agentshield_test", "agentshield"):
            db.rollback()
            raise RuntimeError("Refusing cleanup because the connection is not the local test database.")
        agent_ids = list(db.scalars(select(Agent.id).where(Agent.owner_user_id.in_(user_ids))).all())
        if agent_ids:
            request_ids = list(db.scalars(select(ActionRequest.id).where(ActionRequest.agent_id.in_(agent_ids))).all())
            if request_ids:
                db.execute(delete(Approval).where(Approval.action_request_id.in_(request_ids)))
                db.execute(delete(AuditLog).where(AuditLog.action_request_id.in_(request_ids)))
            db.execute(delete(AuditLog).where(AuditLog.agent_id.in_(agent_ids)))
            db.execute(delete(ActionRequest).where(ActionRequest.agent_id.in_(agent_ids)))
            db.execute(delete(Policy).where(Policy.agent_id.in_(agent_ids)))
            db.execute(delete(AgentCredential).where(AgentCredential.agent_id.in_(agent_ids)))
            db.execute(delete(Agent).where(Agent.id.in_(agent_ids)))
        db.execute(delete(UserSession).where(UserSession.user_id.in_(user_ids)))
        db.execute(delete(User).where(User.id.in_(user_ids)))
        db.commit()


def test_sdk_allow_against_local_postgresql():
    from agentshield import AgentShield, Execution

    if engine is None or engine.url.host not in {"localhost", "127.0.0.1"} or engine.url.database != "agentshield_test":
        pytest.fail("The application engine is not the local test database.", pytrace=False)
    before = _counts()
    if any(before.values()):
        pytest.fail(f"Refusing to run because agentshield_test already has rows: {before}", pytrace=False)
    human = httpx.Client(transport=SyncAppTransport(app), base_url="http://127.0.0.1:8000")
    sdk = None
    try:
        registered = human.post(
            "/auth/register",
            json={"email": f"sdk-pg-{uuid.uuid4()}@example.com", "name": "SDK Postgres", "password": "correct-horse-1"},
        )
        assert registered.status_code == 201, registered.status_code
        body = registered.json()
        _USER_IDS.append(uuid.UUID(body["user"]["id"]))
        headers = {"X-CSRF-Token": body["csrf_token"]}
        created = human.post("/agents", json={"name": "sdk-pg"}, headers=headers)
        assert created.status_code == 201, created.status_code
        agent = created.json()
        policy = human.post(
            "/policies",
            json={"agent_id": agent["id"], "name": "allow-email", "tool": "email", "action": "send", "effect": "ALLOW", "priority": 10},
            headers=headers,
        )
        assert policy.status_code == 201, policy.status_code
        sdk = AgentShield(agent["api_key"], "http://127.0.0.1:8000", agent_id=agent["id"], _transport=SyncAppTransport(app))
        finished = sdk.run("email", "send", {"to": "person@example.com", "subject": "Hello", "body": "A short note"})
        assert isinstance(finished, Execution)
        assert finished.result.outcome == "sent"
        with SessionLocal() as db:
            row = db.get(ActionRequest, finished.action_request_id)
        assert row is not None and row.execution_status == "succeeded"
    finally:
        if sdk is not None:
            sdk.close()
        human.close()
        _cleanup(_USER_IDS)
        assert _counts() == {model.__tablename__: 0 for model in _TABLES}
