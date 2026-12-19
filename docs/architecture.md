# Architecture

The deployed path is:

```mermaid
flowchart LR
  browser[Browser]
  vercel[Vercel_same_origin_proxy]
  render[Render_FastAPI]
  db[Supabase_PostgreSQL]
  browser -->|"HTTPS_session_and_CSRF"| vercel
  vercel -->|"HTTPS_forwarded_cookies"| render
  render -->|"TLS_verify_full"| db
```

The agent path is separate from the human session:

```mermaid
flowchart LR
  sdk[Python_SDK]
  vercel[Vercel_api_proxy]
  render[Render_FastAPI]
  sim[Registered_simulator]
  sdk -->|"Bearer_agent_key"| vercel
  vercel --> render
  render -->|"only_after_revalidation"| sim
```

Production website: [https://agentshield-five-theta.vercel.app](https://agentshield-five-theta.vercel.app).

Production API origin used by the proxy: `https://agentshield-cok0.onrender.com`. The browser and the SDK use the Vercel origin's `/api` prefix. They do not call Render directly.

## Human session

Registration and login create a server-side session. The session cookie is HttpOnly. A separate readable cookie carries the CSRF token. State-changing human requests send `X-CSRF-Token`. The dashboard keeps that token in memory or reads the CSRF cookie. It does not copy the session cookie into JavaScript storage.

The auth screen asks `POST /auth/client` for an HttpOnly client cookie before submitting credentials. Login limits follow that cookie. A successful registration or login also sets `agentshield_prior` for that email and client id. Logout does not remove either cookie. The Vercel proxy forwards `Cookie` and `Set-Cookie` and does not forward a client address. Direct requests to Render cannot choose a client id with a forwarding header. A valid cookie is an HMAC using the existing API key pepper. The counters live in the one backend process.

After a refresh, the current API does not return the person's name. Settings shows "Your account" until the next sign-in.

## Agent credentials

An agent belongs to one user. Creating a credential returns an API key once. The database stores a hash. Later dashboard reads do not return the secret. Revocation disables that credential. It does not revoke other credentials for the same agent. SDK requests use `Authorization: Bearer` and include the agent id in the action body. A key for a different agent does not authorize the request.

## Policy evaluation

`backend/app/security/policy_engine.py` is deterministic. It does not call a model.

Legacy policies are semantics version 1 with an empty condition list. Their behavior is unchanged:

- An enabled policy matches when the agent id matches and the tool and action match, including a blank field, `*`, or `any`.
- The lowest numeric priority among legacy matches wins.
- Equal priorities choose the more restrictive effect: `BLOCK`, then `REQUIRE_APPROVAL`, then `ALLOW`.
- No match is `BLOCK`. The reason states that no enabled policy matched.

Semantics version 2 adds a conjunction of typed conditions on an exact supported tool and action. A condition that does not match makes that policy inapplicable. It does not forbid the requests it does not match. A version 2 `ALLOW` therefore does not restrict a broader legacy `ALLOW`. A cap has to be a version 2 `BLOCK` or `REQUIRE_APPROVAL`, or the absence of a broader allow. A condition that cannot be evaluated, a stored condition that cannot be read, an unsupported semantics version, or arguments that fail the simulator schema blocks the request. Those failures do not become an unconditional allow. A matching `BLOCK` or `REQUIRE_APPROVAL` is not overridden by a broader `ALLOW`. Priority still orders legacy policies among themselves, and it selects which policy is cited when two conditional results are equally restrictive. It cannot turn a matching restriction into an allow.

An explicit legacy `BLOCK` cites that policy with reason code `legacy_match`. A block caused by no matching policy uses `no_match` and does not cite a policy. A conditional-only agent can allow a request when a version 2 `ALLOW` matches.

The `resource` field is stored and included in the request hash. The policy engine and the four simulators do not read it. A value there cannot widen or bypass an argument condition, and it does not change the simulated result.

Payment amounts are the simulator's positive integers, from 1 through 1000000. They are not major or minor currency units. `recipient` is an optional simulated application label, not a verified bank beneficiary. It is case-sensitive, limited to 64 characters from letters, digits, period, underscore, and hyphen, and is included in the existing request hash when present. A recipient restriction fails closed when the field is missing or invalid. A broader allow does not bypass it. Email, file, and database conditions use the fields those simulators already accept. File checks are lexical. They do not contain a process or follow a symlink. Email and payment simulators return a fixed result and do not contact a network or a bank. An agent holds at most 100 policies. The cap rejects another insert. It does not delete or skip a stored policy. SQLite enforces it with a before-insert trigger on the database file, so another connection or process sees the same count. PostgreSQL enforces it with migration `0006`. A missing policy column makes the decision path return HTTP 503 before it stores an allow. The process does not probe the schema at startup. An older build started after the migration can still ignore conditions. Stop that process before it serves traffic.

`policies.revision` increments on each saved update. Every policy update and delete must send `expected_revision`. A missing revision is HTTP 422 with `Send the policy revision with this update.` or `Send the policy revision with this delete.` A mismatch is HTTP 409 and the row stays as it was. This applies to `effect`, `priority`, `enabled`, `tool`, `action`, `conditions`, `semantics_version`, and delete. The dashboard sends the revision it loaded and does not retry a 409. An older client that omits the revision is rejected and cannot weaken or remove a newer restriction. Omitting `conditions` on `PATCH` keeps them. `null` is rejected. Sending version 1 while conditions are still stored is rejected. Clearing restrictions requires an explicit version 1 and an empty condition list. The API rejects a missing revision before it writes. Database write protection also catches two transactions that loaded the same revision.

Deploy by following the Phase 10 runbook: stop every older application process, confirm old runtime sessions have closed, take the final frozen-state backup, replace the runtime credential, apply migration `0005` with `psql -1` and `ON_ERROR_STOP`, apply `0006`, then start only this build. A pre-change build reads the old columns and ignores conditions. Do not start it after `0005`. The downgrade script refuses to drop the columns while any conditional policy remains, and dropping them would not make that older build safe to run against the upgraded database. Do not drop the `0006` limit trigger and then run a build that inserts without the same check. `/health` only shows that the process is running. `/ready`, approval decisions, and every authorization or execution request probe `policies.semantics_version`, `policies.conditions`, `policies.revision`, and a compatible `policies_limit_insert` trigger on that call. A previous success is not reused. The trigger must be an enabled BEFORE INSERT row trigger on `policies` whose function still locks the agent row and rejects a 101st policy. A disabled trigger, a trigger on another table, or a replaced function is HTTP 503. The public error does not name the missing object or store an allow. The probe does not lock the trigger for the rest of the request. Only a migration operator can change it after the probe. The runtime role cannot. This build cannot stop an older binary from starting. `PolicyRead` returns `revision`. The dashboard sends that revision on every policy update and delete. A stale form receives HTTP 409 and is not submitted again. The public audit response includes `policy_reason_code` only for the six known codes. Historical rows without it stay null.

The stored decision and the lifecycle status are written when the action is created. A later human decision changes the lifecycle. It does not rewrite the policy decision. Approving a pending request checks the current policies and refuses the approval when the current decision is `BLOCK`. Execution evaluates the stored arguments again. A policy change and the simulator call are not one atomic transaction: the recheck happens before the claim is released and the simulator runs.

## Human approval

`REQUIRE_APPROVAL` creates a pending approval. The decision window is `APPROVAL_TTL_HOURS`, default 24, measured from creation. Approving sets a second window of the same length from the decision time. The server's `effectively_expired` flag is the authority. An expired pending approval cannot be decided. An expired approval cannot be executed. Rejecting the approval does not run the simulator.

Approving or rejecting is `POST /approvals/{id}/decision` with the session cookie and CSRF token. That route does not execute the action.

## Execution

`POST /actions/{id}/execute` is the only route that can call a simulator. Before the call it checks the credential, the active agent, the current policy, the stored request hash, and the approval state. A policy change that no longer permits the action prevents execution.

The claim is at-most-once. A second execute of a finished action returns HTTP 409 with the detail `This action cannot be executed again.` A blocked action returns HTTP 403 and is stored as `prevented` with reason `decision_block`. Invalid simulator arguments are stored as `prevented` with reason `invalid_arguments` and return HTTP 403 with the detail `The stored arguments are not valid for this tool.` The simulator is not called.

A successful result is one of the four simulated outcomes: email `sent`, file `deleted`, payment `charged`, or database `read` with `row_count` 1. `database/read` does not run SQL.

The SDK returns `Execution` only when `execution_status` is `succeeded` and the result matches that allowlist. The repository SDK raises `RequestRejected` for the exact invalid-argument detail and does not send that POST again. An execute response it does not recognize, including any other HTTP 403, becomes `UncertainExecution`. A copy of version `0.1.0` installed before this correction still classifies the invalid-argument detail as `UncertainExecution`.

## Explanations

`POST /actions/{id}/explain` requires the human session and CSRF token. It is owner-scoped. It closes the database session before any provider call and does not commit. Gemini, when enabled, may choose one predefined statement code. The displayed sentence is local. With `GEMINI_ENABLED` false, or when the provider is rejected, the source is `deterministic_fallback`. Gemini does not allow, block, approve, reject, or execute.

## Audit

Decision, approval, and execution events are written to `audit_logs` for the owning user. The dashboard reads the sanitized audit route. It does not expose secrets, peppers, or raw credentials.

## Database controls

The API connects as `agentshield_runtime`. That role is `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`, `NOCREATEDB`, `NOCREATEROLE`, and `NOREPLICATION`. Connecting as the bare role name fails. The login name includes the project suffix. The password is not stored in this repository.

RLS is enabled and forced on the nine application tables. The runtime policies permit that role's statements. Tenant isolation is enforced in the API by owner and agent checks. There is no `ON DELETE CASCADE`. The application deletes dependent rows in order: audit logs, approvals, action requests, policies, agent credentials, agents, sessions, then the user.

`DATABASE_URL` uses `sslmode=verify-full` and no `sslrootcert` parameter. `PGSSLROOTCERT` points at the official Supabase CA file. The session pooler ignores startup options such as statement and lock timeouts. Those limits are set by the application after connect. The pool defaults are 5 connections plus 2 overflow. Production uses one worker.

## Proxy and hosting limits

The Vercel function in `frontend/api/index.js` forwards one request. It does not follow redirects and does not retry. It forwards `Cookie`, `Authorization`, `Content-Type`, and `X-CSRF-Token`, and returns each `Set-Cookie` without a `Domain` attribute. Responses use `Cache-Control: no-store`.

The committed `maxDuration` is 120 seconds. The exact effective Vercel duration was not independently measured. The upstream wait is 90 seconds. The browser wait is 100 seconds.

A public API path keeps its endpoint and its authentication requirements. Vercel may normalize a conflicting reserved `__agentshield_route` value so the original endpoint's normal response is returned. Two different reserved values on the internal `/api/index` entry return HTTP 400 with `The API route was rejected.`

Free-tier Render can cold-start. Health is a liveness read. It does not prove the database is ready. Rate limits live in the worker process and reset on restart. They are not a distributed quota.

## What this design does not do

It does not wrap tools that the agent calls without going through AgentShield. It does not provide exactly-once execution across a lost response. It does not use Gemini as a policy engine.
