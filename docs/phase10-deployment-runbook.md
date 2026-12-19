# Phase 10 deployment runbook

Do not start this runbook until it is explicitly approved. It changes production. This document does not perform those changes.

The current production record is in [Production](production.md). Migrations `0001` through `0004` are already applied. `0005` and `0006` are not. Render auto-deploy is documented as disabled. The site is https://agentshield-five-theta.vercel.app and the backend is https://agentshield-cok0.onrender.com.

The hackathon judges evaluated commit `cdbc06c393b0844252e84d48aabebae754763eb8`, tag `hackathon-submission-2026-12-05`. AgentShield V2 is later work. Do not describe the deployed V2 build as the version the judges evaluated.

The original tested application release candidate is `157e651800ea243f802f22c232dcc43b9f44db9c`. A later documentation-only commit may become the approved deployment commit. Record that later hash in the external release manifest after the commit exists. Do not require a Git commit to contain its own hash. Before deploying, confirm that the approved commit contains the same application source, migration SQL, dependency manifests, frontend configuration, and benchmark implementation as `157e651800ea243f802f22c232dcc43b9f44db9c`. Confirm that the implementation, frontend, and metrics fingerprints are unchanged.

Backup and restoration details are in [Phase 10 backup and restoration](phase10-backup-restore.md). Smoke-test fixtures are in [Phase 10 smoke tests](phase10-smoke-tests.md). Hosting settings are in [Production](production.md).

## Mandatory sequence

Do not skip a step. If a step fails or the result is unknown, stop. No later stage starts automatically.

1. Verify deployment controls. Confirm the approved commit, unchanged `main`, and unchanged submission tag. Confirm Render auto-deploy is disabled. Confirm the Vercel production branch and whether a push to `main` deploys production. Confirm the service can be pinned to the exact approved commit. If the hosting platform cannot support this sequence, stop and request owner guidance. Do not invent a dashboard control.
2. Schedule the maintenance window. Tell operators that writes will stop.
3. Prepare and rehearse the backup procedure on an isolated local PostgreSQL instance. A live preliminary backup is not the recovery point.
4. Stop production writes and the incompatible backend. Suspend the Render service. Disable automatic restart of the pre-change build. The old frontend may remain reachable. Treat API writes as unavailable. Do not deploy the V2 frontend yet.
5. Confirm old runtime connections have closed. A suspended HTTP service does not prove that database sessions are gone. Query `pg_stat_activity` for `agentshield_runtime`. If any session remains, stop.
6. Create and verify the final frozen-state recovery point after writes have stopped. Compare that backup with the frozen production state, including stored request hashes and approval bindings.
7. Replace the runtime database credential with an interactive password command. Do not put the password in SQL, shell history, logs, or chat. Keep the existing `API_KEY_PEPPER`.
8. Verify that the previous credential cannot reconnect through the production session-pooler route. Close the verification connection.
9. Verify the new credential and restricted permissions through that same route. Close the verification connection before migrating.
10. Apply migration `0005` transactionally as `postgres`, after checksum verification, using `psql -1` and `ON_ERROR_STOP`.
11. Apply migration `0006` as `postgres`. That file already contains `BEGIN` and `COMMIT`. Do not wrap it in a second `psql -1`.
12. Verify schema, trigger, permissions, and existing data. Existing policy rows remain revision 0. New API policies start at revision 1. Do not truncate a collection that already exceeds 100.
13. Deploy only the approved V2 backend. Keep `ENVIRONMENT=production`, `GEMINI_ENABLED=false`, one worker, `sslmode=verify-full`, and the existing `API_KEY_PEPPER`. Do not set `REQUEST_LIMIT_PROFILE=test`. Saving Render environment variables can restart the currently selected build. Select the approved V2 commit before any secret change, and keep the service suspended until this step.
14. Verify liveness and readiness. Direct `GET /health` must return HTTP 200 and `{"status":"ok","service":"agentshield-api"}`. Direct `GET /ready` must return HTTP 200 and `{"status":"ready"}`.
15. Deploy the compatible V2 frontend from the same approved commit, and only after step 14 succeeds.
16. Perform the controlled live verification in [Phase 10 smoke tests](phase10-smoke-tests.md). The 101st-policy check requires a dedicated disposable agent, paced creates, and explicit approval.
17. Complete release publication only after the deployed backend and frontend commit identities are confirmed. Publish the existing submission tag if GitHub still lacks it, without moving it. Update `main` only if that update cannot deploy an incompatible frontend early.

