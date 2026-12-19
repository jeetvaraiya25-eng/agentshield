# Phase 10 backup and restoration

Do not run this procedure against production until the Phase 10 runbook is approved. This document does not contact production.

## Scope

An application-data backup is a logical dump of the AgentShield database objects needed to recover application rows and the database security configuration those rows depend on. It is not a complete managed-platform disaster recovery backup.

The application-data backup must be sufficient to recover:

- the nine application tables: `users`, `agents`, `policies`, `action_requests`, `approvals`, `audit_logs`, `agent_credentials`, `user_sessions`, and `benchmark_results`
- table ownership, grants, row-level security flags, and runtime policies for `agentshield_runtime`
- the `0006` function and trigger after that migration exists
- stored `action_requests.request_hash` values and approved `approvals.request_hash` and `approvals.expires_at` bindings

A logical dump does not automatically capture every Supabase platform setting. Verify separately, and do not claim the dump contains:

- Auth, Storage, Realtime, or other managed schemas that AgentShield does not use
- dashboard toggles such as the Data API setting
- project secrets, API keys, or Render and Vercel configuration
- automatic platform backups or point-in-time recovery, unless the current plan actually provides them

Do not assume the current plan provides automatic backups. Confirm that manually.

Use the database owner, recorded as `postgres`. Prefer a direct database connection for `pg_dump` if the plan exposes one. Do not use the transaction pooler. The application uses the session pooler. Confirm hostnames in the dashboard. Do not paste them into chat.

Require `sslmode=verify-full` and the official `prod-ca-2021.crt`. Use a PostgreSQL client whose major version is at least the server major version.

## Recovery points

A preliminary backup taken while production is live is useful for rehearsal. It is not sufficient as the sole recovery point.

The required recovery point is a final backup taken after production writes have stopped and before migration. Compare that backup with the frozen production state.

Protect dump files with mode `600`, a directory of mode `700`, and storage outside the repository. Do not place them in Git, chat, screenshots, or investigation archives that are later published.

## Connection isolation

Before any dump or restore, unset inherited client settings that could redirect the session:

```bash
unset PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGPASSFILE PGSSLMODE PGSSLROOTCERT PGSERVICE PGSERVICEFILE PGHOSTADDR PGREQUIRESSL PGCHANNELBINDING
```

Then set only the values required for that step. Production dump credentials and local restore credentials are different. Never reuse a production password file for a local restore.

## Production dump

Replace placeholders locally. Do not echo the password.

```bash
umask 077
unset PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGPASSFILE PGSSLMODE PGSSLROOTCERT PGSERVICE PGSERVICEFILE PGHOSTADDR
export PGSSLMODE=verify-full
export PGSSLROOTCERT=/absolute/path/to/prod-ca-2021.crt
export PGPASSFILE=/absolute/path/to/owner.pgpass

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP="/absolute/path/outside-the-repo/agentshield-prod-${STAMP}.dump"

pg_dump \
  --format=custom \
  --verbose \
  --host="$SUPABASE_DUMP_HOST" \
  --port="$SUPABASE_DUMP_PORT" \
  --username=postgres \
  --dbname=postgres \
  --file="$BACKUP"

chmod 600 "$BACKUP"
shasum -a 256 "$BACKUP" | tee "${BACKUP}.sha256"
pg_restore --list "$BACKUP" > "${BACKUP}.list"
```

Keep ownership and grants in the production dump so the security configuration can be inspected. Stop if `pg_dump` fails, the checksum cannot be written, or `pg_restore --list` cannot read the archive.

## Isolated local restore

Restore only into a disposable local PostgreSQL instance. The destination must not be production, and it must not be an existing shared test database.

Required destination identity:

- host: `127.0.0.1`
- port: an explicit local port chosen for the rehearsal
- database: an explicit disposable name
- role: an explicit local role
- credentials: a local-only password file

Before restore, verify the destination:

```bash
unset PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGPASSFILE PGSSLMODE PGSSLROOTCERT PGSERVICE PGSERVICEFILE PGHOSTADDR
export PGPASSFILE=/absolute/path/to/local-restore.pgpass

psql -h 127.0.0.1 -p "$LOCAL_RESTORE_PORT" -U "$LOCAL_RESTORE_ROLE" -d "$LOCAL_RESTORE_DB" \
  -v ON_ERROR_STOP=1 \
  -c "SELECT current_database(), current_user, inet_server_addr(), inet_server_port();"
```

Stop unless the result is the intended local database, local role, `127.0.0.1`, and local port.

```bash
createdb -h 127.0.0.1 -p "$LOCAL_RESTORE_PORT" -U "$LOCAL_RESTORE_ROLE" "$LOCAL_RESTORE_DB"

pg_restore \
  --exit-on-error \
  --no-owner \
  --host=127.0.0.1 \
  --port="$LOCAL_RESTORE_PORT" \
  --username="$LOCAL_RESTORE_ROLE" \
  --dbname="$LOCAL_RESTORE_DB" \
  "$BACKUP"
```

`--exit-on-error` is the restore equivalent of `ON_ERROR_STOP`. `--no-owner` is used only for the local rehearsal restore, because the local role is not the production owner. After that restore, reapply and verify the required local grants and row-level security flags before treating the rehearsal as complete. A production disaster restore is a separate approved procedure and is not this local command.

Do not omit `-h`, `-p`, `-U`, or `-d`. Do not restore with inherited `PGHOST` or `PGDATABASE`.

## Verification

Compare exact row identities, not only counts:

```sql
SELECT id, request_hash FROM action_requests ORDER BY id;
SELECT id, action_request_id, status, request_hash, expires_at
FROM approvals
ORDER BY id;
SELECT COUNT(*) FROM users;
SELECT COUNT(*) FROM agents;
SELECT COUNT(*) FROM policies;
SELECT conname, contype FROM pg_constraint WHERE connamespace = 'public'::regnamespace ORDER BY 1;
SELECT indexname FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1;
SELECT relname, relrowsecurity, relforcerowsecurity
FROM pg_class
WHERE relname IN (
  'users', 'agents', 'policies', 'action_requests', 'approvals',
  'audit_logs', 'agent_credentials', 'user_sessions', 'benchmark_results'
)
ORDER BY 1;
```

Historical rows may have a null `request_hash`. Record those values. Do not rewrite them.

Drop the disposable restore database after the check. Do not restore a backup over production unless a later incident requires it and the owner explicitly approves the data-loss assessment.
