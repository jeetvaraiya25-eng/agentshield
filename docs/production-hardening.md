# Production hardening summary

This describes the local Milestone 18 implementation. It does not establish that a deployed service is safe. Cloud configuration and browser integration belong to Milestone 19 and have not been done.

## Findings

| Finding | Status | Evidence |
| --- | --- | --- |
| M18-01 Test imports could load `backend/.env` before isolation | Resolved locally | Backend, SDK, and benchmark entry points set a local database and clear Supabase and Gemini before importing the application. A cloud-looking environment is replaced. libpq can still bypass the Python socket guard. |
| M18-02 Routes other than Gemini had no rate limit | Resolved locally | Login, registration, credentials, agents, submit, execute, status, approval, mutation, read, explain, invalid credentials, invalid sessions, and missing authentication have process-local budgets. |
| M18-03 No enforced database role, verified TLS, or production migration | Pending cloud configuration | Production rejects unverified TLS locally. Index migration `0004` is applied on the local test database. The runtime-role file is a template and has not been executed. |
| M18-04 Execution responses could return raw simulator fields | Resolved locally | Human reads, status reads, and execute responses pass through the result allowlist. |
| M18-05 Audit rows could disagree with the action's agent | Resolved locally | Audit reads require the action's agent to match the audit row, or no action reference. |
| M18-06 Large bodies and high offsets | Resolved locally | Body size, argument size, and offset are capped. `X-Next-Cursor` continues past offset 10000. |
| M18-07 Historical PostgreSQL 503s during approved-payment execution | Unresolved | Three historical runs remain unexplained. A later 100-sample diagnostic succeeded and did not identify the cause. |
| M18-08 Production cookies, CORS, headers, and documentation exposure | Mitigated | Fail-closed settings, security headers, restricted CORS, and hidden production docs are implemented and covered by local tests. The browser proxy has not been tested. |
| M18-09 Registration returns 409 for an existing email | Accepted documented limitation | The status stays 409. Rate limits slow probing and do not remove the distinction. |
| M18-10 Foreign-key and list indexes were missing | Resolved locally | `0004_production_indexes.sql` matches the model metadata. All eight indexes are present on the local test database. Supabase has not received them. |
| M18-11 Database failures named the environment file | Resolved locally | The public message is `Database is not configured.` |
| M18-12 Execution can race and is not exactly-once | Accepted documented limitation | The claim is at-most-once. A finished simulator call is not returned to `not_started` and is not retried by the SDK. |
| M18-13 Gemini and request limits are per process | Accepted documented limitation | One Render worker is the documented deployment. Limits reset on restart and are not shared. |
| M18-14 Dependencies were not checked against an advisory database | Unresolved | No local advisory tool or database is installed. No registry was contacted. Dependencies are not claimed to be free of vulnerabilities. |

## Milestone 19 checklist

Do these only after a separate approval. None of them has been done.

1. Create the migration role and `agentshield_runtime` from `docs/supabase-runtime-role.sql`. Use a secret manager. Do not use the service role as `DATABASE_URL`.
2. Confirm the runtime role can read and write the nine tables with forced RLS, and that it cannot create, alter, drop, or grant.
3. Confirm `anon` and `authenticated` cannot read application tables and that the Data API stays disabled.
4. Verify the existing cloud schema and which migrations are already applied. Confirm `0001`, `0002`, and `0003` are already represented. Apply only migrations that are genuinely pending, expected to be `0004`. Use `CREATE INDEX CONCURRENTLY` outside a transaction if that table is large. A fresh database needs a separately reviewed procedure. Do not reapply `0001` through `0003` to the existing project.
5. Set Render to one worker. Set `ENVIRONMENT=production`, a pepper of at least 32 random characters, and a database URL whose only query parameter is `sslmode=verify-full`.
6. Confirm the live handshake verifies the certificate chain and the pooler hostname. `sslmode=require` is not sufficient.
7. Deploy the Next.js app as a same-origin proxy. Forward each `Set-Cookie` separately. After refresh, read `agentshield_csrf` and send `X-CSRF-Token`. Keep the session cookie HttpOnly.
8. Exercise registration, login, refresh, logout, CSRF rejection, and an agent mutation in a browser.
9. Point the platform health check at `/health` and treat it as liveness only.
10. Leave Gemini disabled unless a later change explicitly enables it.
11. Run an authorized advisory check before publication. Do not upgrade packages only to silence an unreviewed warning.
12. Publish only through the benchmark assembler after the production tree is committed. Keep the historical performance numbers and the unexplained 503s attached to their original runs.
