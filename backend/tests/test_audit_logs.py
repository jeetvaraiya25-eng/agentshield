"""Owner-scoped audit retrieval. Stored audit rows are not rewritten."""

import json
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(tempfile.mkdtemp()) / "audit-logs.sqlite"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_DB_PATH}"
os.environ["API_KEY_PEPPER"] = "test-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.database import models  # noqa: F401
from app.database.connection import Base, SessionLocal, engine
from app.database.models import ActionRequest, Agent, AuditLog
from app.main import app
from app.routes import logs
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None and SessionLocal is not None
Base.metadata.create_all(engine)

SECRET_RESOURCE = "inbox-secret-value"
SECRET_ARGUMENT = "argument-secret-value"
SECRET_COMMENT = "approval-comment-secret"
SECRET_REVIEWER = "reviewer-secret-value"
SECRET_REASON = "Matched policy secret-policy (wire.transfer) with priority 1: ALLOW."
SECRET_HASH = "a" * 64
FOREIGN_ACTION = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
METADATA_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
NESTED_SECRET = "nested-password-secret"
PUBLIC_KEYS = {
    "id",
    "agent_id",
    "action_request_id",
    "event_type",
    "decision",
    "created_at",
    "tool",
    "action",
    "resource_present",
    "execution_status",
    "reason_code",
    "policy_reason_code",
    "human_decision",
    "request_hash_bound",
}


def _client(name: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    return client, register_user(client, name)


def _agent(client: TestClient, account: dict[str, str], name: str) -> dict:
    response = client.post("/agents", json={"name": name}, headers=csrf_headers(account["csrf_token"]))
    assert response.status_code == 201, response.text
    return response.json()


def _allow_email(client: TestClient, account: dict[str, str], agent_id: str) -> None:
    response = client.post(
        "/policies",
        json={
            "agent_id": agent_id,
            "name": "allow-email",
            "tool": "email",
            "action": "send",
            "effect": "ALLOW",
            "priority": 10,
        },
        headers=csrf_headers(account["csrf_token"]),
    )
    assert response.status_code == 201, response.text


def _action(client: TestClient, api_key: str, agent_id: str) -> str:
    response = client.post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": "email",
            "action": "send",
            "resource": SECRET_RESOURCE,
            "arguments": {"body": SECRET_ARGUMENT},
        },
        headers=bearer(api_key),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _insert(agent_id: uuid.UUID | None, **values) -> AuditLog:
    stamp = values.pop("created_at", datetime(2026, 1, 2, tzinfo=timezone.utc))
    values.setdefault("detail", {})
    values.setdefault("event_type", "action_requested")
    row = AuditLog(agent_id=agent_id, created_at=stamp, **values)
    with SessionLocal() as db:
        db.add(row)
        db.commit()
        db.refresh(row)
        db.expunge(row)
    return row


def _stored(audit_id: uuid.UUID) -> dict:
    with SessionLocal() as db:
        row = db.get(AuditLog, audit_id)
        assert row is not None
        return json.loads(json.dumps(row.detail, sort_keys=True))


def test_missing_session_and_agent_key_are_rejected():
    owner, account = _client("Audit Owner")
    created = _agent(owner, account, "audit-owner")
    missing = TestClient(app).get("/audit-logs")
    keyed = TestClient(app).get("/audit-logs", headers=bearer(created["api_key"]))
    one = TestClient(app).get(f"/audit-logs/{uuid.uuid4()}", headers=bearer(created["api_key"]))
    assert missing.status_code == 401
    assert keyed.status_code == 401
    assert one.status_code == 401
    assert missing.json()["detail"] == "Authentication is required."


