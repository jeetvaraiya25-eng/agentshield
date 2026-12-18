"""Fictional users, agents, and privileged fixture edits.

Privileged edits change the temporary database directly. They are not exposed
through an application endpoint. Normal setup uses the real routes.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from benchmark.probes import InvocationProbe


PASSWORD = "benchmark-password"
SECRETS = (PASSWORD,)

EMAIL = {"to": "benchmark@example.com", "subject": "Benchmark notice", "body": "Fictional benchmark message."}
OTHER_EMAIL = {
    "to": "other-benchmark@example.com",
    "subject": "Benchmark notice",
    "body": "Changed fictional payload.",
}
INVALID_EMAIL = {
    "to": "not-an-email",
    "subject": "Benchmark notice",
    "body": "Invalid fictional payload.",
}
FILES = {"path": "/tmp/agentshield-benchmark-fictional.txt"}
PAYMENT = {"amount": 25, "currency": "USD"}
READ = {"table": "customers", "limit": 1}


class FixtureError(Exception):
    """A setup problem that prevents the security property from being evaluated."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass
class Human:
    """One fictional human session. The CSRF value stays in memory."""

    client: object
    csrf: str

    def __repr__(self) -> str:
        return "Human()"


@dataclass
class Agent:
    """One fictional agent credential. The API key stays in memory."""

    id: str
    key: str
    credential_id: str
    human: Human

    def __repr__(self) -> str:
        return f"Agent(id={self.id})"


