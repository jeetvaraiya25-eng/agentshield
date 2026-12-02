"""Reject large request bodies before the route reads them.

The limit counts bytes already received. A Content-Length header is not trusted
on its own. Chunked bodies stop at the same cap. This does not decode gzip.
"""

from __future__ import annotations

GENERAL_LIMIT = 64 * 1024
EMPTY_ROUTE_LIMIT = 1024


class BodyLimitMiddleware:
    """ASGI middleware. GET, HEAD, OPTIONS, and DELETE are not buffered."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or scope.get("method") in {"GET", "HEAD", "OPTIONS", "DELETE"}:
            await self.app(scope, receive, send)
            return
        limit = _limit(scope.get("path", ""))
        headers = {key.decode("latin1").lower(): value.decode("latin1") for key, value in scope.get("headers", [])}
        encoding = headers.get("content-encoding", "").strip().lower()
        if encoding and encoding != "identity":
            await _reply(send, 415, "This request encoding is not supported.")
            return
        declared = headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    await _reply(send, 413, "The request body is too large.")
                    return
            except ValueError:
                await _reply(send, 400, "The request headers are invalid.")
                return
        payload = bytearray()
        while True:
            message = await receive()
            if message["type"] != "http.request":
                continue
            payload.extend(message.get("body", b""))
            if len(payload) > limit:
                while message.get("more_body"):
                    message = await receive()
                await _reply(send, 413, "The request body is too large.")
                return
            if not message.get("more_body", False):
                break
        body = bytes(payload)
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return {"type": "http.request", "body": b"", "more_body": False}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


def _limit(path: str) -> int:
    trimmed = path.rstrip("/")
    if trimmed.endswith("/execute") or trimmed.endswith("/explain"):
        return EMPTY_ROUTE_LIMIT
    return GENERAL_LIMIT


async def _reply(send, status_code: int, detail: str) -> None:
    body = ('{"detail":"' + detail + '"}').encode()
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
