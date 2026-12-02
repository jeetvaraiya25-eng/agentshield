"""Validate the explicit local PostgreSQL URL. This module does not open a connection."""

from __future__ import annotations

import os
from urllib.parse import urlparse

from benchmark.isolation import IsolationError


_HOSTS = {"127.0.0.1", "localhost"}
APPLICATION_TABLES = (
    "users",
    "agents",
    "policies",
    "action_requests",
    "approvals",
    "audit_logs",
    "agent_credentials",
    "user_sessions",
    "benchmark_results",
)


def explicit_postgres_url() -> str:
    """Read BENCHMARK_POSTGRES_URL. Do not fall back to DATABASE_URL or backend/.env."""
    if "BENCHMARK_POSTGRES_URL" not in os.environ:
        raise IsolationError("missing_postgres_url")
    return validate_postgres_url(os.environ.get("BENCHMARK_POSTGRES_URL"))


def validate_postgres_url(url: str | None) -> str:
    """Accept only the local agentshield_test database. Errors do not include the URL."""
    if url is None or not str(url).strip():
        raise IsolationError("missing_postgres_url")
    raw = str(url).strip()
    if any(character.isspace() for character in raw):
        raise IsolationError("unrecognized_option")
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    database = parsed.path.lstrip("/").split("/", 1)[0]
    searchable = " ".join((parsed.scheme, host, database, parsed.query, parsed.fragment)).lower()
    if "supabase" in searchable:
        raise IsolationError("supabase_url")
    if parsed.scheme not in {"postgresql", "postgresql+psycopg"}:
        raise IsolationError("invalid_scheme")
    if parsed.query or parsed.fragment or parsed.params:
        raise IsolationError("unrecognized_option")
    if host not in _HOSTS:
        raise IsolationError("remote_host")
    if parsed.port != 5433:
        raise IsolationError("unexpected_port")
    if database != "agentshield_test":
        raise IsolationError("unexpected_database")
    if parsed.username != "agentshield":
        raise IsolationError("unexpected_user")
    if not parsed.password:
        raise IsolationError("missing_password")
    if parsed.scheme == "postgresql":
        return "postgresql+psycopg://" + raw.removeprefix("postgresql://")
    return raw


def require_empty_counts(counts: dict[str, int]) -> None:
    """Refuse a database that already contains application rows or an unexpected table set."""
    if set(counts) != set(APPLICATION_TABLES):
        raise IsolationError("unexpected_table_set")
    if any(counts[name] != 0 for name in APPLICATION_TABLES):
        raise IsolationError("nonempty_database", {"table_counts": dict(counts)})


def urls_match(left: str, right: str) -> bool:
    """Compare two URLs without putting either one into an error."""
    return bool(left) and left == right and left.startswith("postgresql+psycopg://")
