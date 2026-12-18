"""Run the synchronous SDK against a local HTTP server.

This file is a subprocess harness. The test process blocks non-database
sockets, so the server and the SDK client both live here.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import tempfile
import threading
import time
import uuid
from pathlib import Path

_DIRECTORY = Path(tempfile.mkdtemp(prefix="agentshield-live-sdk-"))
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///" + (_DIRECTORY / "live.sqlite").resolve().as_posix()
os.environ["API_KEY_PEPPER"] = "live-sdk-pepper-not-a-secret"
os.environ["ENVIRONMENT"] = "development"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["SUPABASE_URL"] = ""
os.environ["SUPABASE_KEY"] = ""
os.environ["GEMINI_ENABLED"] = "false"
os.environ["GEMINI_API_KEY"] = ""
os.environ["REQUEST_LIMIT_PROFILE"] = "test"

import httpx
import uvicorn
from fastapi.testclient import TestClient

from agentshield import AgentShield, ExecutionConflict, UncertainExecution, UnknownOutcome
from app.database.connection import Base, engine
from app.main import app
from app.security import executor
from app.tools.registry import UncertainToolOutcome

assert engine is not None
Base.metadata.create_all(engine)
_REAL_INVOKE = executor.invoke
_SERVERS: list[tuple[uvicorn.Server, threading.Thread]] = []


class Counted:
    def __init__(self, application) -> None:
        self.application = application
        self.execute_posts = 0

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get("method") == "POST" and str(scope.get("path", "")).endswith("/execute"):
            self.execute_posts += 1
        await self.application(scope, receive, send)


class DropExecuteResponse(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport) -> None:
        self.inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self.inner.handle_request(request)
        if request.method == "POST" and request.url.path.endswith("/execute"):
            raise httpx.ReadError("lost response")
        return response

    def close(self) -> None:
        self.inner.close()


def _port() -> int:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    number = probe.getsockname()[1]
    probe.close()
    return number


def _serve(application):
    port = _port()
    server = uvicorn.Server(uvicorn.Config(application, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    _SERVERS.append((server, thread))
    thread.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.2)
            return server, port
        except httpx.HTTPError:
            time.sleep(0.05)
    server.should_exit = True
    raise RuntimeError("live_server_did_not_start")


def _prepare(client: TestClient) -> tuple[str, str, str]:
    email = f"live-{uuid.uuid4()}@example.com"
    registered = client.post("/auth/register", json={"email": email, "name": "Live SDK", "password": "correct-horse-1"})
    assert registered.status_code == 201
    csrf = registered.json()["csrf_token"]
    created = client.post("/agents", json={"name": "live-agent"}, headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201
    agent_id = created.json()["id"]
    api_key = created.json()["api_key"]
    policy = client.post(
        "/policies",
        json={"agent_id": agent_id, "name": "allow-email", "tool": "email", "action": "send", "effect": "ALLOW"},
        headers={"X-CSRF-Token": csrf},
    )
    assert policy.status_code == 201
    submitted = client.post(
        "/actions",
        json={
            "agent_id": agent_id,
            "tool": "email",
            "action": "send",
            "arguments": {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
        },
        headers={"Authorization": f"Bearer {api_key}"},
    )
    assert submitted.status_code == 201
    return agent_id, api_key, submitted.json()["id"]


def uncertain_once() -> dict:
    calls = {"n": 0}

    def uncertain(*args, **kwargs):
        calls["n"] += 1
        raise UncertainToolOutcome()

    executor.invoke = uncertain
    counted = Counted(app)
    with TestClient(app) as client:
        agent_id, api_key, action_id = _prepare(client)
    server, port = _serve(counted)
    try:
        before = counted.execute_posts
        base = f"http://127.0.0.1:{port}"
        with AgentShield(api_key, base, agent_id=agent_id) as sdk:
            error = None
            try:
                sdk.execute(action_id)
            except UnknownOutcome as exc:
                error = type(exc).__name__
                status_code = exc.status_code
            else:
                status_code = None
            inspected = sdk.status(action_id).execution_status
        with AgentShield(api_key, base, agent_id=agent_id) as sdk:
            conflict = None
            try:
                sdk.execute(action_id)
            except ExecutionConflict:
                conflict = "ExecutionConflict"
        return {
            "scenario": "uncertain_503",
            "sdk_error": error,
            "status_code": status_code,
            "execute_posts_for_first_call": counted.execute_posts - before - (1 if conflict else 0),
            "execute_posts_total": counted.execute_posts - before,
            "status_after": inspected,
            "repeat_error": conflict,
            "simulator_calls": calls["n"],
        }
    finally:
        server.should_exit = True


def lost_response() -> dict:
    calls = {"n": 0}

    def once(*args, **kwargs):
        calls["n"] += 1
        return _REAL_INVOKE(*args, **kwargs)

    executor.invoke = once
    counted = Counted(app)
    with TestClient(app) as client:
        agent_id, api_key, action_id = _prepare(client)
    server, port = _serve(counted)
    try:
        base = f"http://127.0.0.1:{port}"
        with AgentShield(api_key, base, agent_id=agent_id, _transport=DropExecuteResponse(httpx.HTTPTransport())) as sdk:
            lost = None
            try:
                sdk.execute(action_id)
            except UncertainExecution:
                lost = "UncertainExecution"
        with AgentShield(api_key, base, agent_id=agent_id) as sdk:
            conflict = None
            try:
                sdk.execute(action_id)
            except ExecutionConflict:
                conflict = "ExecutionConflict"
            inspected = sdk.status(action_id).execution_status
        return {
            "scenario": "lost_response",
            "sdk_error": lost,
            "repeat_error": conflict,
            "status_after": inspected,
            "simulator_calls": calls["n"],
            "execute_posts": counted.execute_posts,
        }
    finally:
        server.should_exit = True


def _cleanup() -> None:
    for server, _thread in _SERVERS:
        server.should_exit = True
    for _server, thread in _SERVERS:
        thread.join(timeout=5)
    shutil.rmtree(_DIRECTORY, ignore_errors=True)


def main() -> int:
    try:
        report = {"results": [uncertain_once(), lost_response()]}
        print(json.dumps(report))
        return 0
    finally:
        _cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
