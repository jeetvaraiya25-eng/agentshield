"""Local production-shaped PostgreSQL check. It does not contact Supabase.

The migration role can bypass row security, matching a superuser table owner.
The runtime role cannot. Runtime policies use USING (true), so they do not
isolate one tenant from another. The API checks do that.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg import sql

HOST = "127.0.0.1"
PORT = 5433
ADMIN_DB = "agentshield_test"
RLS_DB = "agentshield_rls"
MIGRATOR = "agentshield_migrator"
RUNTIME = "agentshield_runtime_local"
TABLES = (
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
ROOT = Path(__file__).resolve().parents[2]
PGPASS = Path("/Users/jeet/Documents/AgentShield-phase4-investigation/diagnostics-off/pgpass")


def _admin_password() -> str:
    for line in PGPASS.read_text().splitlines():
        parts = line.split(":")
        if len(parts) >= 5 and parts[3] == "agentshield":
            return ":".join(parts[4:])
    raise SystemExit("admin-password-missing")


def _connect(dbname: str, user: str, password: str, autocommit: bool = False):
    conn = psycopg.connect(host=HOST, port=PORT, dbname=dbname, user=user, password=password)
    conn.autocommit = autocommit
    return conn


def _prepare(admin_password: str, migrator_password: str, runtime_password: str) -> None:
    admin = _connect(ADMIN_DB, "agentshield", admin_password, autocommit=True)
    with admin.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (RLS_DB,))
        if cur.fetchone() is None:
            cur.execute(f"CREATE DATABASE {RLS_DB}")
        for role, password, extra in (
            (MIGRATOR, migrator_password, "NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT LOGIN"),
            (RUNTIME, runtime_password, "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT LOGIN"),
        ):
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
            statement = "CREATE ROLE {} " if cur.fetchone() is None else "ALTER ROLE {} WITH "
            cur.execute(
                sql.SQL(statement + extra + " PASSWORD {}").format(sql.Identifier(role), sql.Literal(password))
            )
        cur.execute(f"GRANT CONNECT ON DATABASE {RLS_DB} TO {MIGRATOR}, {RUNTIME}")
    admin.close()

    owner = _connect(RLS_DB, "agentshield", admin_password, autocommit=True)
    with owner.cursor() as cur:
        cur.execute("GRANT USAGE, CREATE ON SCHEMA public TO agentshield")
        cur.execute(f"GRANT USAGE ON SCHEMA public TO {MIGRATOR}, {RUNTIME}")
        cur.execute(f"GRANT CREATE ON SCHEMA public TO {MIGRATOR}")
        cur.execute(f"REVOKE CREATE ON SCHEMA public FROM {RUNTIME}")
        cur.execute(
            "SELECT to_regclass('public.users'), to_regclass('public.policies')"
        )
        present = cur.fetchone()
    owner.close()
    if present[0] is None:
        migrator = _connect(RLS_DB, MIGRATOR, migrator_password, autocommit=True)
        for name in (
            "0001_initial_schema.sql",
            "0002_auth_hardening.sql",
            "0003_tool_execution.sql",
            "0004_production_indexes.sql",
            "0005_policy_conditions.sql",
            "0006_policy_limit.sql",
        ):
            script = (ROOT / "backend" / "migrations" / name).read_text()
            with migrator.cursor() as cur:
                cur.execute(script)
        migrator.close()
    owner = _connect(RLS_DB, "agentshield", admin_password, autocommit=True)
    with owner.cursor() as cur:
        for table in TABLES:
            cur.execute(f"ALTER TABLE {table} OWNER TO {MIGRATOR}")
            cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {RUNTIME}")
            cur.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            cur.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            cur.execute(f"DROP POLICY IF EXISTS {RUNTIME}_{table} ON {table}")
            cur.execute(
                f"CREATE POLICY {RUNTIME}_{table} ON {table} FOR ALL TO {RUNTIME} USING (true) WITH CHECK (true)"
            )
        cur.execute("ALTER FUNCTION agentshield_reject_policy_overflow() OWNER TO " + MIGRATOR)
    owner.close()


def _probe(runtime_password: str, migrator_password: str) -> dict:
    runtime = _connect(RLS_DB, RUNTIME, runtime_password)
    result: dict = {}
    with runtime.cursor() as cur:
        cur.execute(
            "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user"
        )
        result["runtime_role"] = dict(
            zip(("superuser", "bypassrls", "createdb", "createrole"), cur.fetchone(), strict=True)
        )
        cur.execute("SELECT prosecdef FROM pg_proc WHERE proname = 'agentshield_reject_policy_overflow'")
        result["trigger_security_definer"] = bool(cur.fetchone()[0])
        cur.execute(
            """
            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r'
            ORDER BY 1
            """
        )
        result["tables"] = [
            {"name": name, "rls": enabled, "forced": forced} for name, enabled, forced in cur.fetchall()
        ]
        left = str(uuid.uuid4())
        right = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO users (id, email, name, password_hash, status, created_at) "
            "VALUES (%s, %s, 'Left', 'hash', 'active', NOW()), (%s, %s, 'Right', 'hash', 'active', NOW())",
            (left, f"{left}@example.com", right, f"{right}@example.com"),
        )
        cur.execute("SELECT count(*) FROM users WHERE id IN (%s, %s)", (left, right))
        result["runtime_sees_both_users"] = cur.fetchone()[0] == 2
        try:
            cur.execute("SAVEPOINT schema_probe")
            cur.execute("CREATE TABLE phase8_should_fail (id INT)")
            result["runtime_create_table"] = "allowed"
        except psycopg.Error as exc:
            cur.execute("ROLLBACK TO SAVEPOINT schema_probe")
            result["runtime_create_table"] = exc.sqlstate
        try:
            cur.execute("SAVEPOINT disable_probe")
            cur.execute("ALTER TABLE policies DISABLE TRIGGER policies_limit_insert")
            result["runtime_disable_trigger"] = "allowed"
        except psycopg.Error as exc:
            cur.execute("ROLLBACK TO SAVEPOINT disable_probe")
            result["runtime_disable_trigger"] = exc.sqlstate
        agent_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO agents (id, owner_user_id, name, description, status, created_at, updated_at) "
            "VALUES (%s, %s, 'cap', '', 'active', NOW(), NOW())",
            (agent_id, left),
        )
        for index in range(100):
            cur.execute(
                "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at, "
                "semantics_version, conditions, revision) VALUES (%s, %s, %s, '', 'ALLOW', 100, true, NOW(), 1, '[]', 0)",
                (str(uuid.uuid4()), agent_id, f"p{index}"),
            )
        try:
            cur.execute("SAVEPOINT overflow_probe")
            cur.execute(
                "INSERT INTO policies (id, agent_id, name, description, effect, priority, enabled, created_at, "
                "semantics_version, conditions, revision) VALUES (%s, %s, 'overflow', '', 'ALLOW', 100, true, NOW(), 1, '[]', 0)",
                (str(uuid.uuid4()), agent_id),
            )
            result["overflow"] = "allowed"
        except psycopg.Error as exc:
            cur.execute("ROLLBACK TO SAVEPOINT overflow_probe")
            result["overflow"] = "policy_limit" if "policy_limit" in str(exc) else exc.sqlstate
        cur.execute("SELECT COUNT(*) FROM policies WHERE agent_id = %s", (agent_id,))
        result["policy_count_after_overflow"] = cur.fetchone()[0]
    runtime.commit()
    runtime.close()

    migrator = _connect(RLS_DB, MIGRATOR, migrator_password)
    with migrator.cursor() as cur:
        cur.execute("ALTER TABLE policies DISABLE TRIGGER policies_limit_insert")
        cur.execute("SELECT COUNT(*) FROM pg_trigger WHERE tgname = 'policies_limit_insert' AND tgenabled = 'D'")
        result["trigger_disabled"] = cur.fetchone()[0] == 1
        cur.execute("ALTER TABLE policies ENABLE TRIGGER policies_limit_insert")
        cur.execute("SELECT COUNT(*) FROM pg_trigger WHERE tgname = 'policies_limit_insert' AND tgenabled = 'O'")
        result["trigger_reenabled"] = cur.fetchone()[0] == 1
        migrator.commit()
    migrator.close()
    return result


def _api(runtime_password: str) -> dict:
    env = os.environ.copy()
    env["DATABASE_URL"] = (
        f"postgresql+psycopg://{RUNTIME}:{runtime_password}@{HOST}:{PORT}/{RLS_DB}"
    )
    env["API_KEY_PEPPER"] = "phase8-rls-pepper-not-a-secret"
    env["ENVIRONMENT"] = "development"
    env["COOKIE_SAMESITE"] = "lax"
    env["GEMINI_ENABLED"] = "false"
    env["PYTHONPATH"] = "backend:sdk/src:."
    code = r"""
