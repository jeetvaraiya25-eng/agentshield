"""Upgrade and downgrade of policy condition columns on a populated database."""

import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.security.policy_migration import UnsafePolicyDowngrade, downgrade_policy_conditions, upgrade_policy_conditions

_OLD_POLICY = """
CREATE TABLE policies (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tool TEXT,
    action TEXT,
    effect TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,
    enabled BOOLEAN NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
)
"""


def _sqlite_populated():
    path = Path(tempfile.mkdtemp()) / "policies.sqlite"
    engine = create_engine(f"sqlite+pysqlite:///{path}")
    with engine.begin() as connection:
        connection.exec_driver_sql(_OLD_POLICY)
        connection.exec_driver_sql(
            "INSERT INTO policies (id, agent_id, name, effect, priority, enabled, created_at) "
            "VALUES ('legacy', 'agent', 'Legacy allow', 'ALLOW', 1, 1, '2026-01-01')"
        )
    return engine


def test_sqlite_upgrade_preserves_the_legacy_row_and_refuses_an_unsafe_downgrade():
    engine = _sqlite_populated()
    with engine.begin() as connection:
        upgrade_policy_conditions(connection)
        row = connection.exec_driver_sql(
            "SELECT effect, priority, semantics_version, conditions FROM policies WHERE id = 'legacy'"
        ).one()
        assert row[0] == "ALLOW"
        assert row[1] == 1
        assert int(row[2]) == 1
        connection.exec_driver_sql(
            "INSERT INTO policies (id, agent_id, name, effect, priority, enabled, created_at, semantics_version, conditions) "
            "VALUES ('cap', 'agent', 'Cap', 'BLOCK', 10, 1, '2026-01-02', 2, '[{\"field\":\"amount\"}]')"
        )
    with engine.begin() as connection:
        with pytest.raises(UnsafePolicyDowngrade):
            downgrade_policy_conditions(connection)
        connection.exec_driver_sql("DELETE FROM policies WHERE id = 'cap'")
        downgrade_policy_conditions(connection)
        columns = {item[1] for item in connection.exec_driver_sql("PRAGMA table_info(policies)")}
        assert "semantics_version" not in columns
        assert "conditions" not in columns
        assert "revision" not in columns


def test_sqlite_upgrade_is_repeatable_and_a_failed_insert_rolls_back():
    engine = _sqlite_populated()
    with engine.begin() as connection:
        upgrade_policy_conditions(connection)
        upgrade_policy_conditions(connection)
        nested = connection.begin_nested()
        connection.exec_driver_sql(
            "INSERT INTO policies (id, agent_id, name, effect, priority, enabled, created_at, semantics_version, conditions) "
            "VALUES ('temp', 'agent', 'Temp', 'BLOCK', 10, 1, '2026-01-03', 2, '[{\"field\":\"amount\"}]')"
        )
        nested.rollback()
        remaining = connection.exec_driver_sql("SELECT COUNT(*) FROM policies WHERE id = 'temp'").scalar()
        assert remaining == 0
        legacy = connection.exec_driver_sql(
            "SELECT id, effect, semantics_version, revision FROM policies WHERE id = 'legacy'"
        ).one()
        assert legacy[1] == "ALLOW"
        assert int(legacy[2]) == 1
        assert int(legacy[3]) == 0
        downgrade_policy_conditions(connection)


def test_postgres_upgrade_preserves_a_legacy_row_and_refuses_an_unsafe_downgrade():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA IF EXISTS phase6_policy_probe CASCADE")
        connection.exec_driver_sql("CREATE SCHEMA phase6_policy_probe")
        connection.exec_driver_sql("SET search_path TO phase6_policy_probe")
        connection.exec_driver_sql(
            """
            CREATE TABLE policies (
                id text PRIMARY KEY,
                agent_id text NOT NULL,
                name text NOT NULL,
                description text NOT NULL DEFAULT '',
                tool text,
                action text,
                effect text NOT NULL,
                priority integer NOT NULL DEFAULT 100,
                enabled boolean NOT NULL DEFAULT true,
                created_at timestamptz NOT NULL
            )
            """
        )
        connection.exec_driver_sql(
            "INSERT INTO policies (id, agent_id, name, effect, created_at) "
            "VALUES ('legacy', 'agent', 'Legacy allow', 'ALLOW', NOW())"
        )
        upgrade_policy_conditions(connection)
        upgrade_policy_conditions(connection)
        nested = connection.begin_nested()
        connection.exec_driver_sql(
            "INSERT INTO policies (id, agent_id, name, effect, created_at, semantics_version, conditions) "
            "VALUES ('temp', 'agent', 'Temp', 'BLOCK', NOW(), 2, '[{\"field\":\"amount\"}]'::json)"
        )
        nested.rollback()
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM policies WHERE id = 'temp'").scalar() == 0
        row = connection.exec_driver_sql(
            "SELECT effect, semantics_version, conditions::text FROM policies WHERE id = 'legacy'"
        ).one()
        assert row[0] == "ALLOW"
        assert int(row[1]) == 1
        assert row[2] == "[]"
        assert int(connection.exec_driver_sql("SELECT revision FROM policies WHERE id = 'legacy'").scalar()) == 0
        connection.exec_driver_sql(
            "INSERT INTO policies (id, agent_id, name, effect, created_at, semantics_version, conditions) "
            "VALUES ('cap', 'agent', 'Cap', 'BLOCK', NOW(), 2, '[{\"field\":\"amount\"}]'::json)"
        )
        with pytest.raises(UnsafePolicyDowngrade):
            downgrade_policy_conditions(connection)
        connection.exec_driver_sql("DELETE FROM policies WHERE id = 'cap'")
        downgrade_policy_conditions(connection)
        columns = {
            item[0]
            for item in connection.exec_driver_sql(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'phase6_policy_probe' AND table_name = 'policies'"
            )
        }
        assert "semantics_version" not in columns
        assert "revision" not in columns
        connection.exec_driver_sql("SET search_path TO public")
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA IF EXISTS phase6_policy_probe CASCADE")
