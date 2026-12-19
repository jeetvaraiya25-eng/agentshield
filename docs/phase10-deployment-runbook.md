# Phase 10 deployment runbook

Do not start this runbook until it is explicitly approved. It changes production. This document does not perform those changes.

The current production record is in [Production](production.md). Migrations `0001` through `0004` are already applied. `0005` and `0006` are not. Render auto-deploy is disabled. The site is https://agentshield-five-theta.vercel.app and the backend is https://agentshield-cok0.onrender.com.

The hackathon judges evaluated commit `cdbc06c393b0844252e84d48aabebae754763eb8`. AgentShield V2 is a later release candidate. Do not describe the deployed V2 build as the version the judges evaluated.

## Mandatory gates

Do not skip a gate. If a gate fails, stop.

1. Confirm the exact approved release commit. Record the full hash. Confirm `main` and the submission tag are unchanged.
2. Schedule a maintenance window. Tell operators that writes will stop.
3. Create and verify a restorable production backup. Stop if the backup cannot be read.
4. Stop all incompatible backend processes. The pre-change binary ignores version 2 conditions.
5. Disable automatic restart and deployment of incompatible builds. Render auto-deploy stays disabled.
6. Verify that old database connections have closed. A live connection keeps running the old code.
7. Replace the runtime database credential only after the old processes have stopped. Store the new value in Render. Do not commit it.
8. Confirm the previous credential cannot establish new connections.
9. Apply migration `0005` as the authorized migration owner.
10. Apply migration `0006` as the authorized migration owner.
11. Verify schema, trigger, permissions, and existing data. `policies` must have `semantics_version`, `conditions`, and `revision`. `policies_limit_insert` must be enabled on `policies` and call `agentshield_reject_policy_overflow`. The runtime role must not own the tables, must not have `BYPASSRLS`, and must not be able to disable the trigger.
12. Deploy the exact approved V2 backend. Keep `ENVIRONMENT=production`, `GEMINI_ENABLED=false`, one worker, `sslmode=verify-full`, and the existing `API_KEY_PEPPER`. Do not set `REQUEST_LIMIT_PROFILE=test`.
13. Require successful liveness and readiness checks. `GET /health` must return `{"status":"ok"}`. `GET /ready` must return `{"status":"ready"}` before traffic.
14. Deploy the compatible V2 frontend. The proxy must forward `/health`, `/ready`, cookies, and `X-CSRF-Token`.
15. Perform controlled live smoke tests with fictional data.
16. Verify conditional authorization, approvals, and replay protection. Include one matching version 2 action, one nonmatching version 2 action, one approval that does not execute by itself, one approved execution, one refused replay, one refused 101st policy, and one stale revision.
17. Confirm the final deployed commit identities for the backend and the frontend.
18. Document post-deployment monitoring. Watch error rates, readiness, and unexpected simulator outcomes. Do not treat HTTP 429 as a successful transaction.

## Stop conditions

- If the old backend cannot be reliably stopped, do not proceed with migrations.
- If the backup cannot be verified, do not proceed.
- If an old database connection remains, do not replace the credential and do not migrate.
- If the previous credential can still open a new connection, do not migrate.
- If `0005` or `0006` fails, do not start the new backend and do not start the old backend against a partially understood schema.
- If `/ready` does not succeed, do not send traffic and do not deploy the frontend as if the backend were ready.
- Do not restart an incompatible backend against a migrated database.
- Do not restore a backup over newer data without explicit approval and an assessment of potential data loss.

## Recovery

- If `0005` fails before commit, the previous columns remain. Keep every backend stopped until the database is confirmed. Start the previous build only while no version 2 policy exists and the schema is still the pre-migration schema.
- If `0005` commits and the new build is not healthy, keep the old build stopped. Restore the backup only with explicit approval and a data-loss assessment, or start this V2 build after the schema is confirmed. Do not start a build that ignores conditions.
- If `0006` fails, its transaction rolls back the function and trigger together. Do not drop the trigger to make an older build start.
- The downgrade script refuses to drop the new columns while a conditional policy remains.
- Application rollback, migration rollback, and backup restoration are three different actions. A successful application rollback does not undo a committed migration.
- Restoring a backup discards records created after that backup.

## After deployment

Confirm one matching and one nonmatching conditional action, an approval that does not execute by itself, a refused replay, and a refused 101st policy. Leave the historical evidence files unchanged. Record the monitoring window and the deployed commit identities.