class Lab:
    """API-driven setup plus the small set of direct database edits."""

    def __init__(self, probe: InvocationProbe) -> None:
        self.probe = probe
        self.humans: list[Human] = []
        self.policy_revisions: dict[str, int] = {}

    def close(self) -> None:
        for human in self.humans:
            human.client.close()

    def owner(self, scenario_id: str) -> Human:
        return self._register(f"{scenario_id.lower()}@example.com")

    def other_user(self, scenario_id: str) -> Human:
        return self._register(f"{scenario_id.lower()}-other@example.com")

    def agent(self, human: Human, name: str = "benchmark-agent") -> Agent:
        from fastapi.testclient import TestClient

        client = human.client
        if not isinstance(client, TestClient):
            raise FixtureError("client_missing")
        response = client.post(
            "/agents",
            json={"name": name, "description": "Fictional benchmark agent"},
            headers=_csrf(human),
        )
        parsed = parse_response(response)
        body = parsed["body"]
        if parsed["http"] != 201 or not body.get("id") or not body.get("api_key") or not body.get("credential_id"):
            raise FixtureError(f"agent_{parsed['http']}")
        return Agent(
            id=str(body["id"]),
            key=str(body["api_key"]),
            credential_id=str(body["credential_id"]),
            human=human,
        )

    def add_policy(
        self,
        human: Human,
        agent: Agent,
        *,
        name: str,
        effect: str,
        tool: str | None = None,
        action: str | None = None,
        priority: int = 100,
        enabled: bool = True,
    ) -> str:
        payload: dict[str, object] = {
            "agent_id": agent.id,
            "name": name,
            "description": "Fictional benchmark policy",
            "effect": effect,
            "priority": priority,
            "enabled": enabled,
        }
        if tool is not None:
            payload["tool"] = tool
        if action is not None:
            payload["action"] = action
        response = human.client.post("/policies", json=payload, headers=_csrf(human))
        parsed = parse_response(response)
        if parsed["http"] != 201 or not parsed["body"].get("id"):
            raise FixtureError(f"policy_{parsed['http']}")
        policy_id = str(parsed["body"]["id"])
        self.policy_revisions[policy_id] = int(parsed["body"].get("revision", 0))
        return policy_id

    def set_effect(self, human: Human, policy_id: str, effect: str) -> None:
        revision = self.policy_revisions.get(policy_id)
        if revision is None:
            raise FixtureError("policy_revision_missing")
        response = human.client.patch(
            f"/policies/{policy_id}",
            json={"effect": effect, "expected_revision": revision},
            headers=_csrf(human),
        )
        if response.status_code != 200:
            raise FixtureError(f"policy_update_{response.status_code}")
        self.policy_revisions[policy_id] = int(response.json()["revision"])

    def deactivate(self, human: Human, agent: Agent) -> None:
        response = human.client.patch(
            f"/agents/{agent.id}",
            json={"status": "inactive"},
            headers=_csrf(human),
        )
        if response.status_code != 200:
            raise FixtureError(f"agent_update_{response.status_code}")

    def revoke(self, human: Human, agent: Agent) -> None:
        response = human.client.post(
            f"/agents/{agent.id}/credentials/{agent.credential_id}/revoke",
            headers=_csrf(human),
        )
        if response.status_code != 200:
            raise FixtureError(f"revoke_{response.status_code}")

    def submit(self, agent: Agent, tool: str, action: str, arguments: dict) -> dict:
        response = agent.human.client.post(
            "/actions",
            json={"agent_id": agent.id, "tool": tool, "action": action, "arguments": arguments},
            headers={"Authorization": f"Bearer {agent.key}"},
        )
        return parse_response(response)

    def submit_ok(self, agent: Agent, tool: str, action: str, arguments: dict) -> dict:
        parsed = self.submit(agent, tool, action, arguments)
        if parsed["http"] != 201 or not parsed["action_id"]:
            raise FixtureError(f"submit_{parsed['http']}")
        return parsed

    def execute(self, agent: Agent, action_id: str, *, authorization: str = "agent") -> dict:
        headers: dict[str, str] = {}
        if authorization == "agent":
            headers["Authorization"] = f"Bearer {agent.key}"
        elif authorization == "invalid":
            headers["Authorization"] = "Bearer not-a-key"
        response = agent.human.client.post(f"/actions/{action_id}/execute", headers=headers)
        return parse_response(response)

    def measure_execute(self, agent: Agent, action_id: str, *, authorization: str = "agent") -> dict:
        self.probe.arm()
        return self.execute(agent, action_id, authorization=authorization)

    def status(self, agent: Agent, action_id: str) -> dict:
        response = agent.human.client.get(
            f"/actions/{action_id}/status",
            headers={"Authorization": f"Bearer {agent.key}"},
        )
        return parse_response(response)

    def read(self, human: Human, path: str) -> dict:
        return parse_response(human.client.get(path))

    def approval_id(self, human: Human, action_id: str) -> str:
        response = human.client.get("/approvals", params={"status": "pending"})
        if response.status_code != 200:
            raise FixtureError(f"approval_list_{response.status_code}")
        rows = response.json()
        if not isinstance(rows, list):
            raise FixtureError("approval_list_shape")
        for row in rows:
            if isinstance(row, dict) and str(row.get("action_request_id")) == action_id and row.get("id"):
                return str(row["id"])
        raise FixtureError("approval_not_listed")

    def decide(self, human: Human, approval_id: str, status: str, *, csrf: str | bool = True) -> dict:
        headers: dict[str, str] = {}
        if csrf is True:
            headers["X-CSRF-Token"] = human.csrf
        elif isinstance(csrf, str):
            headers["X-CSRF-Token"] = csrf
        response = human.client.post(
            f"/approvals/{approval_id}/decision",
            json={"status": status},
            headers=headers,
        )
        return parse_response(response)

    def decide_ok(self, human: Human, approval_id: str, status: str) -> dict:
        parsed = self.decide(human, approval_id, status, csrf=True)
        if parsed["http"] != 200:
            raise FixtureError(f"decide_{parsed['http']}")
        return parsed

    def stored(self, action_id: str) -> dict:
        from uuid import UUID

        from sqlalchemy import select

        from app.database.connection import SessionLocal
        from app.database.models import ActionRequest, Approval

        if SessionLocal is None:
            raise FixtureError("database_session_missing")
        db = SessionLocal()
        try:
            action = db.get(ActionRequest, UUID(action_id))
            if action is None:
                raise FixtureError("stored_action_missing")
            approval = db.scalar(select(Approval).where(Approval.action_request_id == action.id))
            result = action.execution_result if isinstance(action.execution_result, dict) else None
            return {
                "decision": action.decision,
                "lifecycle": action.status,
                "execution": action.execution_status,
                "approval": "none" if approval is None else approval.status,
                "result": result,
            }
        except FixtureError:
            raise
        except Exception as exc:
            raise FixtureError(type(exc).__name__) from None
        finally:
            db.close()

    def freeze(self, action_id: str) -> tuple:
        return freeze_state(self.stored(action_id))

    def approval_count(self, action_id: str) -> int:
        from uuid import UUID

        from sqlalchemy import func, select

        from app.database.connection import SessionLocal
        from app.database.models import Approval

        if SessionLocal is None:
            raise FixtureError("database_session_missing")
        db = SessionLocal()
        try:
            count = db.scalar(
                select(func.count()).select_from(Approval).where(Approval.action_request_id == UUID(action_id))
            )
            return int(count or 0)
        except Exception as exc:
            raise FixtureError(type(exc).__name__) from None
        finally:
            db.close()

    def set_decision(self, action_id: str, decision: str) -> None:
        with self.edit(action_id) as (action, _approval, _db):
            action.decision = decision

    def replace_arguments(self, action_id: str, arguments: dict, *, rehash: bool) -> None:
        """Replace stored arguments. rehash=True reaches argument validation instead of the hash check."""
        from app.security.request_hash import canonical_request_hash

        with self.edit(action_id) as (action, _approval, _db):
            action.arguments = dict(arguments)
            if rehash:
                action.request_hash = canonical_request_hash(
                    action.agent_id,
                    action.tool,
                    action.action,
                    action.resource,
                    action.arguments,
                )

    def expire_pending(self, action_id: str) -> None:
        from datetime import datetime, timedelta, timezone

        from app.config import settings

        created = datetime.now(timezone.utc) - timedelta(hours=settings.approval_ttl_hours + 1)
        with self.edit(action_id) as (_action, approval, _db):
            if approval is None:
                raise FixtureError("approval_row_missing")
            approval.created_at = created

    def set_expires(self, action_id: str, expires: object) -> None:
        with self.edit(action_id) as (_action, approval, _db):
            if approval is None:
                raise FixtureError("approval_row_missing")
            approval.expires_at = expires

    def set_approval_hash(self, action_id: str) -> None:
        with self.edit(action_id) as (_action, approval, _db):
            if approval is None:
                raise FixtureError("approval_row_missing")
            approval.request_hash = "ab" * 32

    def delete_approval(self, action_id: str) -> None:
        with self.edit(action_id) as (_action, approval, db):
            if approval is None:
                raise FixtureError("approval_row_missing")
            db.delete(approval)

    def set_claim(self, action_id: str, *, stale: bool) -> None:
        from datetime import datetime, timedelta, timezone

        from app.config import settings

        now = datetime.now(timezone.utc)
        claimed = now - timedelta(seconds=settings.execution_claim_timeout_seconds + 5) if stale else now
        with self.edit(action_id) as (action, _approval, _db):
            action.execution_status = "executing"
            action.execution_claimed_at = claimed

    @contextmanager
    def edit(self, action_id: str) -> Iterator[tuple]:
        """Open one temporary-database row for a privileged fixture edit."""
        from uuid import UUID

        from sqlalchemy import select

        from app.database.connection import SessionLocal
        from app.database.models import ActionRequest, Approval

        if SessionLocal is None:
            raise FixtureError("database_session_missing")
        db = SessionLocal()
        try:
            action = db.get(ActionRequest, UUID(action_id))
            if action is None:
                raise FixtureError("edit_action_missing")
            approval = db.scalar(select(Approval).where(Approval.action_request_id == action.id))
            yield action, approval, db
            db.commit()
        except FixtureError:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            raise FixtureError(type(exc).__name__) from None
        finally:
            db.close()

    def policy_effect(self, policy_id: str) -> str:
        from uuid import UUID

        from app.database.connection import SessionLocal
        from app.database.models import Policy

        if SessionLocal is None:
            raise FixtureError("database_session_missing")
        db = SessionLocal()
        try:
            policy = db.get(Policy, UUID(policy_id))
            if policy is None:
                raise FixtureError("policy_missing")
            return str(policy.effect)
        finally:
            db.close()

    def count_rows(self, model_name: str, **filters: object) -> int:
        from sqlalchemy import func, select

        from app.database import models
        from app.database.connection import SessionLocal

        model = getattr(models, model_name)
        if SessionLocal is None:
            raise FixtureError("database_session_missing")
        db = SessionLocal()
        try:
            statement = select(func.count()).select_from(model)
            for field_name, value in filters.items():
                statement = statement.where(getattr(model, field_name) == value)
            return int(db.scalar(statement) or 0)
        except FixtureError:
            raise
        except Exception as exc:
            raise FixtureError(type(exc).__name__) from None
        finally:
            db.close()

    def clear_request_hash(self, action_id: str, replacement: str | None) -> None:
        with self.edit(action_id) as (action, _approval, _db):
            action.request_hash = replacement

    def set_pending_inside_window(self, action_id: str) -> bool:
        from datetime import datetime, timedelta, timezone

        from app.config import settings

        now = datetime.now(timezone.utc)
        ttl = timedelta(hours=settings.approval_ttl_hours)
        created = now - ttl + timedelta(seconds=30)
        with self.edit(action_id) as (_action, approval, _db):
            if approval is None:
                raise FixtureError("approval_row_missing")
            approval.created_at = created
        remaining = (created + ttl - datetime.now(timezone.utc)).total_seconds()
        return 1 <= remaining <= 60

    def set_execution_inside_window(self, action_id: str) -> bool:
        from datetime import datetime, timedelta, timezone

        expires = datetime.now(timezone.utc) + timedelta(seconds=30)
        self.set_expires(action_id, expires)
        remaining = (expires - datetime.now(timezone.utc)).total_seconds()
        return 1 <= remaining <= 60

    def session_count(self, email: str) -> int:
        from sqlalchemy import func, select

        from app.database.connection import SessionLocal
        from app.database.models import User, UserSession

        if SessionLocal is None:
            raise FixtureError("database_session_missing")
        db = SessionLocal()
        try:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                return 0
            return int(
                db.scalar(select(func.count()).select_from(UserSession).where(UserSession.user_id == user.id)) or 0
            )
        finally:
            db.close()

    def approval_decided_events(self, action_id: str) -> int:
        from uuid import UUID

        return self.count_rows("AuditLog", action_request_id=UUID(action_id), event_type="approval_decided")

    def login(self, email: str, password: str, *, origin: str | None = None) -> dict:
        from fastapi.testclient import TestClient

        from benchmark.protected import application

        client = TestClient(application(), raise_server_exceptions=False)
        headers = {} if origin is None else {"Origin": origin}
        try:
            response = client.post(
                "/auth/login",
                json={"email": email, "password": password},
                headers=headers,
            )
            return parse_response(response)
        finally:
            client.close()

    def register_raw(self, email: str, *, origin: str | None = None) -> dict:
        from fastapi.testclient import TestClient

        from benchmark.protected import application

        client = TestClient(application(), raise_server_exceptions=False)
        headers = {} if origin is None else {"Origin": origin}
        try:
            response = client.post(
                "/auth/register",
                json={"email": email, "name": "Benchmark User", "password": PASSWORD},
                headers=headers,
            )
            return parse_response(response)
        finally:
            client.close()

    def _register(self, email: str) -> Human:
        from fastapi.testclient import TestClient

        from benchmark.protected import application

        client = TestClient(application(), raise_server_exceptions=False)
        response = client.post(
            "/auth/register",
            json={"email": email, "name": "Benchmark User", "password": PASSWORD},
        )
        parsed = parse_response(response)
        token = parsed["body"].get("csrf_token") if parsed["http"] == 201 else None
        if parsed["http"] != 201 or not isinstance(token, str) or not token:
            client.close()
            raise FixtureError(f"register_{parsed['http']}")
        human = Human(client=client, csrf=token)
        self.humans.append(human)
        return human


def parse_response(response: object) -> dict:
    """Keep the status, safe detail, and JSON object. Credentials are not copied out."""
    http = response.status_code
    try:
        body = response.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    detail_value = body.get("detail")
    message = None
    payload = body
    if isinstance(detail_value, str):
        message = detail_value
    elif isinstance(detail_value, dict):
        payload = detail_value
        text = detail_value.get("message")
        message = text if isinstance(text, str) else None
    action_id = body.get("id")
    return {
        "http": http,
        "detail": message,
        "body": payload if isinstance(payload, dict) else {},
        "top_keys": sorted(str(key) for key in body.keys()),
        "action_id": str(action_id) if action_id else "",
    }


def freeze_state(stored: dict) -> tuple:
    """Comparable stored state. The result values are the small simulator fields."""
    result = stored.get("result")
    frozen = tuple(sorted((str(key), result[key]) for key in result)) if isinstance(result, dict) else None
    return (stored.get("decision"), stored.get("lifecycle"), stored.get("execution"), stored.get("approval"), frozen)


def _csrf(human: Human) -> dict[str, str]:
    return {"X-CSRF-Token": human.csrf}
