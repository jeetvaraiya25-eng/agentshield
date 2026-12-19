# Production configuration

The application is deployed. The website is https://agentshield-five-theta.vercel.app. The browser and the Python SDK call that origin's `/api` routes. Vercel proxies those routes to the Render service at https://agentshield-cok0.onrender.com. Render uses one worker and connects to Supabase PostgreSQL as `agentshield_runtime` with `sslmode=verify-full`.

The notes below include the original pre-deployment checklist and the historical performance failures. Where an earlier sentence says a cloud step is still pending, the deployed-state section is the current record. Do not reapply migrations `0001` through `0004`.

## Deployed state

- Frontend: Vite project in `frontend/`, built with `npm run build`. The repository-relative generated directory is `frontend/dist`. If the Vercel root directory is `frontend`, the hosting output directory is `dist`. It is not a Next.js application.
- Proxy: `frontend/api/index.js` and `frontend/vercel.json`. The committed function `maxDuration` is 120 seconds. The exact effective platform duration was not independently measured. The proxy waits 90 seconds. The browser waits 100 seconds.
- Human traffic uses the Vercel origin. Session cookies are `Secure` and `SameSite=lax` in production. The proxy forwards each `Set-Cookie` separately, plus `Cookie` and `X-CSRF-Token`. This path was exercised in a browser during production acceptance.
- Database: migrations `0001` through `0004` are represented. `0005_policy_conditions.sql` and `0006_policy_limit.sql` are additive local migrations and have not been applied to production. Do not contact production Supabase from this work. Apply `0005`, then `0006`, only after the Phase 10 runbook: stop the incompatible backend, confirm old runtime sessions have closed, take the final frozen-state backup, replace the runtime credential, then migrate as `postgres`. Apply `0005` with `psql -1` and `ON_ERROR_STOP`. Apply `0006` without a second `-1`, because that file already contains `BEGIN` and `COMMIT`. Start only the new build. A pre-change build ignores `conditions` and would treat a version 2 allow as unconditional. Do not roll the application back to that build while a version 2 policy exists, and do not drop `0006` in order to run a build that can insert a 101st policy. `/health` is liveness only and returns `{"status":"ok","service":"agentshield-api"}`. `/ready` returns `{"status":"ready"}` only when the schema probe succeeds. `/ready`, approval decisions, and authorization requests probe the `0005` columns and a compatible `0006` trigger on that call. A previous success is not reused. A disabled, moved, or replaced trigger returns HTTP 503 and does not store an allow. The process cannot stop an older binary that an operator starts later. A later inspection recorded 24 indexes and 21 constraints. RLS is enabled and forced on the nine application tables. Runtime policies exist for `agentshield_runtime`. There is no `ON DELETE CASCADE`. `0006` adds a trigger and function, not a new table.
- The runtime role is `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`, `NOCREATEDB`, `NOCREATEROLE`, and `NOREPLICATION`. `docs/supabase-runtime-role.sql` remains a template and is not itself evidence that it was executed. The live role was verified separately.
- Ownership checks are in the API. The runtime policies allow that role's statements.
- `GEMINI_ENABLED` is false unless an operator sets it to a true value. Explanations then use `deterministic_fallback`. Gemini does not make policy decisions.
- Render auto-deploy is disabled. Rate limits are process-local and reset when the worker restarts. Login admission is described in [production-hardening.md](production-hardening.md). It does not use `X-Forwarded-For` or `X-Real-IP`.
- A public `/api/...` request keeps its endpoint. Vercel may normalize a conflicting `__agentshield_route` query so the original endpoint's normal response is returned. That behavior was observed. It is not a guarantee. Two different reserved values on `/api/index` return HTTP 400.
- Free-tier cold starts remain. Health is liveness only.

## Release procedure for migrations 0005 and 0006

These migrations are not on production. Do not apply them from this repository during a review. When an operator does apply them, follow [Phase 10 deployment runbook](phase10-deployment-runbook.md). The required order is:

