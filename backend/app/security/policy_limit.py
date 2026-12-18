"""Reject a 101st policy for one agent.

PostgreSQL enforces this in migration 0006. SQLite has no separate migration
runner, so the same limit is a trigger on the policies table. The trigger
sees inserts from every connection to that file, including another process.
Existing rows are left in place. A database that already has more than 100
policies keeps them. The next insert is refused.
"""

SQLITE_POLICY_LIMIT_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS policies_limit_insert
BEFORE INSERT ON policies
FOR EACH ROW
WHEN (SELECT COUNT(*) FROM policies WHERE agent_id = NEW.agent_id) >= 100
BEGIN
    SELECT RAISE(ABORT, 'policy_limit');
END
"""


def install_sqlite_policy_limit(connection) -> None:
    """Install the SQLite trigger. A second call leaves the existing trigger."""
    execute = getattr(connection, "exec_driver_sql", None)
    if execute is not None:
        execute(SQLITE_POLICY_LIMIT_TRIGGER)
        return
    cursor = connection.cursor()
    try:
        cursor.execute(SQLITE_POLICY_LIMIT_TRIGGER)
    finally:
        cursor.close()