import json
from fastapi.testclient import TestClient
from app.main import app
from tests.auth_helpers import csrf_headers, register_user
client = TestClient(app)
ready = client.get("/ready")
health = client.get("/health")
owner = register_user(client, "RLS Owner")
other_client = TestClient(app)
other = register_user(other_client, "RLS Other")
created = client.post("/agents", json={"name": "rls-agent"}, headers=csrf_headers(owner["csrf_token"]))
agent_id = created.json().get("id")
key = created.json().get("api_key")
foreign = other_client.get(f"/agents/{agent_id}")
anonymous = TestClient(app).get(f"/agents/{agent_id}")
policy = client.post(
    "/policies",
    json={"agent_id": agent_id, "name": "allow-charge", "tool": "payments", "action": "charge", "effect": "ALLOW"},
    headers=csrf_headers(owner["csrf_token"]),
)
submitted = client.post(
    "/actions",
    json={"agent_id": agent_id, "tool": "payments", "action": "charge", "arguments": {"amount": 20, "currency": "USD"}},
    headers={"Authorization": f"Bearer {key}"},
)
executed = client.post(
    f"/actions/{submitted.json().get('id')}/execute",
    headers={"Authorization": f"Bearer {key}"},
)
print(json.dumps({
    "health": health.status_code,
    "ready": ready.status_code,
    "create_agent": created.status_code,
    "other_user_read": foreign.status_code,
    "anonymous_read": anonymous.status_code,
    "create_policy": policy.status_code,
    "submit": submitted.status_code,
    "decision": submitted.json().get("decision") if submitted.status_code == 201 else None,
    "execute": executed.status_code,
}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    if completed.returncode != 0:
        return {"status": "failed", "returncode": completed.returncode, "error_class": "subprocess"}
    lines = [line for line in completed.stdout.splitlines() if line.startswith("{")]
    return json.loads(lines[-1])


def main() -> None:
    admin_password = _admin_password()
    migrator_password = secrets.token_hex(24)
    runtime_password = secrets.token_hex(24)
    _prepare(admin_password, migrator_password, runtime_password)
    report = {
        "database": RLS_DB,
        "host": HOST,
        "port": PORT,
        "probe": _probe(runtime_password, migrator_password),
        "api": _api(runtime_password),
    }
    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/agentshield-phase8-rls.json")
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ready": report["api"].get("ready"), "overflow": report["probe"].get("overflow"), "path": str(destination)}))


if __name__ == "__main__":
    main()
