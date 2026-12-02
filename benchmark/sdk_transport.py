"""In-process transport for the real SDK.

The transport runs the ASGI application. When withhold_execute is set, it then
raises a read timeout so the SDK can treat the execute call as uncertain.
"""

from __future__ import annotations

import asyncio

import httpx


class CountingTransport(httpx.BaseTransport):
    """Call an ASGI app without opening a socket, and count execute POSTs."""

    def __init__(self, app: object, *, withhold_execute: bool = False) -> None:
        self.app = app
        self.withhold_execute = withhold_execute
        self.calls: list[tuple[str, str]] = []
        self.execute_posts = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path.endswith("/execute"):
            self.execute_posts += 1
        status, headers, body = asyncio.run(_invoke(self.app, request))
        if self.withhold_execute and request.method == "POST" and request.url.path.endswith("/execute"):
            raise httpx.ReadTimeout("The benchmark withheld the execution response.")
        return httpx.Response(status, headers=headers, content=body)

    def close(self) -> None:
        return None


async def _invoke(app: object, request: httpx.Request) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
    body = request.content
    sent = False
    status_code = 500
    response_headers: list[tuple[bytes, bytes]] = []
    parts: list[bytes] = []

    async def receive() -> dict:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict) -> None:
        nonlocal status_code, response_headers
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            response_headers = [(key, value) for key, value in message.get("headers", [])]
        elif message["type"] == "http.response.body":
            parts.append(message.get("body", b""))

    raw_path = request.url.raw_path
    if isinstance(raw_path, str):
        raw_path = raw_path.encode("ascii")
    query = request.url.query
    if isinstance(query, str):
        query = query.encode("ascii")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": request.method,
        "headers": [(key.lower(), value) for key, value in request.headers.raw],
        "scheme": request.url.scheme,
        "path": request.url.path,
        "raw_path": raw_path.split(b"?", 1)[0],
        "query_string": query,
        "server": (request.url.host, request.url.port or 80),
        "client": ("127.0.0.1", 123),
        "root_path": "",
    }
    await app(scope, receive, send)
    return status_code, response_headers, b"".join(parts)
