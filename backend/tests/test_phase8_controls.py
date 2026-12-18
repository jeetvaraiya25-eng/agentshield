"""Phase 8 checks for revision binding and authorization readiness."""

import os
import tempfile
import uuid
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "phase8-controls.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["GEMINI_ENABLED"] = "false"

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.database import models  # noqa: F401
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Policy
from app.main import app
from app.security.policy_limit import install_sqlite_policy_limit
from app.security.schema_readiness import clear_schema_readiness_cache, schema_ready
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None
Base.metadata.create_all(engine)
client = TestClient(app)
_OPERATOR = None
_KEYS = {}


def _headers():
    global _OPERATOR
    if _OPERATOR is None:
        _OPERATOR = register_user(client, "Phase Eight Operator")
    return csrf_headers(_OPERATOR["csrf_token"])


def _agent(name: str) -> str:
    response = client.post("/agents", json={"name": name}, headers=_headers())
    assert response.status_code == 201, response.text
    body = response.json()
    _KEYS[body["id"]] = body["api_key"]
    return body["id"]


def _policy(agent_id: str) -> dict:
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": f"block-{uuid.uuid4().hex[:6]}",
            "tool": "payments",
            "action": "charge",
            "effect": "BLOCK",
            "semantics_version": 2,
            "conditions": [{"field": "amount", "operator": "gt", "value": 10}],
        },
        headers=_headers(),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _saved(policy_id: str) -> Policy:
    with SessionLocal() as db:
        return db.get(Policy, uuid.UUID(policy_id))


def test_health_stays_up_when_the_authorization_schema_is_removed():
    clear_schema_readiness_cache()
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER IF EXISTS policies_limit_insert")
    try:
        clear_schema_readiness_cache()
        assert client.get("/health").status_code == 200
        assert client.get("/health").json()["status"] == "ok"
        ready = client.get("/ready")
        assert ready.status_code == 503
        assert ready.json()["detail"] == "The database could not complete the request."
        assert "policies_limit" not in ready.text
        agent_id = _agent("schema-gap")
        before = _action_count()
        submitted = client.post(
            "/actions",
            json={
                "agent_id": agent_id,
                "tool": "payments",
                "action": "charge",
                "arguments": {"amount": 20, "currency": "USD"},
            },
            headers=bearer(_KEYS[agent_id]),
        )
        assert submitted.status_code == 503, submitted.text
        assert submitted.json()["detail"] == "The database could not complete the request."
        assert _action_count() == before
    finally:
        with engine.begin() as connection:
            install_sqlite_policy_limit(connection)
        clear_schema_readiness_cache()


def test_missing_policy_columns_are_not_treated_as_ready(tmp_path):
    local = create_engine(f"sqlite+pysqlite:///{tmp_path / 'old.sqlite'}")
    with local.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE policies (id TEXT PRIMARY KEY, effect TEXT)")
    clear_schema_readiness_cache()
    with Session(local) as db:
        assert schema_ready(db) is False
    clear_schema_readiness_cache()


def test_a_database_error_during_the_readiness_probe_is_not_an_allow(monkeypatch):
    from sqlalchemy.exc import OperationalError

    from app.security import schema_readiness

    clear_schema_readiness_cache()

    def fail(_db):
        raise OperationalError("SELECT", {}, Exception("hidden"))

    monkeypatch.setattr(schema_readiness, "_probe", fail)
    agent_id = _agent("probe-down")
    submitted = client.post(
        "/actions",
        json={"agent_id": agent_id, "tool": "email", "action": "send", "arguments": {}},
        headers=bearer(_KEYS[agent_id]),
    )
    assert submitted.status_code == 503
    assert "hidden" not in submitted.text
    clear_schema_readiness_cache()


def test_a_successful_readiness_check_is_not_reused_after_the_trigger_is_dropped():
    clear_schema_readiness_cache()
    assert client.get("/ready").status_code == 200
    agent_id = _agent("cache-gap")
    approval = _pending_approval(agent_id)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER IF EXISTS policies_limit_insert")
    try:
        ready = client.get("/ready")
        assert ready.status_code == 503
        assert "policies_limit" not in ready.text
        assert "sqlite" not in ready.text.casefold()
        before = _action_count()
        submitted = client.post(
            "/actions",
            json={
                "agent_id": agent_id,
                "tool": "payments",
                "action": "charge",
                "arguments": {"amount": 20, "currency": "USD"},
            },
            headers=bearer(_KEYS[agent_id]),
        )
        assert submitted.status_code == 503, submitted.text
        assert _action_count() == before
        decided = client.post(
            f"/approvals/{approval}/decision",
            json={"status": "approved", "comment": "schema missing"},
            headers=_headers(),
        )
        assert decided.status_code == 503, decided.text
        with SessionLocal() as db:
            from app.database.models import Approval

            row = db.get(Approval, uuid.UUID(approval))
            assert row is not None
            assert row.status == "pending"
    finally:
        with engine.begin() as connection:
            install_sqlite_policy_limit(connection)