1. Verify deployment controls, including Render auto-deploy disabled and the Vercel production-branch behavior.
2. Schedule the maintenance window.
3. Rehearse backup and isolated local restoration.
4. Stop production writes and the incompatible backend. Disable automatic restart of that build.
5. Confirm `agentshield_runtime` sessions have closed. A suspended HTTP service is not that proof.
6. Create and verify the final frozen-state recovery point. A live preliminary backup is not sufficient by itself.
7. Replace the runtime database credential with `psql` `\password`. This step is mandatory. Keep the existing `API_KEY_PEPPER`.
8. Confirm the previous credential cannot reconnect through the session-pooler route, then close that verification connection.
9. Confirm the replacement credential and restricted permissions, then close that verification connection.
10. Verify the migration owner is `postgres` and verify the migration file checksums.
11. Apply `0005_policy_conditions.sql` with `psql -1` and `ON_ERROR_STOP`.
12. Apply `0006_policy_limit.sql` with `ON_ERROR_STOP`. Do not add `psql -1`.
13. Confirm `policies` has `semantics_version`, `conditions`, and `revision`, and that `policies_limit_insert` is enabled on `policies` and calls `agentshield_reject_policy_overflow`. Existing rows keep revision 0. Do not delete a collection that already exceeds 100.
14. Deploy only the approved V2 backend. Saving Render environment variables can restart the currently selected build, so select the approved commit first and keep the service suspended until migrations succeed.
15. Require `GET /health` to return `{"status":"ok","service":"agentshield-api"}` and `GET /ready` to return `{"status":"ready"}`.
16. Deploy the compatible V2 frontend only after readiness succeeds. If the Vercel root directory is `frontend`, the hosting output directory is `dist`, not `frontend/dist`.
17. Run the controlled smoke tests. The 101st-policy check needs a disposable agent, paced creates, and explicit approval.
18. Publish the release only after the deployed commit identities are confirmed. If GitHub still lacks `hackathon-submission-2026-12-05`, publish that existing tag without moving it.

The runtime role is not a migration role. Do not grant it `BYPASSRLS`, ownership, or the right to disable triggers. A 503 from `/ready` means the schema probe failed. It does not name the missing object.

Roll back the application only to a build that still enforces version 2 conditions and the collection trigger. Do not roll back to a build that ignores `conditions`. Do not drop `0006` to make an older build start. If `0005` fails inside the required `psql -1` transaction, the previous columns remain. If it commits and the new build is not started, keep the old build stopped and restore the backup or start this build. The `0005` downgrade script refuses to drop the columns while a conditional policy remains.

Replacing the runtime password is a mandatory barrier, not an optional extra. Connections that were already open stay until that process exits, so the password change is not a substitute for stopping the old backend. Session-pooler caches do not make an old password safe. An operator who installs the new password into the old deployment can still start the old binary. This documentation change does not rotate a credential and does not change production configuration.

## Original checklist

This is the checklist written before the deployment above. Keep it as the record of the intended controls. The deployed-state section supersedes sentences that say the service, the runtime role, migration `0004`, or the browser proxy were still pending. The original inspection was read-only. Later phases created the runtime role and applied the remaining migration. This documentation phase does not change the database.

## Layout

Use one Render web service with one worker. The rate limiter, the login client counters, the Argon2id concurrency cap, and the Gemini limiter live in that process. They reset on restart and are not shared with another instance. A second worker would enforce its own copy.

Deployed frontend path: the Vite app on Vercel proxies API calls to Render on the same browser origin. Cookies are `Secure` and `SameSite=lax`. The browser does not call Render directly, so CORS can stay empty. Registration and login return `csrf_token` in JSON and two `Set-Cookie` headers. After a refresh, page JavaScript reads the non-HttpOnly `agentshield_csrf` cookie and sends it as `X-CSRF-Token`. The session cookie stays HttpOnly. The proxy forwards each `Set-Cookie` separately, and forwards `Cookie` and `X-CSRF-Token`. This path was tested in a browser during production acceptance. The request and response details are in `docs/frontend-api-contract.md`.

A direct Vercel-to-Render browser call needs `SameSite=none`, `Secure` cookies, and an explicit `https` origin. JavaScript on Vercel cannot read a CSRF cookie set on Render. Keep the token from the login body. Do not disable CSRF. Third-party cookie limits can block that design. It is not the recommended path.

## Environment

Copy `backend/.env.example`. Reuse the existing `API_KEY_PEPPER` for this application and store that same value in the host's secret manager. Do not generate a replacement while deploying. A new pepper would invalidate existing agent credentials and sessions. Production rejects a pepper shorter than 32 characters and rejects the known development peppers.

`ENVIRONMENT=production` also requires:

- `DATABASE_URL` whose only query parameter is `sslmode=verify-full`. A repeated `sslmode` is rejected because libpq keeps the last value. `host`, `hostaddr`, certificate paths, and a service name are rejected because they can separate the connected server from the name `verify-full` checks. `sslmode=require` encrypts the socket and does not prove the server's identity. `PGSSLMODE` does not override an explicit `sslmode`, and the production engine also passes `sslmode=verify-full` as a driver argument.
- `PGSSLROOTCERT` must be an absolute path to the official Supabase production CA file, `prod-ca-2021.crt`. Download it from the project's Database Settings SSL configuration, or use the copy published in the official Supabase CLI source. The production engine passes that path to libpq as `sslrootcert` without putting it in the URL. `PGSSLROOTCERT=system` is rejected. The operating-system trust store did not verify the session pooler. libpq's default per-user root file is not the Supabase CA. The certificate presented by the server is not saved or trusted by itself. The URL hostname must be the session-pooler hostname. A direct-database hostname is a different certificate check.
- `REQUEST_LIMIT_PROFILE` must not be `test`.
- `CORS_ORIGINS` is either empty, for the proxy, or a comma-separated list of `https://` origins with no wildcard and no path.
- `COOKIE_SAMESITE=lax` for the proxy, or `none` only for the direct cross-site design.
- `GEMINI_ENABLED=false` unless an operator later opts in. A bad Gemini setting disables explanations only. Authorization still runs.
- `API_DOCS_ENABLED` left false so `/docs` and `/openapi.json` stay off.

