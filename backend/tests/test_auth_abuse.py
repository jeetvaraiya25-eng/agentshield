"""Authentication abuse controls. Clocks and limits are injected. No production traffic."""

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.database import models  # noqa: F401
from app.database.connection import Base, engine
from app.main import app
from app.security import credentials, request_limits
from app.security.request_limits import Limits, RequestGate, gate
from tests.auth_helpers import register_user

assert engine is not None
Base.metadata.create_all(engine)

_PASSWORD = "correct-horse-1"


def _limits(**overrides) -> Limits:
    values = dict(
        login_account=5,
        login_process=30,
        login_client_failures=5,
        login_account_failures=12,
        login_clean_slots=3,
        client_mint_per_minute=30,
        argon_concurrency=4,
        register_account=5,
        register_process=30,
    )
    values.update(overrides)
    return Limits(**values)


@pytest.fixture
def budgets(monkeypatch):
    monkeypatch.setattr(request_limits, "current_limits", lambda: _limits())
    gate._keys.clear()
    request_limits.verifications.reset()
    original = gate._clock
    yield
    gate._clock = original
    gate._keys.clear()
    request_limits.verifications.reset()


def _apply(monkeypatch, **overrides):
    monkeypatch.setattr(request_limits, "current_limits", lambda: _limits(**overrides))


def _client() -> TestClient:
    client = TestClient(app)
    minted = client.post("/auth/client")
    assert minted.status_code == 200, minted.text
    assert minted.json() == {"status": "ready"}
    assert "httponly" in minted.headers["set-cookie"].lower()
    assert _PASSWORD not in minted.text
    return client


def _user(name: str) -> dict:
    setup = TestClient(app)
    account = register_user(setup, name, password=_PASSWORD)
    setup.close()
    return account


def _login(client: TestClient, email: str, password: str, headers: dict | None = None):
    return client.post("/auth/login", json={"email": email, "password": password}, headers=headers or {})


