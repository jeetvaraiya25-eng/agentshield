"""Synchronous in-process transport for the FastAPI app.

httpx.ASGITransport is asynchronous. This adapter drives the same ASGI app on
the calling thread so the synchronous AgentShield client can use it.
"""

import asyncio

import httpx


class SyncAppTransport(httpx.BaseTransport):
    """Call an ASGI app without opening a socket."""

    def __init__(self, app: object, *, withhold_execute: bool = False) -> None:
        self.app = app
        self.withhold_execute = withhold_execute
        self.calls: list[tuple[str, str]] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        status, headers, body = asyncio.run(_invoke(self.app, request))
        if self.withhold_execute and request.method == "POST" and request.url.path.endswith("/execute"):
            raise httpx.ReadTimeout("The test withheld the execution response.")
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

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": request.method,
        "headers": [(key.lower(), value) for key, value in request.headers.raw],
        "scheme": request.url.scheme,
        "path": request.url.path,
        "raw_path": request.url.raw_path.split(b"?", 1)[0],
        "query_string": request.url.query,
        "server": (request.url.host, request.url.port or 80),
        "client": ("127.0.0.1", 123),
        "root_path": "",
    }
    await app(scope, receive, send)
    return status_code, response_headers, b"".join(parts)
