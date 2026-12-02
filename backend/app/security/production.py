"""Fail-closed checks for a production process.

These checks parse configuration. They do not open a database connection and
they do not include the rejected secret or connection string in the error.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_TEST_PEPPERS = {
    "test-pepper-not-a-secret",
    "pg-integration-pepper-not-a-secret",
    "benchmark-pepper-not-a-secret",
    "replace-with-a-long-random-string",
}
class ProductionConfigurationError(ValueError):
    """Raised before a production process is allowed to connect."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def validate_production(settings) -> None:
    """Reject an incomplete or unsafe production configuration."""
    if str(getattr(settings, "environment", "")).strip().lower() != "production":
        return
    pepper = str(getattr(settings, "api_key_pepper", "")).strip()
    if len(pepper) < 32 or pepper in _TEST_PEPPERS:
        raise ProductionConfigurationError("production_pepper_rejected")
    if os.environ.get("REQUEST_LIMIT_PROFILE") == "test":
        raise ProductionConfigurationError("production_rate_profile_rejected")
    _require_verified_tls(str(getattr(settings, "database_url", "")))
    if trusted_root_certificate() is None:
        raise ProductionConfigurationError("production_tls_rejected")
    _require_explicit_origins(str(getattr(settings, "cors_origins", "")))
    choice = str(getattr(settings, "cookie_samesite", "")).strip().lower()
    if choice not in {"lax", "strict", "none"}:
        raise ProductionConfigurationError("production_cookie_rejected")


def trusted_root_certificate() -> str | None:
    """Return the absolute PGSSLROOTCERT path, or None when it is not usable.

    ``system`` is rejected because the operating-system store did not verify the
    Supabase pooler. The database URL is not consulted.
    """
    raw = os.environ.get("PGSSLROOTCERT", "").strip()
    if not raw or raw.lower() == "system" or "://" in raw or any(character in raw for character in "\n\r\x00"):
        return None
    path = Path(raw)
    if not path.is_absolute() or not path.is_file():
        return None
    try:
        header = path.read_text(encoding="utf-8", errors="replace")[:4096]
    except OSError:
        return None
    if "-----BEGIN CERTIFICATE-----" not in header:
        return None
    return str(path)


def _require_verified_tls(url: str) -> None:
    raw = url.strip()
    if not raw or raw.lower().startswith("sqlite"):
        raise ProductionConfigurationError("production_database_rejected")
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in {"postgresql", "postgresql+psycopg", "postgres"}:
        raise ProductionConfigurationError("production_database_rejected")
    if not parsed.hostname or parsed.username is None or not parsed.password or not parsed.path.strip("/"):
        raise ProductionConfigurationError("production_database_rejected")
    # libpq keeps the last repeated key, and parameter names are case-insensitive.
    # A second sslmode, or a hostaddr beside the verified host, can defeat verify-full.
    folded: dict[str, list[str]] = {}
    for key, values in parse_qs(parsed.query, keep_blank_values=True).items():
        folded.setdefault(key.lower(), []).extend(values)
    if set(folded) != {"sslmode"}:
        raise ProductionConfigurationError("production_tls_rejected")
    modes = [item.strip().lower() for item in folded["sslmode"]]
    if modes != ["verify-full"]:
        raise ProductionConfigurationError("production_tls_rejected")


def _require_explicit_origins(raw: str) -> None:
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    for origin in origins:
        parsed = urlparse(origin)
        if origin == "*" or "*" in origin or parsed.scheme != "https" or not parsed.hostname:
            raise ProductionConfigurationError("production_origin_rejected")
        if parsed.path not in {"", "/"} or parsed.username or parsed.password or parsed.query:
            raise ProductionConfigurationError("production_origin_rejected")