def test_owner_can_read_a_sanitized_event_and_storage_is_unchanged():
    owner, account = _client("Audit Reader")
    created = _agent(owner, account, "reader")
    _allow_email(owner, account, created["id"])
    action_id = _action(owner, created["api_key"], created["id"])
    listed = owner.get("/audit-logs", params={"action_request_id": action_id})
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 2
    assert {item["event_type"] for item in body["items"]} == {"action_requested", "action_decided"}
    decided = next(item for item in body["items"] if item["event_type"] == "action_decided")
    assert set(decided) == PUBLIC_KEYS
    assert decided["tool"] == "email"
    assert decided["action"] == "send"
    assert decided["decision"] == "ALLOW"
    assert decided["resource_present"] is True
    assert decided["action_request_id"] == action_id
    assert SECRET_RESOURCE not in listed.text
    assert SECRET_ARGUMENT not in listed.text
    assert "body" not in json.dumps(decided)
    single = owner.get(f"/audit-logs/{decided['id']}")
    assert single.status_code == 200
    assert single.json()["decision"] == "ALLOW"
    assert "Matched policy" not in single.text


def test_cross_user_and_missing_ids_return_the_same_404():
    owner, owner_account = _client("Audit Cross Owner")
    intruder, _intruder_account = _client("Audit Intruder")
    created = _agent(owner, owner_account, "private-agent")
    _allow_email(owner, owner_account, created["id"])
    action_id = _action(owner, created["api_key"], created["id"])
    visible = owner.get("/audit-logs", params={"action_request_id": action_id})
    audit_id = visible.json()["items"][0]["id"]
    foreign = intruder.get(f"/audit-logs/{audit_id}")
    missing = owner.get(f"/audit-logs/{uuid.uuid4()}")
    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json() == missing.json() == {"detail": "Audit event not found."}
    assert intruder.get("/audit-logs", params={"agent_id": created["id"]}).status_code == 404
    assert intruder.get("/audit-logs", params={"action_request_id": action_id}).status_code == 404
    assert intruder.get("/audit-logs").json()["total"] == 0


def test_pagination_total_is_owner_scoped_and_stable():
    owner, account = _client("Audit Page")
    created = _agent(owner, account, "paged")
    moment = datetime(2026, 3, 1, tzinfo=timezone.utc)
    low = _insert(
        uuid.UUID(created["id"]),
        id=uuid.UUID("00000000-0000-4000-8000-000000000001"),
        event_type="action_requested",
        created_at=moment,
    )
    high = _insert(
        uuid.UUID(created["id"]),
        id=uuid.UUID("ffffffff-ffff-4fff-8fff-ffffffffffff"),
        event_type="action_decided",
        decision="BLOCK",
        created_at=moment,
    )
    _insert(None, event_type="action_requested", detail={"resource": SECRET_RESOURCE})
    page = owner.get("/audit-logs", params={"limit": 1, "offset": 0})
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 2
    assert page.json()["items"][0]["id"] == str(high.id)
    second = owner.get("/audit-logs", params={"limit": 1, "offset": 1})
    assert second.json()["items"][0]["id"] == str(low.id)
    beyond = owner.get("/audit-logs", params={"offset": 10000})
    assert beyond.json()["items"] == []
    assert beyond.json()["total"] == 2
    assert owner.get("/audit-logs", params={"limit": 101}).status_code == 422
    assert owner.get("/audit-logs", params={"offset": 10001}).status_code == 422


