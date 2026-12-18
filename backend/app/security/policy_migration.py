"""Additive policy-condition columns.

Upgrade adds semantics_version, conditions, and revision. Existing rows become
version 1 with an empty condition list and revision 0, which keeps the
original priority rule. Revision lets a stale update fail instead of
overwriting a newer definition.

Downgrade is refused while any row uses version 2 or stores a condition.
Dropping those columns would discard restrictions or turn them into an
unconditional legacy allow.
"""

from __future__ import annotations


class UnsafePolicyDowngrade(RuntimeError):
    """The database still contains conditional policy restrictions."""


def upgrade_policy_conditions(connection) -> None:
    """Add the version and condition columns when they are absent."""
    dialect = connection.dialect.name
    if dialect == "postgresql":
        connection.exec_driver_sql(
            "ALTER TABLE policies ADD COLUMN IF NOT EXISTS semantics_version integer NOT NULL DEFAULT 1"
        )
        connection.exec_driver_sql(
            "ALTER TABLE policies ADD COLUMN IF NOT EXISTS conditions json NOT NULL DEFAULT '[]'::json"
        )
        connection.exec_driver_sql(
            "ALTER TABLE policies ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0"
        )
        return
    if dialect == "sqlite":
        present = _sqlite_columns(connection)
        if "semantics_version" not in present:
            connection.exec_driver_sql(
                "ALTER TABLE policies ADD COLUMN semantics_version INTEGER NOT NULL DEFAULT 1"
            )
        if "conditions" not in present:
            connection.exec_driver_sql(
                "ALTER TABLE policies ADD COLUMN conditions JSON NOT NULL DEFAULT '[]'"
            )
        if "revision" not in present:
            connection.exec_driver_sql(
                "ALTER TABLE policies ADD COLUMN revision INTEGER NOT NULL DEFAULT 0"
            )
        return
    raise RuntimeError(f"Unsupported database dialect: {dialect}")


def downgrade_policy_conditions(connection) -> None:
    """Drop the new columns only when every policy is still legacy and unconditional."""
    if _has_conditional_rows(connection):
        raise UnsafePolicyDowngrade(
            "Conditional policies exist. Refusing to drop policy conditions."
        )
    dialect = connection.dialect.name
    if dialect == "postgresql":
        connection.exec_driver_sql("ALTER TABLE policies DROP COLUMN IF EXISTS revision")
        connection.exec_driver_sql("ALTER TABLE policies DROP COLUMN IF EXISTS conditions")
        connection.exec_driver_sql("ALTER TABLE policies DROP COLUMN IF EXISTS semantics_version")
        return
    if dialect == "sqlite":
        present = _sqlite_columns(connection)
        for column in ("revision", "conditions", "semantics_version"):
            if column in present:
                connection.exec_driver_sql(f"ALTER TABLE policies DROP COLUMN {column}")
        return
    raise RuntimeError(f"Unsupported database dialect: {dialect}")


def _sqlite_columns(connection) -> set[str]:
    rows = connection.exec_driver_sql("PRAGMA table_info(policies)").fetchall()
    return {row[1] for row in rows}


def _has_conditional_rows(connection) -> bool:
    rows = connection.exec_driver_sql("SELECT semantics_version, conditions FROM policies").fetchall()
    for version, conditions in rows:
        if int(version or 1) != 1:
            return True
        if conditions not in (None, [], "[]", "null"):
            return True
    return False