`/health` is the liveness check. It returns `{"status":"ok","service":"agentshield-api"}` and does not prove the database or Gemini is up. `/ready` is the readiness check.

## Hosting controls for the V2 release

These settings are requirements. Dashboard labels that are not recorded here must be confirmed manually. Do not invent a control.

- Deploy the exact approved commit. Do not deploy a moving branch tip unless the dashboard shows that tip is the approved commit.
- Keep Render auto-deploy disabled. Select the approved V2 commit before changing `DATABASE_URL`. Saving environment variables can restart the currently selected build.
- Keep `REQUEST_LIMIT_PROFILE` unset. Production refuses `test`.
- Keep `AGENTSHIELD_API_ORIGIN` server-side only. Do not prefix it with `VITE_`. Do not put it in a preview environment that can reach production data.
- Do not deploy the V2 frontend before the V2 backend returns `/ready`.
- While the old backend is stopped, the old frontend may still load. API writes are unavailable. That is the maintenance barrier. Do not treat a loading page as a healthy backend.
- If Vercel production deploys from `main`, do not update `main` until the V2 backend is ready and the frontend deploy is intended.
- Confirm manually: Vercel production branch, preview behavior, function duration, Render root directory, build command, start command, Python version, and whether the dashboard can pin an exact commit.

## Database

The deployed Supabase project represents migrations `0001`, `0002`, `0003`, and `0004`. Do not reapply them. A fresh database needs a separately reviewed procedure and then the scripts in order. Use an administrative connection for migrations. The API runtime role is described in `docs/supabase-runtime-role.sql`. That file is a template. The live role was created and verified outside that file.

One worker can hold `DB_POOL_SIZE + DB_MAX_OVERFLOW` connections. The defaults are 5 and 2, so 7. `pool_pre_ping` checks a connection when it is checked out. Connections are recycled after `DB_POOL_RECYCLE_SECONDS` (300). Checkout waits at most 5 seconds. New connections wait at most 5 seconds. The defaults remain a 10-second statement timeout and a 3-second lock timeout. Startup options are still sent, but the Supabase session pooler on port 5432 ignored them. Each new PostgreSQL connection, and each later checkout, sets those two values with `set_config` and reads them back. The statements use the validated integer settings, run with autocommit, and do not leave a transaction open. If the values cannot be confirmed, the connection is discarded. SQLite does not use this path. The benchmark still replaces the engine with NullPool and does not use this initializer. A later pass of the historical benchmark is not a new measurement of this pool, and it does not show that the historical approved-payment failures are fixed.

The existing Supabase tables are owned by `postgres`. That role is the migration object creator. `agentshield_migration` does not exist and is not part of the setup. The deployed runtime role can `CONNECT`, has `USAGE` on the schema, and has `SELECT`, `INSERT`, `UPDATE`, and `DELETE` on the nine application tables. It is `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`, `NOCREATEDB`, `NOCREATEROLE`, and `NOREPLICATION`. It does not own the tables. RLS is enabled and forced on the nine tables. Runtime policies exist for `agentshield_runtime`. Each policy allows that role's own statements, because the API enforces ownership. Do not grant `anon`, `authenticated`, or `PUBLIC` a policy. Do not revoke privileges from every table in `public`; that would affect Supabase-managed objects. A later application migration must grant the same four privileges and add the same runtime policy for every new table. Default privileges are not changed. The Supabase Data API dashboard toggle is not proven by database grants.

A rejected production configuration raises a validation error that does not include the database URL, pepper, password, or provider key. `repr` of a loaded settings object also omits those values.

## Measurements

The Milestone 17 performance numbers describe the implementation measured then. They are not measurements of this hardened code. The historical approved-payment runs attempted 300 requests, with 46 successful, 4 HTTP 500, 250 HTTP 503, and 254 unsuccessful. The cause is unknown. A later diagnostic of 100 measured operations succeeded and did not establish that cause. The security benchmark checks authorization behavior. It is not a performance result. The publication assembler still refuses a snapshot while production files differ from the last commit.

## Failures

A database error returns a fixed message and HTTP 503. It does not include the connection string. An execution that has called the simulator is not retried and is not moved back to `not_started`. Explanation reads close the database session before any Gemini call.