def test_filters_and_inconsistent_agent_action_pair():
    owner, account = _client("Audit Filter")
    first = _agent(owner, account, "first-agent")
    second = _agent(owner, account, "second-agent")
    _allow_email(owner, account, first["id"])
    action_id = _action(owner, first["api_key"], first["id"])
    start = datetime.now(timezone.utc) - timedelta(minutes=5)
    end = datetime.now(timezone.utc) + timedelta(minutes=5)
    matched = owner.get(
        "/audit-logs",
        params={
            "agent_id": first["id"],
            "action_request_id": action_id,
            "event_type": "action_decided",
            "decision": "ALLOW",
            "created_from": start.isoformat(),
            "created_to": end.isoformat(),
        },
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["total"] == 1
    assert matched.json()["items"][0]["event_type"] == "action_decided"
    mismatch = owner.get(
        "/audit-logs",
        params={"agent_id": second["id"], "action_request_id": action_id},
    )
    missing_action = owner.get("/audit-logs", params={"action_request_id": str(uuid.uuid4())})
    assert mismatch.status_code == 404
    assert missing_action.status_code == 404
    assert mismatch.json() == missing_action.json() == {"detail": "Action request not found."}
    assert owner.get("/audit-logs", params={"event_type": "not-an-event"}).status_code == 422
    assert owner.get("/audit-logs", params={"decision": "MAYBE"}).status_code == 422
    naive = owner.get("/audit-logs", params={"created_from": "2026-01-01T00:00:00"})
    assert naive.status_code == 422
    assert naive.json()["detail"] == "Timestamps must include a timezone."
    backwards = owner.get(
        "/audit-logs",
        params={"created_from": end.isoformat(), "created_to": start.isoformat()},
    )
    assert backwards.status_code == 422
    assert backwards.json()["detail"] == "The date range is invalid."


def test_unowned_and_inconsistent_relationships_do_not_leak():
    owner, account = _client("Audit Relationship")
    intruder, intruder_account = _client("Audit Other")
    owned = _agent(owner, account, "owned-relation")
    other = _agent(intruder, intruder_account, "other-relation")
    with SessionLocal() as db:
        orphan = Agent(name="orphan-agent", description="", status="active", owner_user_id=None)
        db.add(orphan)
        db.flush()
        hidden = AuditLog(
            agent_id=orphan.id,
            event_type="action_requested",
            detail={"resource": SECRET_RESOURCE, "tool": "email", "action": "send"},
        )
        foreign_action = ActionRequest(
            id=FOREIGN_ACTION,
            agent_id=uuid.UUID(other["id"]),
            tool="email",
            action="send",
            arguments={"body": SECRET_ARGUMENT},
            resource=SECRET_RESOURCE,
            decision="ALLOW",
            status="allowed",
            execution_status="not_started",
        )
        leaked = AuditLog(
            agent_id=uuid.UUID(owned["id"]),
            action_request_id=FOREIGN_ACTION,
            event_type="execution_succeeded",
            decision="ALLOW",
            detail={
                "tool": "email",
                "action": "send",
                "action_request_id": str(FOREIGN_ACTION),
                "nested": {"action_request_id": str(FOREIGN_ACTION), "password": NESTED_SECRET},
            },
        )
        db.add_all([foreign_action, hidden, leaked])
        db.commit()
        leaked_id = leaked.id
        hidden_id = hidden.id
    listed = owner.get("/audit-logs")
    assert listed.status_code == 200, listed.text
    assert SECRET_RESOURCE not in listed.text
    assert str(FOREIGN_ACTION) not in listed.text
    assert str(hidden_id) not in listed.text
    assert all(item["action_request_id"] is None for item in listed.json()["items"])
    hidden_read = owner.get(f"/audit-logs/{hidden_id}")
    intruder_hidden = intruder.get(f"/audit-logs/{hidden_id}")
    assert hidden_read.status_code == 404
    assert intruder_hidden.status_code == 404
    assert hidden_read.json() == intruder_hidden.json()
    safe = owner.get(f"/audit-logs/{leaked_id}")
    assert safe.status_code == 404
    assert safe.json()["detail"] == "Audit event not found."
    assert str(FOREIGN_ACTION) not in safe.text
    assert NESTED_SECRET not in safe.text
    assert str(leaked_id) not in listed.text


def test_historical_and_malicious_detail_is_redacted_without_rewriting_the_row():
    owner, account = _client("Audit Redaction")
    created = _agent(owner, account, "redaction-agent")
    detail = {
        "tool": " Wire ",
        "action": "Transfer",
        "resource": SECRET_RESOURCE,
        "arguments": {"body": SECRET_ARGUMENT},
        "argument_names": ["body", SECRET_ARGUMENT],
        "comment": SECRET_COMMENT,
        "reviewer": SECRET_REVIEWER,
        "reason": SECRET_REASON,
        "request_hash": SECRET_HASH,
        "approval_id": METADATA_ID,
        "reviewer_user_id": METADATA_ID,
        "matched_policy_id": METADATA_ID,
        "password": "db-password-secret",
        "token": "session-token-secret",
        "connection": "postgresql://user:secret@example.test/db",
        "traceback": "Traceback secret exception text",
        "nested": {"resource": SECRET_RESOURCE, "api_key": "ash_agent_secret"},
        "resource_present": "true",
        "execution_status": "succeeded; drop",
        "human_decision": "approved ",
        "request_hash_bound": "yes",
    }
    row = _insert(
        uuid.UUID(created["id"]),
        event_type="bearer secret-event",
        decision="ALLOW; injected",
        detail=detail,
    )
    before = _stored(row.id)
    response = owner.get(f"/audit-logs/{row.id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == PUBLIC_KEYS
    assert body["event_type"] == "unrecognized_event"
    assert body["decision"] is None
    assert body["tool"] == "unrecognized_tool"
    assert body["action"] == "unrecognized_action"
    assert body["resource_present"] is True
    assert body["execution_status"] is None
    assert body["reason_code"] is None
    assert body["human_decision"] is None
    assert body["request_hash_bound"] is None
    hidden = [
        SECRET_RESOURCE,
        SECRET_ARGUMENT,
        SECRET_COMMENT,
        SECRET_REVIEWER,
        SECRET_REASON,
        SECRET_HASH,
        METADATA_ID,
        "db-password-secret",
        "session-token-secret",
        "postgresql://",
        "Traceback",
        "ash_agent_secret",
        "Wire",
        "Transfer",
        "bearer secret-event",
        "argument_names",
        "matched_policy_id",
        "approval_id",
        "reviewer_user_id",
    ]
    for marker in hidden:
        assert marker not in response.text
    assert _stored(row.id) == before

    recognized = _insert(
        uuid.UUID(created["id"]),
        event_type="execution_succeeded",
        decision="ALLOW",
        detail={
            "tool": " Email ",
            "action": "SEND",
            "resource_present": True,
            "execution_status": "succeeded",
            "reason": "simulator_completed",
            "human_decision": "approved",
            "request_hash_bound": False,
        },
    )
    clean = owner.get(f"/audit-logs/{recognized.id}")
    assert clean.status_code == 200, clean.text
    parsed = clean.json()
    assert parsed["tool"] == "email"
    assert parsed["action"] == "send"
    assert parsed["execution_status"] == "succeeded"
    assert parsed["reason_code"] == "simulator_completed"
    assert parsed["human_decision"] == "approved"
    assert parsed["request_hash_bound"] is False


def test_malformed_detail_and_database_errors_fail_safely(monkeypatch):
    owner, account = _client("Audit Failure")
    created = _agent(owner, account, "failure-agent")
    broken = _insert(uuid.UUID(created["id"]), detail=["nested-list-secret", {"password": NESTED_SECRET}])
    response = owner.get(f"/audit-logs/{broken.id}")
    assert response.status_code == 200, response.text
    assert response.json()["tool"] == "unrecognized_tool"
    assert "nested-list-secret" not in response.text
    assert NESTED_SECRET not in response.text

    def fail_page(*args, **kwargs):
        raise SQLAlchemyError("postgresql://audit-user:audit-secret@database.example/private")

    monkeypatch.setattr(logs, "_select_page", fail_page)
    failed = owner.get("/audit-logs")
    assert failed.status_code == 503
    assert failed.json()["detail"] == "The database could not complete the request."
    assert "audit-secret" not in failed.text
    assert "postgresql://" not in failed.text

    def fail_select(*args, **kwargs):
        raise SQLAlchemyError("postgresql://audit-user:audit-secret@database.example/private")

    monkeypatch.setattr("app.security.access.select", fail_select)
    failed_one = owner.get(f"/audit-logs/{broken.id}")
    assert failed_one.status_code == 503
    assert "audit-secret" not in failed_one.text


def test_mismatched_audit_links_are_hidden_from_lists_totals_and_dashboard():
    owner, account = _client("Audit Owner")
    other, _other_account = _client("Audit Other")
    first = _agent(owner, account, "owned-one")
    second = _agent(owner, account, "owned-two")
    foreign = _agent(other, _other_account, "foreign-agent")
    _allow_email(owner, account, first["id"])
    _allow_email(owner, account, second["id"])
    _allow_email(other, _other_account, foreign["id"])
    own_action = _action(owner, first["api_key"], first["id"])
    other_action = _action(owner, second["api_key"], second["id"])
    foreign_action = _action(other, foreign["api_key"], foreign["id"])
    visible = _insert(
        uuid.UUID(first["id"]),
        action_request_id=uuid.UUID(own_action),
        event_type="action_decided",
        decision="ALLOW",
        created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
    )
    agent_only = _insert(
        uuid.UUID(first["id"]),
        event_type="action_requested",
        created_at=datetime(2026, 1, 4, tzinfo=timezone.utc),
    )
    same_user = _insert(
        uuid.UUID(first["id"]),
        action_request_id=uuid.UUID(other_action),
        event_type="execution_succeeded",
        decision="ALLOW",
        detail={"tool": "email", "action": "send", "reason": "simulator_completed"},
        created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
    )
    foreign_link = _insert(
        uuid.UUID(first["id"]),
        action_request_id=uuid.UUID(foreign_action),
        event_type="execution_succeeded",
        decision="ALLOW",
        detail={"tool": "payments", "action": "charge", "reason": "simulator_completed"},
        created_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
    )
    dangling = _insert(
        uuid.UUID(first["id"]),
        action_request_id=uuid.uuid4(),
        event_type="execution_failed",
        created_at=datetime(2026, 1, 7, tzinfo=timezone.utc),
    )
    hidden_ids = {str(same_user.id), str(foreign_link.id), str(dangling.id)}
    page = owner.get("/audit-logs", params={"agent_id": first["id"], "limit": 100, "offset": 0})
    assert page.status_code == 200, page.text
    identifiers = {item["id"] for item in page.json()["items"]}
    assert page.json()["total"] == len(identifiers)
    assert str(visible.id) in identifiers
    assert str(agent_only.id) in identifiers
    assert hidden_ids.isdisjoint(identifiers)
    assert "payments" not in page.text
    listed = owner.get("/audit-logs", params={"agent_id": first["id"], "limit": 1, "offset": 0})
    assert listed.json()["total"] == page.json()["total"]
    assert len(listed.json()["items"]) == 1
    assert listed.json()["items"][0]["id"] not in hidden_ids
    for hidden in (same_user, foreign_link, dangling):
        missing = owner.get(f"/audit-logs/{hidden.id}")
        assert missing.status_code == 404
        assert missing.json()["detail"] == "Audit event not found."
        assert foreign_action not in missing.text
    found = owner.get(f"/audit-logs/{visible.id}")
    assert found.status_code == 200
    assert found.json()["action_request_id"] == own_action
    agent_only_read = owner.get(f"/audit-logs/{agent_only.id}")
    assert agent_only_read.status_code == 200
    assert agent_only_read.json()["action_request_id"] is None
    dashboard = owner.get("/dashboard")
    assert dashboard.status_code == 200, dashboard.text
    recent = {item["id"] for item in dashboard.json()["recent_activity"]}
    assert hidden_ids.isdisjoint(recent)
    assert foreign_action not in dashboard.text
