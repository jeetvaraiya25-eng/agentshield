"""Body caps, secret-safe validation, and action-list pages."""

import asyncio

from fastapi.testclient import TestClient

from app.database import models  # noqa: F401
from app.database.connection import Base, engine
from app.main import app
from app.security.body_limit import BodyLimitMiddleware
from tests.auth_helpers import bearer, csrf_headers, register_user

assert engine is not None
Base.metadata.create_all(engine)

client = TestClient(app)


def test_chunked_and_misleading_bodies_are_rejected():
    async def run():
        seen = {"called": False}

        async def application(scope, receive, send):
            seen["called"] = True
            message = await receive()
            assert message["body"] == b"{}"
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        middleware = BodyLimitMiddleware(application)

        async def oversized():
            yield {"type": "http.request", "body": b"x" * 600, "more_body": True}
            yield {"type": "http.request", "body": b"y" * 500, "more_body": False}

        chunks = oversized()

        async def receive_chunks():
            return await chunks.__anext__()

        status = {}

        async def send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]

        await middleware(
            {"type": "http", "method": "POST", "path": "/actions/not-an-id/execute", "headers": []},
            receive_chunks,
            send,
        )
        assert status["code"] == 413
        assert seen["called"] is False

        async def receive_small():
            return {"type": "http.request", "body": b"{}", "more_body": False}

        await middleware(
            {
                "type": "http",
                "method": "POST",
                "path": "/auth/login",
                "headers": [(b"content-length", b"1000000")],
            },
            receive_small,
            send,
        )
        assert status["code"] == 413

        await middleware(
            {
                "type": "http",
                "method": "POST",
                "path": "/auth/login",
                "headers": [(b"content-encoding", b"gzip")],
            },
            receive_small,
            send,
        )
        assert status["code"] == 415

    asyncio.run(run())


def test_validation_errors_do_not_echo_secrets_and_pages_are_stable():
    account = register_user(client, "Page Owner")
    rejected = client.post(
        "/auth/register",
        json={"email": "not-an-email", "name": "Person", "password": "page-secret-password"},
    )
    assert rejected.status_code == 422
    assert "page-secret-password" not in rejected.text
    created = client.post("/agents", json={"name": "pager"}, headers=csrf_headers(account["csrf_token"]))
    assert created.status_code == 201, created.text
    agent_id = created.json()["id"]
    api_key = created.json()["api_key"]
    client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "allow", "tool": "email", "action": "send", "effect": "ALLOW"},
        headers=csrf_headers(account["csrf_token"]),
    )
    identifiers = []
    for index in range(3):
        response = client.post(
            "/actions",
            json={
                "agent_id": agent_id,
                "tool": "email",
                "action": "send",
                "arguments": {"to": "person@example.com", "subject": "Hello", "body": str(index)},
            },
            headers=bearer(api_key),
        )
        assert response.status_code == 201, response.text
        identifiers.append(response.json()["id"])
    first = client.get(f"/actions/agent/{agent_id}", params={"limit": 1, "offset": 0})
    second = client.get(f"/actions/agent/{agent_id}", params={"limit": 1, "offset": 1})
    assert first.headers["x-total-count"] == "3"
    assert first.headers["x-limit"] == "1"
    assert first.json()[0]["id"] == identifiers[-1]
    assert second.json()[0]["id"] == identifiers[-2]
    too_deep = {"value": "ok"}
    for _ in range(9):
        too_deep = {"nested": too_deep}
    deep = client.post(
        "/actions",
        json={"agent_id": agent_id, "tool": "email", "action": "send", "arguments": too_deep},
        headers=bearer(api_key),
    )
    assert deep.status_code == 422
    assert "ok" not in deep.text
    followed = client.get(f"/actions/agent/{agent_id}", params={"limit": 1, "cursor": first.headers["x-next-cursor"]})
    assert followed.status_code == 200, followed.text
    assert followed.json()[0]["id"] == second.json()[0]["id"]
    beyond = client.get(f"/actions/agent/{agent_id}", params={"offset": 10001})
    assert beyond.status_code == 422
    leaked = client.post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": "email",
            "action": "send",
            "arguments": {"note": "bearer-secret-argument"},
        },
        headers={"Authorization": "Bearer bearer-secret-argument"},
    )
    assert leaked.status_code == 401
    assert "bearer-secret-argument" not in leaked.text
    long_password = "secret-password-" + ("Z" * 180)
    too_long = client.post(
        "/auth/register",
        json={"email": "person@example.com", "name": "Person", "password": long_password},
    )
    assert too_long.status_code == 422
    assert long_password not in too_long.text
    bad_cursor = client.get(f"/actions/agent/{agent_id}", params={"cursor": "argument-secret-token"})
    assert bad_cursor.status_code == 422
    assert "argument-secret-token" not in bad_cursor.text