def test_a_trigger_on_the_wrong_table_or_without_the_limit_is_not_ready(tmp_path):
    local = create_engine(f"sqlite+pysqlite:///{tmp_path / 'moved.sqlite'}")
    with local.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE policies (id TEXT PRIMARY KEY, semantics_version INT, conditions TEXT, revision INT)"
        )
        connection.exec_driver_sql("CREATE TABLE notes (id TEXT)")
        connection.exec_driver_sql(
            "CREATE TRIGGER policies_limit_insert BEFORE INSERT ON notes "
            "BEGIN SELECT RAISE(ABORT, 'policy_limit'); END"
        )
    clear_schema_readiness_cache()
    with Session(local) as db:
        assert schema_ready(db) is False
    with local.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER policies_limit_insert")
        connection.exec_driver_sql(
            "CREATE TRIGGER policies_limit_insert BEFORE INSERT ON policies BEGIN SELECT 1; END"
        )
    with Session(local) as db:
        assert schema_ready(db) is False


def test_policy_mutations_require_a_current_revision():
    agent_id = _agent("revision-matrix")
    created = _policy(agent_id)
    policy_id = created["id"]
    current = created["revision"]
    assert isinstance(current, int) and current >= 0
    for body in (
        {"effect": "ALLOW"},
        {"priority": 4},
        {"enabled": False},
        {"tool": "email"},
        {"action": "send"},
        {"semantics_version": 2, "conditions": [{"field": "amount", "operator": "gt", "value": 1}]},
        {"conditions": []},
        {"expected_revision": True, "effect": "ALLOW"},
        {"expected_revision": "1", "effect": "ALLOW"},
        {"expected_revision": -1, "effect": "ALLOW"},
    ):
        rejected = client.patch(f"/policies/{policy_id}", json=body, headers=_headers())
        assert rejected.status_code == 422, body
    stale = client.patch(
        f"/policies/{policy_id}",
        json={"effect": "ALLOW", "expected_revision": current + 9},
        headers=_headers(),
    )
    assert stale.status_code == 409, stale.text
    missing_delete = client.delete(f"/policies/{policy_id}", headers=_headers())
    assert missing_delete.status_code == 422
    malformed_delete = client.delete(
        f"/policies/{policy_id}",
        params={"expected_revision": "nope"},
        headers=_headers(),
    )
    assert malformed_delete.status_code == 422
    negative_delete = client.delete(
        f"/policies/{policy_id}",
        params={"expected_revision": -1},
        headers=_headers(),
    )
    assert negative_delete.status_code == 409
    outsider_client = TestClient(app)
    outsider = register_user(outsider_client, "Revision Outsider")
    foreign = outsider_client.patch(
        f"/policies/{policy_id}",
        json={"effect": "ALLOW", "expected_revision": current},
        headers=csrf_headers(outsider["csrf_token"]),
    )
    assert foreign.status_code == 404
    missing_csrf = client.patch(
        f"/policies/{policy_id}",
        json={"priority": 8, "expected_revision": current},
    )
    assert missing_csrf.status_code == 403
    saved = client.patch(
        f"/policies/{policy_id}",
        json={"priority": 8, "expected_revision": current},
        headers=_headers(),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["priority"] == 8
    assert saved.json()["revision"] == current + 1
    removed = client.delete(
        f"/policies/{policy_id}",
        params={"expected_revision": saved.json()["revision"]},
        headers=_headers(),
    )
    assert removed.status_code == 204
    assert _saved(policy_id) is None


def test_readiness_probes_can_run_together():
    clear_schema_readiness_cache()
    outcomes: list[bool] = []
    lock = __import__("threading").Lock()

    def probe() -> None:
        with SessionLocal() as db:
            seen = schema_ready(db)
        with lock:
            outcomes.append(seen)

    import threading

    threads = [threading.Thread(target=probe) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert outcomes == [True, True, True, True]


def _pending_approval(agent_id: str) -> str:
    from app.database.models import Approval

    policy = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": f"hold-{uuid.uuid4().hex[:6]}",
            "tool": "payments",
            "action": "charge",
            "effect": "REQUIRE_APPROVAL",
            "semantics_version": 2,
            "conditions": [{"field": "amount", "operator": "gt", "value": 1}],
        },
        headers=_headers(),
    )
    assert policy.status_code == 201, policy.text
    submitted = client.post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": "payments",
            "action": "charge",
            "arguments": {"amount": 20, "currency": "USD"},
        },
        headers=bearer(_KEYS[agent_id]),
    )
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["decision"] == "REQUIRE_APPROVAL"
    with SessionLocal() as db:
        approval = db.scalar(select(Approval).where(Approval.action_request_id == uuid.UUID(submitted.json()["id"])))
    assert approval is not None
    return str(approval.id)


def _action_count() -> int:
    with SessionLocal() as db:
        return len(db.query(ActionRequest).all())
