# Production configuration

This is the checklist for a later deployment. Nothing in this file has been deployed. The existing Supabase project was inspected read-only. No cloud schema, role, or data change has been made.

## Layout

Use one Render web service with one worker. The rate limiter and the Gemini limiter live in that process. They reset on restart and are not shared with another instance.

Recommended frontend path: the Next.js app on Vercel proxies API calls to Render on the same browser origin. Cookies are `Secure` and `SameSite=lax`. The browser does not call Render directly, so CORS can stay empty. Registration and login return `csrf_token` in JSON and two `Set-Cookie` headers. After a refresh, page JavaScript reads the non-HttpOnly `agentshield_csrf` cookie and sends it as `X-CSRF-Token`. The session cookie stays HttpOnly. The proxy must forward each `Set-Cookie` separately, and must forward `Cookie` and `X-CSRF-Token`. This has not been tested in a browser. The request and response details are in `docs/frontend-api-contract.md`.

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

`/health` is the liveness check. It does not prove the database or Gemini is up.

## Database

The existing Supabase project already has migrations `0001`, `0002`, and `0003`. Before any cloud change, verify the schema and confirm those three are represented. Apply only a migration that is genuinely pending, which is expected to be `0004`. Do not reapply `0001` through `0003`. A fresh database needs a separately reviewed procedure and then the scripts in order. Use an administrative connection for migrations. The API runtime role is described in `docs/supabase-runtime-role.sql`. That script is a template. It has not been executed on Supabase.

One worker can hold `DB_POOL_SIZE + DB_MAX_OVERFLOW` connections. The defaults are 5 and 2, so 7. `pool_pre_ping` checks a connection when it is checked out. Connections are recycled after `DB_POOL_RECYCLE_SECONDS` (300). Checkout waits at most 5 seconds. New connections wait at most 5 seconds. The defaults remain a 10-second statement timeout and a 3-second lock timeout. Startup options are still sent, but the Supabase session pooler on port 5432 ignored them. Each new PostgreSQL connection, and each later checkout, sets those two values with `set_config` and reads them back. The statements use the validated integer settings, run with autocommit, and do not leave a transaction open. If the values cannot be confirmed, the connection is discarded. SQLite does not use this path. The benchmark still replaces the engine with NullPool and does not use this initializer. A later pass of the historical benchmark is not a new measurement of this pool, and it does not show that the historical approved-payment failures are fixed.

The existing Supabase tables are owned by `postgres`. That role is the migration object creator. `agentshield_migration` does not exist and is not part of the setup. The runtime role should `CONNECT`, have `USAGE` on the schema, and have `SELECT`, `INSERT`, `UPDATE`, and `DELETE` on the nine application tables. It is `LOGIN`, `NOINHERIT`, and `NOBYPASSRLS`. It must not own the tables, create roles or databases, or receive grant options or administrative membership. RLS is already enabled on the nine tables and is not yet forced. No application policy exists yet. The runtime role gets one policy per table that allows its own statements, because the API enforces ownership. Do not grant `anon`, `authenticated`, or `PUBLIC` a policy. Do not revoke privileges from every table in `public`; that would affect Supabase-managed objects. A later application migration must grant the same four privileges and add the same runtime policy for every new table. Default privileges are not changed. The Supabase Data API stays disabled, and that dashboard setting is not proven by database grants. Confirm the runtime role on the cloud project before calling those limits verified. This local administrative connection does not verify the runtime role or Render.

A rejected production configuration raises a validation error that does not include the database URL, pepper, password, or provider key. `repr` of a loaded settings object also omits those values.

## Measurements

The Milestone 17 performance numbers describe the implementation measured then. They are not measurements of this hardened code. The historical approved-payment runs attempted 300 requests, with 46 successful, 4 HTTP 500, 250 HTTP 503, and 254 unsuccessful. The cause is unknown. A later diagnostic of 100 measured operations succeeded and did not establish that cause. The security benchmark checks authorization behavior. It is not a performance result. The publication assembler still refuses a snapshot while production files differ from the last commit.

## Failures

A database error returns a fixed message and HTTP 503. It does not include the connection string. An execution that has called the simulator is not retried and is not moved back to `not_started`. Explanation reads close the database session before any Gemini call.
