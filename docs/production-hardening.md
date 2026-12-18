# Production hardening summary

This file records the Milestone 18 findings. Later deployment work completed the cloud role, migration `0004`, the Vite proxy, and browser acceptance. Those current facts are in [architecture.md](architecture.md) and [production.md](production.md). The historical PostgreSQL 503 results in M18-07 remain unresolved. This file does not establish that every future deployment is safe.

## Findings

| Finding | Status | Evidence |
| --- | --- | --- |
| M18-01 Test imports could load `backend/.env` before isolation | Resolved locally | Backend, SDK, and benchmark entry points set a local database and clear Supabase and Gemini before importing the application. A cloud-looking environment is replaced. libpq can still bypass the Python socket guard. |
| M18-02 Routes other than Gemini had no rate limit | Resolved locally | Login, registration, credentials, agents, submit, execute, status, approval, mutation, read, explain, invalid credentials, invalid sessions, and missing authentication have process-local budgets. |
| M18-03 No enforced database role, verified TLS, or production migration | Completed in a later deployment | Production still requires `sslmode=verify-full` and the official CA path. A later inspection found `agentshield_runtime`, forced RLS, and migration `0004` represented on Supabase. The Data API dashboard toggle is still not proven by grants. |
| M18-04 Execution responses could return raw simulator fields | Resolved locally | Human reads, status reads, and execute responses pass through the result allowlist. |
| M18-05 Audit rows could disagree with the action's agent | Resolved locally | Audit reads require the action's agent to match the audit row, or no action reference. |
| M18-06 Large bodies and high offsets | Resolved locally | Body size, argument size, and offset are capped. `X-Next-Cursor` continues past offset 10000. |
| M18-07 Historical PostgreSQL 503s during approved-payment execution | Unresolved | Three historical runs remain unexplained. A later 100-sample diagnostic succeeded and did not identify the cause. |
| M18-08 Production cookies, CORS, headers, and documentation exposure | Mitigated, later exercised in a browser | Fail-closed settings, security headers, restricted CORS, and hidden production docs are implemented and covered by local tests. Production acceptance later used the Vite same-origin proxy. |
| M18-09 Registration returns 409 for an existing email | Accepted documented limitation | The status stays 409. Rate limits slow probing and do not remove the distinction. |
| M18-10 Foreign-key and list indexes were missing | Resolved locally and later on Supabase | `0004_production_indexes.sql` matches the model metadata. A later production inspection recorded the expected index set, 24 indexes in total. Do not reapply the script. |
| M18-11 Database failures named the environment file | Resolved locally | The public message is `Database is not configured.` |
| M18-12 Execution can race and is not exactly-once | Accepted documented limitation | The claim is at-most-once. A finished simulator call is not returned to `not_started` and is not retried by the SDK. |
| M18-13 Gemini and request limits are per process | Accepted documented limitation | One Render worker is the documented deployment. Limits reset on restart and are not shared. |
| Login availability | Mitigated locally | One client cannot spend another client's login attempts. Account-wide failure memory and a 3-attempt clean reserve remain. See the login section below. |
| M18-14 Dependencies were not checked against an advisory database | Assessed within OSV coverage | Phase 19B.1 ran six OSV audits and found no known advisories. That result does not prove the application is free of vulnerabilities. No dependency was upgraded. |

## Milestone 19 checklist

The deployed service later completed items 1, 2, 4, 5, 7, 8, 9, and 10, with the frontend implemented as Vite rather than Next.js. Item 3 remains limited: database grants do not prove the Data API dashboard toggle. Item 6's timeout behavior is implemented. The exact effective Vercel function duration was not independently measured. Item 11 is the Phase 19B.1 OSV result in M18-14, not a new audit. Item 12 still applies to any future benchmark publication. Do not repeat the completed cloud steps.