## Migration commands

Verify the files before applying them:

```bash
shasum -a 256 backend/migrations/0005_policy_conditions.sql
shasum -a 256 backend/migrations/0006_policy_limit.sql
```

Expected SHA-256:

- `0005_policy_conditions.sql`: `82da1a97a02b99f76d5d4b2bbf8f8a329b9022185455fa7c7d183e5dc39dc9a2`
- `0006_policy_limit.sql`: `11a8c12e351b56a83f03827192f7f9bd7cf1e0f591e1bab1d534433be38962a9`

Confirm the migration owner is `postgres` and that the tables are owned by `postgres`. The runtime role is not a migration role.

Use an owner connection, TLS verification, and a password file. Do not put the password on the command line. Unset inherited client settings that could redirect the session.

```bash
psql "host=$SUPABASE_MIGRATION_HOST port=$SUPABASE_MIGRATION_PORT dbname=postgres user=postgres sslmode=verify-full sslrootcert=$PGSSLROOTCERT" \
  -v ON_ERROR_STOP=1 \
  -1 \
  -f backend/migrations/0005_policy_conditions.sql

psql "host=$SUPABASE_MIGRATION_HOST port=$SUPABASE_MIGRATION_PORT dbname=postgres user=postgres sslmode=verify-full sslrootcert=$PGSSLROOTCERT" \
  -v ON_ERROR_STOP=1 \
  -f backend/migrations/0006_policy_limit.sql
```

`0005` has no `BEGIN`/`COMMIT`. `psql -1` is required. If `0005` fails, stop. Do not apply `0006`. Do not start either backend until the schema is known.

## Credential replacement

After old sessions are gone:

1. Generate the replacement password in a password manager.
2. Connect as `postgres` through an authorized administrative route.
3. Run `psql` `\password agentshield_runtime`. Enter the password only at the prompt.
4. Do not use `ALTER ROLE ... PASSWORD '...'` in a script, command argument, or chat message.
5. Percent-encode reserved characters when constructing the replacement `DATABASE_URL`. Do not print the URL.
6. Confirm the previous password cannot open a new session-pooler connection.
7. Confirm the replacement password can connect, and that the role remains `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`, `NOCREATEDB`, `NOCREATEROLE`, and `NOREPLICATION`.
8. Close those verification connections.

A password change does not close existing sessions. Session-pooler caches and already-open connections can keep working until they disconnect. Recheck `pg_stat_activity` after the password change.

## Session check

```sql
SELECT pid, usename, application_name, client_addr, state, backend_start, query_start
FROM pg_stat_activity
WHERE datname = current_database()
  AND usename = 'agentshield_runtime'
  AND pid <> pg_backend_pid()
ORDER BY backend_start;
```

## Stop conditions

- If the old backend cannot be reliably stopped, do not migrate.
- If the final frozen-state backup cannot be verified, do not migrate.
- If an old database connection remains, do not replace the credential and do not migrate.
- If the previous credential can still open a new connection, do not migrate.
- If `0005` or `0006` fails, do not start the new backend and do not start the old backend against a partially understood schema.
- If `/ready` does not succeed, do not send traffic and do not deploy the frontend as if the backend were ready.
- Do not restart an incompatible backend against a migrated database.
- Do not restore a backup over newer data without explicit approval and an assessment of potential data loss.

## Recovery

- If `0005` fails inside the required `psql -1` transaction, the previous columns remain. Keep every backend stopped until the database is confirmed. Start the previous build only while no version 2 policy exists and the schema is still the pre-migration schema.
- If `0005` commits and the new build is not healthy, keep the old build stopped. Restore the backup only with explicit approval and a data-loss assessment, or start this V2 build after the schema is confirmed. Do not start a build that ignores conditions.
- If `0006` fails, its transaction rolls back the function and trigger together. Do not drop the trigger to make an older build start.
- The downgrade script refuses to drop the new columns while a conditional policy remains.
- Application rollback, migration rollback, and backup restoration are three different actions. A successful application rollback does not undo a committed migration.
- Restoring a backup discards records created after that backup.

## After deployment

Confirm one matching and one nonmatching conditional action, an approval that does not execute by itself, a refused replay, and a refused 101st policy only after the collection-limit approval. Leave the historical evidence files unchanged. Record the monitoring window and the deployed commit identities.
