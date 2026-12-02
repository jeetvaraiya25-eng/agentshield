"""Session timeout checks for the local PostgreSQL test database.

These tests are skipped unless this file is run as an explicit PostgreSQL
test. They do not connect to Supabase and do not write application rows.
"""

import os
import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

if not os.environ.get("TEST_DATABASE_URL", "").strip():
    pytest.skip(
        "PostgreSQL timeout tests are opt-in. Set TEST_DATABASE_URL to the local agentshield_test database.",
        allow_module_level=True,
    )

from app.config import settings
from app.database.connection import engine_for_url
from app.database.diagnostics import sqlstate

_PROBE = "agentshield_phase19b_timeout_probe"


def _timeouts(connection) -> dict[str, str]:
    rows = connection.execute(
        text("SELECT name, setting FROM pg_settings WHERE name IN ('statement_timeout', 'lock_timeout')")
    ).all()
    return {name: setting for name, setting in rows}


def test_configured_timeouts_survive_commit_rollback_reuse_and_invalidation():
    engine = engine_for_url(settings.database_url)
    try:
        with engine.connect() as connection:
            assert _timeouts(connection) == {"statement_timeout": "10000", "lock_timeout": "3000"}
            connection.execute(text("SELECT 1"))
            connection.commit()
            assert _timeouts(connection) == {"statement_timeout": "10000", "lock_timeout": "3000"}
            connection.rollback()
            assert _timeouts(connection) == {"statement_timeout": "10000", "lock_timeout": "3000"}
            connection.invalidate()
            connection.rollback()
            assert _timeouts(connection) == {"statement_timeout": "10000", "lock_timeout": "3000"}
        with engine.connect() as reused:
            assert _timeouts(reused) == {"statement_timeout": "10000", "lock_timeout": "3000"}
    finally:
        engine.dispose()


def test_statement_and_lock_timeouts_cancel_controlled_local_operations(monkeypatch):
    monkeypatch.setattr(settings, "db_statement_timeout_seconds", 1)
    monkeypatch.setattr(settings, "db_lock_timeout_seconds", 3)
    engine = engine_for_url(settings.database_url)
    first = engine.connect()
    try:
        first.execute(text(f"DROP TABLE IF EXISTS {_PROBE}"))
        first.execute(text(f"CREATE TABLE {_PROBE} (id integer primary key)"))
        first.commit()
        started = time.monotonic()
        with pytest.raises(SQLAlchemyError) as statement:
            first.execute(text("SELECT pg_sleep(5)"))
        statement_elapsed = time.monotonic() - started
        assert sqlstate(statement.value) == "57014"
        assert statement_elapsed < 4
        first.rollback()
        assert _timeouts(first) == {"statement_timeout": "1000", "lock_timeout": "3000"}
        monkeypatch.setattr(settings, "db_statement_timeout_seconds", 5)
        monkeypatch.setattr(settings, "db_lock_timeout_seconds", 1)
        first.close()
        first = engine.connect()
        assert _timeouts(first) == {"statement_timeout": "5000", "lock_timeout": "1000"}
        first.execute(text(f"LOCK TABLE {_PROBE} IN ACCESS EXCLUSIVE MODE"))
        second = engine.connect()
        try:
            started = time.monotonic()
            with pytest.raises(SQLAlchemyError) as locked:
                second.execute(text(f"LOCK TABLE {_PROBE} IN ACCESS EXCLUSIVE MODE"))
            lock_elapsed = time.monotonic() - started
            assert sqlstate(locked.value) == "55P03"
            assert lock_elapsed < 4
            second.rollback()
        finally:
            second.close()
        first.rollback()
    finally:
        try:
            first.rollback()
            first.execute(text(f"DROP TABLE IF EXISTS {_PROBE}"))
            first.commit()
        finally:
            first.close()
            engine.dispose()
