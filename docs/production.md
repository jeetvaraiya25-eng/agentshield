# Production configuration

This is the checklist for a later deployment. Nothing in this file has been deployed, and no cloud database has been contacted.

## Layout

Use one Render web service with one worker. The rate limiter and the Gemini limiter live in that process. They reset on restart and are not shared with another instance.

Recommended frontend path: the Next.js app on Vercel proxies API calls to Render on the same browser origin. Cookies are `Secure` and `SameSite=lax`. The browser does not call Render directly, so CORS can stay empty. Registration and login return `csrf_token` in JSON and two `Set-Cookie` headers. After a refresh, page JavaScript reads the non-HttpOnly `agentshield_csrf` cookie and sends it as `X-CSRF-Token`. The session cookie stays HttpOnly. The proxy must forward each `Set-Cookie` separately, and must forward `Cookie` and `X-CSRF-Token`. This has not been tested in a browser. The request and response details are in `docs/frontend-api-contract.md`.

A direct Vercel-to-Render browser call needs `SameSite=none`, `Secure` cookies, and an explicit `https` origin. JavaScript on Vercel cannot read a CSRF cookie set on Render. Keep the token from the login body. Do not disable CSRF. Third-party cookie limits can block that design. It is not the recommended path.

## Environment

Copy `backend/.env.example`. Generate the pepper locally and store it in the host's secret manager:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Do not commit the value. Production rejects a pepper shorter than 32 characters and rejects the known development peppers.

`ENVIRONMENT=production` also requires:

- `DATABASE_URL` whose only query parameter is `sslmode=verify-full`. A repeated `sslmode` is rejected because libpq keeps the last value. `host`, `hostaddr`, certificate paths, and a service name are rejected because they can separate the connected server from the name `verify-full` checks. `sslmode=require` encrypts the socket and does not prove the server's identity. `PGSSLMODE` does not override an explicit `sslmode`, and the production engine also passes `sslmode=verify-full` as a driver argument.
- The system trust store, or a CA file the host provides, must include the certificate that signed the database server. The hostname in the URL must match the certificate. For the Supabase pooler, that hostname is the pooler host, not a different project host. Do not point `sslrootcert` at a private file from the URL.
- `REQUEST_LIMIT_PROFILE` must not be `test`.
- `CORS_ORIGINS` is either empty, for the proxy, or a comma-separated list of `https://` origins with no wildcard and no path.
- `COOKIE_SAMESITE=lax` for the proxy, or `none` only for the direct cross-site design.
- `GEMINI_ENABLED=false` unless an operator later opts in. A bad Gemini setting disables explanations only. Authorization still runs.
- `API_DOCS_ENABLED` left false so `/docs` and `/openapi.json` stay off.

`/health` is the liveness check. It does not prove the database or Gemini is up.

## Database

The existing Supabase project already has migrations `0001`, `0002`, and `0003`. Before any cloud change, verify the schema and confirm those three are represented. Apply only a migration that is genuinely pending, which is expected to be `0004`. Do not reapply `0001` through `0003`. A fresh database needs a separately reviewed procedure and then the scripts in order. Use an administrative connection for migrations. The API runtime role is described in `docs/supabase-runtime-role.sql`. That script is a template. It has not been executed on Supabase.

One worker can hold `DB_POOL_SIZE + DB_MAX_OVERFLOW` connections. The defaults are 5 and 2, so 7. `pool_pre_ping` checks a connection when it is checked out. Connections are recycled after `DB_POOL_RECYCLE_SECONDS` (300). Checkout waits at most 5 seconds. New connections wait at most 5 seconds. Statements are limited to 10 seconds and lock waits to 3 seconds. Those PostgreSQL settings are not applied to SQLite. The benchmark replaces the engine with NullPool and does not use this pool. A later pass of the historical benchmark is not a new measurement of this pool.

The runtime role should `CONNECT`, `USAGE` on the schema, and `SELECT`, `INSERT`, `UPDATE`, `DELETE` on the application tables. It is `NOINHERIT` and `NOBYPASSRLS`, and it does not own the tables. RLS is enabled and forced. The runtime role gets one policy per table that allows its own statements, because the API enforces ownership. `anon` and `authenticated` receive no policies and no grants. `PUBLIC` loses `CREATE` on the schema. A later migration must grant the same table privileges and add the same runtime policy for every new table. The Supabase Data API stays disabled. Confirm the runtime role on the cloud project before calling those limits verified.

A rejected production configuration raises a validation error that does not include the database URL, pepper, password, or provider key. `repr` of a loaded settings object also omits those values.

## Measurements

The Milestone 17 performance numbers describe the implementation measured then. They are not measurements of this hardened code. The historical approved-payment runs attempted 300 requests, with 46 successful, 4 HTTP 500, 250 HTTP 503, and 254 unsuccessful. The cause is unknown. A later diagnostic of 100 measured operations succeeded and did not establish that cause. The security benchmark checks authorization behavior. It is not a performance result. The publication assembler still refuses a snapshot while production files differ from the last commit.

## Failures

A database error returns a fixed message and HTTP 503. It does not include the connection string. An execution that has called the simulator is not retried and is not moved back to `not_started`. Explanation reads close the database session before any Gemini call.