1. `agentshield_runtime` exists. `docs/supabase-runtime-role.sql` is still a template and was not the execution record. The table owner remains `postgres`. `agentshield_migration` was not created. The service role is not `DATABASE_URL`. The existing `API_KEY_PEPPER` was preserved.
2. The runtime role reads and writes the nine tables with forced RLS. It is not a superuser and cannot bypass RLS.
3. Confirm `anon` and `authenticated` cannot read application tables and that the Data API stays disabled. Database grants alone do not prove the dashboard toggle.
4. The cloud schema matches migrations `0001` through `0004`. Do not reapply them.
5. Render is one worker. The intended runtime is Python 3.14.8. `ENVIRONMENT=production`. `DATABASE_URL` uses only `sslmode=verify-full`. `PGSSLROOTCERT` is the absolute path of the official `prod-ca-2021.crt` file. Do not use `sslmode=require` or `PGSSLROOTCERT=system`.
6. The session pooler ignores startup timeout options. The application sets and confirms the 10-second statement timeout and 3-second lock timeout on each PostgreSQL connection and checkout.
7. The Vite app is the same-origin proxy. It forwards each `Set-Cookie` separately. After refresh, the page reads `agentshield_csrf` and sends `X-CSRF-Token`. The session cookie stays HttpOnly.
8. Registration, login, refresh, logout, and agent mutations were exercised in a browser during production acceptance.
9. `/health` is liveness only.
10. Gemini stays disabled unless a later change explicitly enables it.
11. Phase 19B.1 ran six OSV audits and found no known advisories. That result does not prove the application is free of vulnerabilities. No dependency was upgraded.
12. Publish a new benchmark only through the benchmark assembler after the production tree is committed. Keep the historical performance numbers and the unexplained 503s attached to their original runs.

## Login abuse protection

`POST /auth/login` no longer spends a per-email attempt budget before checking the password. The browser asks `POST /auth/client` for an HttpOnly `agentshield_client` cookie. The cookie is `id.nonce.hmac`. The HMAC uses the existing `API_KEY_PEPPER` through `hash_secret`. A missing, malformed, or bad MAC shares the anonymous id. Calling `/auth/client` again with a valid cookie does not mint a new id. Issuing a cookie is limited to 30 per process per minute.

A client gets 5 login attempts per minute and is stopped for 10 minutes after 5 failures. The process admits 30 login verifications per minute. One normalized email admits 12 password verifications in 10 minutes. That reservation is atomic, and a correct password releases it. After those 12 are recorded, a client that has not previously completed authentication for that email is refused before Argon2id. A browser that has completed registration or login for that email receives an HttpOnly `agentshield_prior` marker, bound to that email and that client id. That marker can use 3 further attempts in the same window. A newly issued cookie does not receive those attempts. The marker proves only that this server accepted a password for this email on this client id. It does not prove a distinct person or a trusted device. A first login on a browser that has never authenticated, and a browser whose cookies were cleared, can still be delayed until the window moves.

Argon2id verification, including registration hashing, allows 4 concurrent operations. The limiter does not sleep and does not queue. A request that cannot start, or that fails before a password result, drops its reservation. A wrong password keeps the reservation and records a failure. A correct password keeps the reservation and does not record a failure. Unknown emails still run the dummy comparison. The 401 text stays `Invalid email or password.`

The Vercel proxy forwards `Cookie` and `Set-Cookie`. It does not forward `X-Forwarded-For`, `X-Real-IP`, or a client address. The API does not read those headers. A direct request to Render cannot present a trusted proxy identity. No new shared secret was added. Render's own forwarding behavior was not treated as a guarantee.

These counters are process-local. A restart clears them. The cookie remains valid. A second worker would keep a separate copy. This does not claim protection against every denial-of-service condition. The process-wide verification budget and the shared hash cap can still delay unrelated logins. Cookieless callers share the anonymous bucket and can limit each other. Registration uses separate keys and the same hash cap. Logout does not clear the client cookie. Session cookies, CSRF, and Argon2id parameters are unchanged. Agent, approval, policy, and SDK budgets are unchanged.