def test_one_client_cannot_lock_out_another_client(monkeypatch, budgets):
    _apply(monkeypatch)
    account = _user("Targeted Account")
    attacker = _client()
    owner = _client()
    calls = {"count": 0}
    original = credentials.verify_password

    def counting(password, stored):
        calls["count"] += 1
        return original(password, stored)

    monkeypatch.setattr("app.routes.auth.verify_password", counting)
    for index in range(5):
        failed = _login(
            attacker,
            account["email"],
            "wrong-password-value",
            {"X-Forwarded-For": f"198.51.100.{index}", "X-Real-IP": "203.0.113.8"},
        )
        assert failed.status_code == 401
        assert failed.json()["detail"] == "Invalid email or password."
        assert account["password"] not in failed.text
    blocked = _login(
        attacker,
        account["email"],
        account["password"],
        {"X-Forwarded-For": "198.51.100.50, 203.0.113.8"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "Too many requests. Try again later."
    assert "login-" not in blocked.text
    assert calls["count"] == 5
    allowed = _login(owner, account["email"], account["password"], {"X-Forwarded-For": "198.51.100.1"})
    assert allowed.status_code == 200
    assert allowed.json()["user"]["email"] == account["email"]
    assert calls["count"] == 6
    attacker.close()
    owner.close()


def test_forwarded_headers_and_forged_cookies_share_anonymous(monkeypatch, budgets):
    _apply(monkeypatch, login_account=2, login_client_failures=10, login_account_failures=20)
    account = _user("Header Account")
    first = TestClient(app)
    second = TestClient(app)
    second.cookies.set("agentshield_client", "aaaaaaaaaaaaaaaa.bbbbbbbbbbbbbbbb.not-a-mac")
    third = TestClient(app)
    third.cookies.set("agentshield_client", "not-a-cookie")
    assert _login(first, account["email"], "wrong-password-value", {"X-Forwarded-For": "198.51.100.9"}).status_code == 401
    assert _login(second, account["email"], "wrong-password-value", {"X-Real-IP": "203.0.113.10"}).status_code == 401
    blocked = _login(third, account["email"], account["password"], [("X-Forwarded-For", "198.51.100.1"), ("X-Forwarded-For", "203.0.113.2")])
    assert blocked.status_code == 429
    owner = _client()
    assert _login(owner, account["email"], account["password"]).status_code == 200
    first.close()
    second.close()
    third.close()
    owner.close()


def test_email_rotation_stays_on_the_client(monkeypatch, budgets):
    _apply(monkeypatch, login_account=2, login_client_failures=10, login_account_failures=20)
    calls = {"count": 0}
    original = credentials.verify_password

    def counting(password, stored):
        calls["count"] += 1
        return original(password, stored)

    monkeypatch.setattr("app.routes.auth.verify_password", counting)
    client = _client()
    for email in ("one@example.com", "two@example.com"):
        assert _login(client, email, "wrong-password-value").status_code == 401
    blocked = _login(client, "three@example.com", "wrong-password-value")
    assert blocked.status_code == 429
    assert calls["count"] == 2
    client.close()


def test_rotating_clients_do_not_get_unlimited_guesses(monkeypatch, budgets):
    _apply(
        monkeypatch,
        login_account=10,
        login_process=100,
        login_client_failures=2,
        login_account_failures=4,
        login_clean_slots=1,
    )
    account = _user("Distributed Account")
    calls = {"count": 0}
    original = credentials.verify_password

    def counting(password, stored):
        calls["count"] += 1
        return original(password, stored)

    monkeypatch.setattr("app.routes.auth.verify_password", counting)
    returning = _client()
    signed_in = _login(returning, account["email"], account["password"])
    assert signed_in.status_code == 200
    assert "agentshield_prior" in returning.cookies
    logged_out = returning.post("/auth/logout", headers={"X-CSRF-Token": signed_in.json()["csrf_token"]})
    assert logged_out.status_code == 204
    assert returning.cookies.get("agentshield_prior")
    clients = [_client() for _ in range(2)]
    for client in clients:
        assert _login(client, account["email"], "wrong-password-value").status_code == 401
        assert _login(client, account["email"], "wrong-password-value").status_code == 401
        assert _login(client, account["email"], account["password"]).status_code == 429
    assert calls["count"] == 5
    stranger = _client()
    refused = _login(stranger, account["email"], account["password"])
    assert refused.status_code == 429
    assert calls["count"] == 5
    again = _login(returning, account["email"], account["password"])
    assert again.status_code == 200
    assert calls["count"] == 6
    for client in clients:
        client.close()
    stranger.close()
    returning.close()


def test_shared_address_does_not_block_a_different_client(monkeypatch, budgets):
    _apply(monkeypatch)
    first = _user("Shared One")
    second = _user("Shared Two")
    abusive = _client()
    neighbor = _client()
    forwarded = {"X-Forwarded-For": "198.51.100.20"}
    for _ in range(5):
        assert _login(abusive, first["email"], "wrong-password-value", forwarded).status_code == 401
    assert _login(abusive, second["email"], second["password"], forwarded).status_code == 429
    assert _login(neighbor, second["email"], second["password"], forwarded).status_code == 200
    abusive.close()
    neighbor.close()


def test_global_verification_budget_is_shared(monkeypatch, budgets):
    _apply(monkeypatch, login_process=2, login_account=5)
    accounts = [_user(f"Global {index}") for index in range(3)]
    clients = [_client() for _ in range(3)]
    assert _login(clients[0], accounts[0]["email"], accounts[0]["password"]).status_code == 200
    assert _login(clients[1], accounts[1]["email"], accounts[1]["password"]).status_code == 200
    blocked = _login(clients[2], accounts[2]["email"], accounts[2]["password"])
    assert blocked.status_code == 429
    assert accounts[2]["password"] not in blocked.text
    for client in clients:
        client.close()


def test_cooldown_matches_the_window(monkeypatch, budgets):
    _apply(monkeypatch, login_account=1, login_client_failures=10, login_account_failures=20)
    account = _user("Cooldown Account")
    client = _client()
    clock = {"now": 1000.0}
    gate._clock = lambda: clock["now"]
    gate._keys.clear()
    assert _login(client, account["email"], "wrong-password-value").status_code == 401
    blocked = _login(client, account["email"], account["password"])
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "60"
    clock["now"] = 1059.0
    assert _login(client, account["email"], account["password"]).status_code == 429
    clock["now"] = 1060.0
    assert _login(client, account["email"], account["password"]).status_code == 200
    client.close()


def test_failure_cooldown_expires(monkeypatch, budgets):
    _apply(monkeypatch, login_account=10, login_client_failures=2, login_account_failures=20)
    account = _user("Failure Window")
    client = _client()
    clock = {"now": 2000.0}
    gate._clock = lambda: clock["now"]
    gate._keys.clear()
    assert _login(client, account["email"], "wrong-password-value").status_code == 401
    assert _login(client, account["email"], "wrong-password-value").status_code == 401
    blocked = _login(client, account["email"], account["password"])
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "600"
    clock["now"] = 2599.0
    assert _login(client, account["email"], account["password"]).status_code == 429
    clock["now"] = 2600.0
    assert _login(client, account["email"], account["password"]).status_code == 200
    client.close()


def test_rejected_verification_does_not_keep_the_slot(monkeypatch, budgets):
    _apply(monkeypatch, argon_concurrency=1, login_account=5)
    account = _user("Semaphore Account")
    client = _client()
    assert request_limits.verifications.acquire() is True
    refused = _login(client, account["email"], account["password"])
    assert refused.status_code == 429
    assert request_limits.verifications.active == 1
    assert gate.count("login-global", 60) == 0
    request_limits.verifications.release()
    assert _login(client, account["email"], account["password"]).status_code == 200
    assert request_limits.verifications.active == 0
    client.close()


def test_database_error_retracts_the_reservation(monkeypatch, budgets):
    _apply(monkeypatch)
    account = _user("Database Account")
    client = _client()

    def broken(*args, **kwargs):
        raise SQLAlchemyError("database")

    monkeypatch.setattr("app.routes.auth.verify_password", broken)
    failed = _login(client, account["email"], account["password"])
    assert failed.status_code == 503
    assert gate.count("login-global", 60) == 0
    assert request_limits.verifications.active == 0
    monkeypatch.undo()
    _apply(monkeypatch)
    assert _login(client, account["email"], account["password"]).status_code == 200
    client.close()


def test_registration_does_not_spend_the_login_budget(monkeypatch, budgets):
    _apply(monkeypatch, register_account=1, register_process=1, login_account=1)
    setup = TestClient(app)
    account = register_user(setup, "Register Isolation", password=_PASSWORD)
    duplicate = setup.post(
        "/auth/register",
        json={"email": account["email"], "name": "Again", "password": _PASSWORD},
    )
    assert duplicate.status_code == 429
    fresh = setup.post(
        "/auth/register",
        json={"email": "phase5-fresh@example.com", "name": "Fresh", "password": _PASSWORD},
    )
    assert fresh.status_code == 429
    assert _login(setup, account["email"], account["password"]).status_code == 200
    setup.close()


def test_duplicate_registration_stays_a_conflict(monkeypatch, budgets):
    _apply(monkeypatch, register_account=5)
    setup = TestClient(app)
    account = register_user(setup, "Duplicate Account", password=_PASSWORD)
    again = setup.post(
        "/auth/register",
        json={"email": account["email"], "name": "Duplicate Account", "password": _PASSWORD},
    )
    assert again.status_code == 409
    assert again.json()["detail"] == "An account with that email already exists."
    setup.close()


def test_existing_client_cookie_is_not_rotated(monkeypatch, budgets):
    _apply(monkeypatch, login_client_failures=2, login_account=10, login_account_failures=20)
    account = _user("Sticky Client")
    client = _client()
    assert _login(client, account["email"], "wrong-password-value").status_code == 401
    assert _login(client, account["email"], "wrong-password-value").status_code == 401
    again = client.post("/auth/client")
    assert again.status_code == 200
    assert "set-cookie" not in {name.lower() for name in again.headers.keys()}
    assert _login(client, account["email"], account["password"]).status_code == 429
    client.cookies.clear()
    minted = client.post("/auth/client")
    assert minted.status_code == 200
    assert _login(client, account["email"], account["password"]).status_code == 200
    client.close()


def test_client_mint_rate_and_restart_behavior(monkeypatch, budgets):
    _apply(monkeypatch, client_mint_per_minute=2, login_account=1, login_client_failures=10)
    account = _user("Restart Account")
    first = _client()
    second = _client()
    third = TestClient(app)
    refused = third.post("/auth/client")
    assert refused.status_code == 429
    assert "agentshield_client" not in refused.text
    assert _login(first, account["email"], "wrong-password-value").status_code == 401
    assert _login(first, account["email"], account["password"]).status_code == 429
    gate._keys.clear()
    request_limits.verifications.reset()
    assert _login(first, account["email"], account["password"]).status_code == 200
    other = RequestGate()
    assert other.key_count == 0
    assert gate.key_count > 0
    first.close()
    second.close()
    third.close()


def test_prior_marker_does_not_transfer(monkeypatch, budgets):
    _apply(monkeypatch, login_account_failures=1, login_client_failures=5, login_clean_slots=1, login_account=5)
    first = _user("Prior One")
    second = _user("Prior Two")
    owner = _client()
    assert _login(owner, first["email"], first["password"]).status_code == 200
    attacker = _client()
    assert _login(attacker, first["email"], "wrong-password-value").status_code == 401
    stranger = _client()
    stranger.cookies.set("agentshield_prior", owner.cookies.get("agentshield_prior"))
    blocked = _login(stranger, first["email"], first["password"])
    assert blocked.status_code == 429
    other_account = _login(owner, second["email"], second["password"])
    assert other_account.status_code == 200
    owner.close()
    attacker.close()
    stranger.close()


def test_concurrent_account_budget_is_atomic(monkeypatch, budgets):
    _apply(
        monkeypatch,
        login_account=10,
        login_process=100,
        login_client_failures=10,
        login_account_failures=4,
        argon_concurrency=4,
    )
    account = _user("Atomic Budget")
    calls = {"count": 0}
    original = credentials.verify_password
    started = threading.Event()

    def counting(password, stored):
        calls["count"] += 1
        started.set()
        return original(password, stored)

    monkeypatch.setattr("app.routes.auth.verify_password", counting)
    results = []
    clients = []

    def once():
        client = _client()
        clients.append(client)
        results.append(_login(client, account["email"], "wrong-password-value").status_code)

    threads = [threading.Thread(target=once) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert results.count(401) == 4
    assert results.count(429) == 4
    assert calls["count"] == 4
    for client in clients:
        client.close()


def test_concurrent_admission_is_bounded():
    clock = {"now": 0.0}
    limiter = RequestGate(clock=lambda: clock["now"], max_keys=3)
    results = []
    lock = threading.Lock()

    def once():
        reserved = limiter.reserve([("shared", 5, 60)])
        with lock:
            results.append(isinstance(reserved, float))

    threads = [threading.Thread(target=once) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(False) == 5
    assert not isinstance(limiter.reserve([("one", 1, 60)]), float)
    assert not isinstance(limiter.reserve([("two", 1, 60)]), float)
    refused = limiter.reserve([("three", 1, 60)])
    assert isinstance(refused, float)
    assert limiter.key_count <= 3


def test_authentication_invariants(monkeypatch, budgets):
    _apply(monkeypatch)
    account = _user("Invariant Account")
    client = _client()
    wrong = _login(client, account["email"], "wrong-password-value")
    assert wrong.status_code == 401
    assert "agentshield_session" not in wrong.headers.get("set-cookie", "")
    unknown = _login(client, "missing-phase5@example.com", account["password"])
    assert unknown.status_code == 401
    assert unknown.json()["detail"] == wrong.json()["detail"]
    signed = _login(client, account["email"].upper(), account["password"])
    assert signed.status_code == 200
    assert account["password"] not in signed.text
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    rejected = client.post("/auth/logout")
    assert rejected.status_code == 403
    assert client.get("/dashboard").status_code == 200
    logged_out = client.post("/auth/logout", headers={"X-CSRF-Token": signed.json()["csrf_token"]})
    assert logged_out.status_code == 204
    assert client.get("/dashboard").status_code == 401
    assert client.cookies.get("agentshield_client")
    client.close()
