"""Fail closed when the authorization schema is not compatible.

Every authorization, execution, approval decision, and `/ready` request probes
the live schema. A previous success is not reused. `/health` does not call
this module.

The probe checks the policy columns and that `policies_limit_insert` is an
enabled BEFORE INSERT row trigger on `policies`, calling
`agentshield_reject_policy_overflow`. On PostgreSQL the function must lock the
agent row and reject a count of 100 or more. A disabled trigger, a trigger on
another table, or a function that no longer contains that guard is not ready.

The probe does not hold a lock until the request finishes. A migration
operator who changes the trigger after this check and before a later statement
can still affect that statement. The runtime role cannot disable the trigger
or replace the function. This process does not migrate.
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

_REQUIRED_COLUMNS = frozenset({"semantics_version", "conditions", "revision"})
_TRIGGER = "policies_limit_insert"
_FUNCTION = "agentshield_reject_policy_overflow"
# ROW | BEFORE | INSERT. Extra event bits would not match the migration.
_BEFORE_INSERT_ROW = 7
_SQLITE_MARKERS = ("before insert", "on policies", "policy_limit", "agent_id", "count(", ">= 100")
_POSTGRES_MARKERS = ("policy_limit", "agent_id", "count(", ">= 100", "for update")


def clear_schema_readiness_cache() -> None:
    """Retained for tests. Successful checks are not cached."""
    return None


def require_authorization_schema(db: Session) -> None:
    """Refuse the request when the schema is missing or not compatible."""
    if schema_ready(db):
        return
    try:
        db.rollback()
    except SQLAlchemyError:
        pass
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


def schema_ready(db: Session) -> bool:
    """True only when this call sees a compatible policy schema."""
    try:
        return _probe(db)
    except SQLAlchemyError:
        try:
            db.rollback()
        except SQLAlchemyError:
            pass
        return False


def _probe(db: Session) -> bool:
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        columns = set(
            db.execute(text("SELECT name FROM pragma_table_info('policies')")).scalars().all()
        )
        row = db.execute(
            text(
                "SELECT tbl_name, sql FROM sqlite_master "
                "WHERE type = 'trigger' AND name = :name"
            ),
            {"name": _TRIGGER},
        ).one_or_none()
        if row is None:
            return False
        table_name, definition = row
        return _REQUIRED_COLUMNS.issubset(columns) and _sqlite_trigger_ok(table_name, definition)
    columns = set(
        db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'policies' "
                "AND column_name IN ('semantics_version', 'conditions', 'revision')"
            )
        ).scalars().all()
    )
    rows = db.execute(
        text(
            "SELECT c.relname, t.tgenabled, t.tgtype, p.proname, p.prosecdef, p.prosrc "
            "FROM pg_trigger t "
            "JOIN pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "JOIN pg_proc p ON p.oid = t.tgfoid "
            "WHERE t.tgname = :name AND NOT t.tgisinternal AND n.nspname = current_schema()"
        ),
        {"name": _TRIGGER},
    ).all()
    return columns == _REQUIRED_COLUMNS and _postgres_trigger_ok(rows)


def _sqlite_trigger_ok(table_name: object, definition: object) -> bool:
    if table_name != "policies" or not isinstance(definition, str):
        return False
    folded = " ".join(definition.casefold().split())
    return all(marker in folded for marker in _SQLITE_MARKERS)


def _postgres_trigger_ok(rows: list) -> bool:
    matched = [
        row
        for row in rows
        if row[0] == "policies"
        and row[1] in {"O", "A"}
        and row[2] == _BEFORE_INSERT_ROW
        and row[3] == _FUNCTION
        and row[4] is False
        and _function_body_ok(row[5])
    ]
    return len(matched) == 1 and len(rows) == 1


def _function_body_ok(source: object) -> bool:
    if not isinstance(source, str):
        return False
    folded = " ".join(source.casefold().split())
    return all(marker in folded for marker in _POSTGRES_MARKERS)
