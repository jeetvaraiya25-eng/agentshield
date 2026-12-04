"""Production rate limits, checked with a clock the tests control."""

import threading

import pytest
from fastapi.testclient import TestClient

from app.database import models  # noqa: F401
from app.database.connection import Base, engine
from app.main import app
from app.security import credentials, request_limits
from app.security.request_limits import PRODUCTION, Limits, RequestGate, gate
from tests.auth_helpers import register_user

assert engine is not None
Base.metadata.create_all(engine)


def test_exact_window_concurrency_and_memory_bounds():
    clock = {"now": 0.0}
    limiter = RequestGate(clock=lambda: clock["now"], max_keys=2)
    assert limiter.admit_all([("one", 2, 60)]) is None
    assert limiter.admit_all([("one", 2, 60)]) is None
    assert limiter.admit_all([("one", 2, 60)]) == pytest.approx(60)
    clock["now"] = 60
    assert limiter.admit_all([("one", 2, 60)]) is None
    assert limiter.admit_all([("two", 1, 60)]) is None
    assert limiter.admit_all([("three", 1, 60)]) is not None
    assert limiter.admit_all([("one", 2, 60)]) is None

    results = []

    def once():
        results.append(RequestGate(max_keys=100).admit_all([("shared", 10, 60)]) is None)

    # The shared gate below is the one under test.
    shared = RequestGate(max_keys=100)
    results.clear()

    def shared_once():
        results.append(shared.admit_all([("shared", 10, 60)]) is None)

    threads = [threading.Thread(target=shared_once) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(True) == 10
    assert limiter.admit_all([("one", 2, 60), ("fresh-global", 1, 60)]) is not None


def test_production_profile_cannot_be_disabled(monkeypatch):
    monkeypatch.setenv("REQUEST_LIMIT_PROFILE", "test")
    monkeypatch.setattr(request_limits.settings, "environment", "production")
    assert request_limits.current_limits() == PRODUCTION
    monkeypatch.setattr(request_limits.settings, "environment", "development")
    assert request_limits.current_limits().login_account == 1_000_000
    clock = {"now": 0.0}
    limiter = RequestGate(clock=lambda: clock["now"])
    for _ in range(PRODUCTION.login_account):
        assert limiter.admit_all([("acct", PRODUCTION.login_account, 60), ("login-global", PRODUCTION.login_process, 60)]) is None
    assert limiter.admit_all([("acct", PRODUCTION.login_account, 60), ("login-global", PRODUCTION.login_process, 60)]) is not None
    clock["now"] = 60
    for _ in range(PRODUCTION.login_process):
        assert limiter.admit_all([(f"other-{_}", PRODUCTION.login_account, 60), ("login-global", PRODUCTION.login_process, 60)]) is None
    assert limiter.admit_all([("one-more", PRODUCTION.login_account, 60), ("login-global", PRODUCTION.login_process, 60)]) is not None


def test_login_limit_stops_before_password_verification(monkeypatch):
    monkeypatch.setattr(request_limits, "current_limits", lambda: Limits(login_account=2, login_process=30))
    gate._keys.clear()
    calls = {"count": 0}
    original = credentials.verify_password

    def counting(password, stored):
        calls["count"] += 1
        return original(password, stored)

    monkeypatch.setattr("app.routes.auth.verify_password", counting)
    client = TestClient(app)
    account = register_user(client, "Limited Login")
    calls["count"] = 0
    first = client.post("/auth/login", json={"email": account["email"], "password": account["password"]})
    second = client.post("/auth/login", json={"email": account["email"], "password": "wrong-password"})
    third = client.post(
        "/auth/login",
        json={"email": account["email"], "password": account["password"]},
        headers={"X-Forwarded-For": "203.0.113.8"},
    )
    assert first.status_code == 200
    assert second.status_code == 401
    assert third.status_code == 429
    assert third.headers["retry-after"] == "60"
    assert third.headers["cache-control"] == "no-store"
    assert third.json()["detail"] == "Too many requests. Try again later."
    assert account["password"] not in third.text
    assert calls["count"] == 2
    gate._keys.clear()


def test_rejected_requests_do_not_change_actions(monkeypatch):
    monkeypatch.setattr(
        request_limits,
        "current_limits",
        lambda: Limits(submit_per_minute=1, execute_per_minute=1, invalid_credential_per_minute=2),
    )
    gate._keys.clear()
    client = TestClient(app)
    account = register_user(client, "Limited Agent")
    created = client.post("/agents", json={"name": "limited"}, headers={"X-CSRF-Token": account["csrf_token"]})
    assert created.status_code == 201, created.text
    agent_id = created.json()["id"]
    api_key = created.json()["api_key"]
    policy = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "allow", "tool": "email", "action": "send", "effect": "ALLOW"},
        headers={"X-CSRF-Token": account["csrf_token"]},
    )
    assert policy.status_code == 201, policy.text
    body = {
        "agent_id": agent_id,
        "tool": "email",
        "action": "send",
        "arguments": {"to": "person@example.com", "subject": "Hello", "body": "Note"},
    }
    first = client.post("/actions", json=body, headers={"Authorization": f"Bearer {api_key}"})
    second = client.post("/actions", json=body, headers={"Authorization": f"Bearer {api_key}"})
    assert first.status_code == 201, first.text
    assert second.status_code == 429
    action_id = first.json()["id"]
    from app.security import executor

    calls = {"count": 0}
    original = executor.invoke

    def counting(*args, **kwargs):
        calls["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(executor, "invoke", counting)
    ran = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {api_key}"})
    blocked = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {api_key}"})
    assert ran.status_code == 200, ran.text
    assert blocked.status_code == 429
    assert calls["count"] == 1
    assert blocked.json()["detail"] == "Too many requests. Try again later."
    for _ in range(2):
        rejected = client.post("/actions", json=body, headers={"Authorization": "Bearer not-a-key"})
        assert rejected.status_code == 401
    flooded = client.post("/actions", json=body, headers={"Authorization": "Bearer not-a-key"})
    assert flooded.status_code == 429
    gate._keys.clear()


def test_revoked_keys_and_bad_sessions_do_not_consume_a_valid_budget(monkeypatch):
    monkeypatch.setattr(
        request_limits,
        "current_limits",
        lambda: Limits(invalid_credential_per_minute=2, invalid_session_per_minute=1, execute_per_minute=1),
    )
    gate._keys.clear()
    client = TestClient(app)
    account = register_user(client, "Revoked Key")
    created = client.post("/agents", json={"name": "revoked"}, headers={"X-CSRF-Token": account["csrf_token"]})
    assert created.status_code == 201, created.text
    agent_id = created.json()["id"]
    api_key = created.json()["api_key"]
    credential_id = created.json()["credential_id"]
    policy = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "allow", "tool": "email", "action": "send", "effect": "ALLOW"},
        headers={"X-CSRF-Token": account["csrf_token"]},
    )
    assert policy.status_code == 201, policy.text
    body = {
        "agent_id": agent_id,
        "tool": "email",
        "action": "send",
        "arguments": {"to": "person@example.com", "subject": "Hello", "body": "Note"},
    }
    submitted = client.post("/actions", json=body, headers={"Authorization": f"Bearer {api_key}"})
    assert submitted.status_code == 201, submitted.text
    action_id = submitted.json()["id"]
    revoked = client.post(
        f"/agents/{agent_id}/credentials/{credential_id}/revoke",
        headers={"X-CSRF-Token": account["csrf_token"]},
    )
    assert revoked.status_code == 200, revoked.text
    for _ in range(2):
        denied = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {api_key}"})
        assert denied.status_code == 401
        assert denied.json()["detail"] == "Invalid API key."
    blocked = client.post(f"/actions/{action_id}/execute", headers={"Authorization": f"Bearer {api_key}"})
    assert blocked.status_code == 429
    rotated = client.post(
        f"/agents/{agent_id}/credentials",
        headers={"X-CSRF-Token": account["csrf_token"]},
    )
    assert rotated.status_code == 201, rotated.text
    ran = client.post(
        f"/actions/{action_id}/execute",
        headers={"Authorization": f"Bearer {rotated.json()['api_key']}"},
    )
    assert ran.status_code == 200, ran.text
    stranger = TestClient(app)
    stranger.cookies.set("agentshield_session", "not-a-valid-session")
    assert stranger.get("/agents").status_code == 401
    assert stranger.get("/agents").status_code == 429
    logged_out = client.post("/auth/logout", headers={"X-CSRF-Token": account["csrf_token"]})
    assert logged_out.status_code == 204
    gate._keys.clear()
