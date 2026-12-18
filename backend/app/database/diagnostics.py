"""Optional sanitized database notes.

The recorder stays empty unless AGENTSHIELD_DB_DIAGNOSTIC=1. It stores an
exception class, a SQLSTATE, a phase name, and pool counts. It does not store
SQL text, connection strings, or query arguments.
"""

from __future__ import annotations

import os

_ENABLED = os.environ.get("AGENTSHIELD_DB_DIAGNOSTIC") == "1"
_MAX = 400
_NOTES: list[dict[str, str]] = []
_FIELDS = {
    "error_class",
    "sqlstate",
    "category",
    "pool_class",
    "checked_out",
    "pool_size",
    "overflow",
    "action_id",
    "execution_status",
    "simulator",
    "http_status",
}


def enabled() -> bool:
    return _ENABLED


def note(phase: str, **fields: object) -> None:
    """Append one bounded note. Unknown fields are ignored.

    The investigation cap is larger so a full local matrix can be retained.
    It is active only when AGENTSHIELD_INVESTIGATION=1. The default cap is unchanged.
    """
    if not _ENABLED:
        return
    limit = 20000 if os.environ.get("AGENTSHIELD_INVESTIGATION") == "1" else _MAX
    if len(_NOTES) >= limit:
        return
    item = {"phase": phase[:40]}
    for key, value in fields.items():
        if key not in _FIELDS or value is None:
            continue
        text = str(value)
        if "://" in text or len(text) > 80:
            continue
        item[key] = text
    _NOTES.append(item)


def snapshot() -> list[dict[str, str]]:
    return list(_NOTES)


def sqlstate(exc: BaseException) -> str | None:
    """Return a five-character SQLSTATE when the driver exposed one."""
    origin = getattr(exc, "orig", None)
    for source in (origin, exc):
        if source is None:
            continue
        for attr in ("sqlstate", "pgcode"):
            code = getattr(source, attr, None)
            if isinstance(code, str) and len(code) == 5 and code.isalnum():
                return code
    return None


def category(exc: BaseException) -> str:
    """A fixed category. The exception text is not part of it."""
    code = sqlstate(exc)
    if code == "57014":
        return "statement_timeout"
    if code == "55P03":
        return "lock_timeout"
    if code is not None and code.startswith("08"):
        return "connection"
    name = type(exc).__name__
    if "Timeout" in name:
        return "pool_timeout"
    if "Operational" in name:
        return "operational"
    return "database"


def pool_facts(engine) -> dict[str, str]:
    """Pool class and counts. NullPool does not report a size."""
    pool = getattr(engine, "pool", None)
    facts = {"pool_class": type(pool).__name__ if pool is not None else "missing"}
    for key, method in (("checked_out", "checkedout"), ("pool_size", "size"), ("overflow", "overflow")):
        function = getattr(pool, method, None)
        if not callable(function):
            continue
        try:
            facts[key] = str(function())
        except Exception:
            continue
    return facts
