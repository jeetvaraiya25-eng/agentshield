"""Response headers that do not depend on a client-supplied forwarding header.

Strict-Transport-Security is sent only when the process is marked production.
That assumes HTTPS is terminated by the deployment edge. The application does
not trust X-Forwarded-Proto to decide.
"""

from app.config import settings


class SecurityHeadersMiddleware:
    """Add a small fixed set of headers to every response, including errors."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {key.lower() for key, _value in headers}
                for key, value in _header_pairs():
                    if key not in present:
                        headers.append((key, value))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _header_pairs() -> list[tuple[bytes, bytes]]:
    pairs = [
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
        (b"x-frame-options", b"DENY"),
        (b"cache-control", b"no-store"),
    ]
    if settings.environment.strip().lower() == "production":
        pairs.append((b"strict-transport-security", b"max-age=15552000; includeSubDomains"))
    return pairs
