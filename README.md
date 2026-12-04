# AgentShield

AgentShield is a runtime permission layer for AI agents. A protected tool call is allowed, blocked, or held for a person. The policy decision, the human approval, and the simulated execution are separate records.

The live website is [https://agentshield-five-theta.vercel.app](https://agentshield-five-theta.vercel.app). The API is reached through that site. The browser does not call the backend host directly.

Account creation and sign-in use email and password. Google and GitHub sign-in are not available. At a viewport of 768px or narrower, the header section links and Sign in are inside the menu opened by the Open menu control. That panel is the header width minus 24px. The header Get started control is hidden at that width. The hero and the footer still offer Get started and Sign in. Wider viewports show the section links and Get started in the header.

AgentShield controls only calls that reach it. A tool the agent invokes outside this path is not governed by these policies.

## Problem

An agent that can send mail, change files, move money, or read data needs a decision before the action runs. Logging the action afterward does not stop it. A dashboard that only displays activity is not an enforcement point.

## Solution

The agent submits the request through the AgentShield API. A deterministic policy engine chooses `ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL`. No matching enabled policy is `BLOCK`. A held request waits for the account owner. Execution is a second request. The backend checks the credential, the agent, the current policy, and any approval again before it calls a simulator.

The four tools are simulators. They do not send email, delete files, charge payments, or query an external database.

## Who it is for

- A developer connecting an agent to a small set of sensitive operations.
- An operator who wants to approve or reject a held request and keep an audit record.
- A reviewer who needs a reproducible local security evaluation, separate from production traffic.

## Features

- Per-agent policies with priority and a restrictive tie-break.
- Default deny when nothing matches.
- Human approval with an expiration window. Approval does not execute the action.
- One-time agent API keys. The dashboard shows a new key once.
- Human sessions with an HttpOnly cookie and a CSRF token on mutations.
- Replay protection for a second execution of the same action.
- Audit records for decisions, approvals, and execution outcomes.
- Optional explanations. With Gemini disabled, the explanation is a fixed local sentence. Gemini does not make the policy decision.
- A Python SDK that does not retry an uncertain submission or execution.
- A recorded 100-scenario security evaluation. See [Security evidence](docs/security-evidence.md).

## Architecture

```mermaid
flowchart LR
  browser[Browser]
  vercel[Vercel_Vite_and_proxy]
  sdk[Python_SDK]
  render[Render_FastAPI]
  db[Supabase_PostgreSQL]
  browser --> vercel
  sdk --> vercel
  vercel --> render
  render --> db
```

The production path is browser or SDK, then the Vercel same-origin `/api` proxy, then the Render FastAPI service, then Supabase PostgreSQL. Details are in [Architecture](docs/architecture.md).

## Policy workflow

```mermaid
flowchart TD
  submit[Agent_submits_action]
  decide[Policy_engine]
  allow[ALLOW_stored]
  block[BLOCK_stored]
  ask[REQUIRE_APPROVAL_stored]
  human[Person_approves_or_rejects]
  execute[Separate_execute_request]
  simulator[Registered_simulator]
  submit --> decide
  decide --> allow
  decide --> block
  decide --> ask
  ask --> human
  allow --> execute
  human --> execute
  execute --> simulator
```

Lower numeric priority wins. Equal priorities choose `BLOCK`, then `REQUIRE_APPROVAL`, then `ALLOW`. A disabled policy does not match. A blank tool or action, or the text `*` or `any`, matches every value in that field.

## Stack

- Frontend: React 18 and Vite, deployed on Vercel.
- Backend: FastAPI on Render, Python 3.14.8 in the intended production runtime.
- Database: Supabase PostgreSQL, TLS `verify-full`, runtime role `agentshield_runtime`.
- SDK: synchronous Python client using `httpx` and `pydantic`. Python 3.11 or newer.
- Evaluation: local SQLite for 98 scenarios and local PostgreSQL for 2 concurrency scenarios.

## Repository

```text
backend/     FastAPI application, migrations, and API tests
frontend/    Vite dashboard and the Vercel API proxy
sdk/         Python client
benchmark/   Local security scenarios and historical performance records
docs/        Architecture, production, SDK, evaluation, and demo guides
```

## Local installation

Use Python 3.11 or newer for the SDK. The backend virtual environment used for this repository is Python 3.14. Node.js 22.12 or newer builds the frontend. Vite 8 also accepts Node.js `^20.19.0`.

Backend:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Copy `backend/.env.example` to `backend/.env` and replace the placeholders. Do not commit that file. For a local SQLite database, set `DATABASE_URL` to a `sqlite+pysqlite:///` URL. Starting the API does not create tables. For SQLite, the application tests create tables themselves. For PostgreSQL, apply the migrations below before use.

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend, from `frontend/`:

```bash
npm ci
npm run dev
```

The development server proxies `/api` to `http://127.0.0.1:8000` unless `AGENTSHIELD_DEV_API_ORIGIN` names another loopback origin.

SDK, from `sdk/`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[test]"
```

The package is not published on PyPI.

## Environment variable names

Set values in the host secret store or a local ignored env file. Names only:

- `DATABASE_URL`, `PGSSLROOTCERT`
- `ENVIRONMENT`, `API_KEY_PEPPER`, `API_DOCS_ENABLED`
- `CORS_ORIGINS`, `COOKIE_SAMESITE`
- `SESSION_TTL_HOURS`, `APPROVAL_TTL_HOURS`, `EXECUTION_CLAIM_TIMEOUT_SECONDS`
- `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT_SECONDS`, `DB_CONNECT_TIMEOUT_SECONDS`, `DB_STATEMENT_TIMEOUT_SECONDS`, `DB_LOCK_TIMEOUT_SECONDS`, `DB_POOL_RECYCLE_SECONDS`
- `GEMINI_ENABLED`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_OUTPUT_TOKENS`, `GEMINI_MAX_OUTPUT_CHARS`, `GEMINI_MAX_CONCURRENT_REQUESTS`, `GEMINI_USER_REQUESTS_PER_MINUTE`, `GEMINI_GLOBAL_REQUESTS_PER_MINUTE`, `GEMINI_RATE_LIMIT_MAX_USERS`
- `SUPABASE_URL`, `SUPABASE_KEY` (not used as the API database login)
- `AGENTSHIELD_API_ORIGIN` on Vercel, server-side only
- `AGENTSHIELD_DEV_API_ORIGIN` for the local Vite proxy
- `AGENTSHIELD_BASE_URL`, `AGENTSHIELD_API_KEY`, and `AGENTSHIELD_AGENT_ID` for an SDK process

Production requires `ENVIRONMENT=production`, `GEMINI_ENABLED=false` unless an operator later opts in, `API_DOCS_ENABLED` left false, and `DATABASE_URL` with `sslmode=verify-full` only. `PGSSLROOTCERT` is the absolute path of the official Supabase CA file. The production examples and checks are in [Production](docs/production.md).

## Migrations

Apply these PostgreSQL scripts in order, with an administrative connection. The API does not migrate itself.

1. `backend/migrations/0001_initial_schema.sql`
2. `backend/migrations/0002_auth_hardening.sql`
3. `backend/migrations/0003_tool_execution.sql`
4. `backend/migrations/0004_production_indexes.sql`

The deployed database already represents these four scripts. Do not reapply them. See [backend/migrations/README.md](backend/migrations/README.md).

## Tests

```bash
cd frontend && npm test
cd backend && .venv/bin/python -m pytest
cd sdk && .venv/bin/python -m pytest
```

The frontend suite recorded with this commit is 49 passing tests. Backend and SDK suites are separate. The security evaluation is also separate: it is a local benchmark, not `npm test`.

## Production

| Piece | Location |
| --- | --- |
| Website | https://agentshield-five-theta.vercel.app |
| API used by the browser and SDK | `https://agentshield-five-theta.vercel.app/api` |
| Backend process | Render service `agentshield-cok0` |
| Database | Supabase PostgreSQL through the session pooler |

Vercel installs with `npm ci`, builds with `npm run build`, and publishes `frontend/dist`. The committed function `maxDuration` is 120 seconds. The exact effective platform duration was not independently measured. The proxy waits 90 seconds. The browser waits 100 seconds. Render auto-deploy is disabled for this project. One Render worker holds the process-local rate limits. Those limits reset on restart and are not shared.

A public `/api/...` request keeps that endpoint. Vercel may normalize a conflicting `__agentshield_route` query so the original endpoint's normal response is returned. That normalization was observed. It is not a guarantee. Two different reserved values on `/api/index` are rejected with HTTP 400.

## SDK integration

```python
import os
from agentshield import AgentShield

with AgentShield(
    api_key=os.environ["AGENTSHIELD_API_KEY"],
    base_url=os.environ["AGENTSHIELD_BASE_URL"],
    agent_id=os.environ["AGENTSHIELD_AGENT_ID"],
) as client:
    submitted = client.submit(
        "email",
        "send",
        {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
    )
    finished = client.execute(submitted.id)
```

`submit` stores a decision. `execute` asks the backend to run a simulator and returns only a successful simulated result. `status` and `resume` do not execute. Full method and argument rules are in [docs/sdk.md](docs/sdk.md). A demonstration script is in [docs/demo-guide.md](docs/demo-guide.md).

Valid simulator arguments:

- `email` / `send`: `to`, `subject`, `body`
- `files` / `delete`: `path`
- `payments` / `charge`: integer `amount` from 1 to 1000000, and `currency` as three uppercase letters
- `database` / `read`: `table` of `customers` or `orders`, and `limit` from 1 to 5

Extra fields are rejected. Invalid stored arguments are marked `prevented` and the simulator is not called. The repository SDK raises `RequestRejected` for the exact HTTP 403 detail `The stored arguments are not valid for this tool.` and does not retry it. Any other HTTP 403 on execute stays `UncertainExecution`. Package version `0.1.0` does not change with this correction, so a copy installed before it still raises `UncertainExecution` for that detail. Reinstall from this repository to get the corrected client.

## Security evaluation

The expanded local evaluation has 100 registered scenarios: 11 authorized, 40 unauthorized, 13 conditional, and 36 integrity. The recorded run passed 100 of 100 evaluable scenarios. That is not a claim of universal security. An older 44-scenario report and the historical PostgreSQL performance failures stay in their own documents. Figures and denominators are in [docs/security-evidence.md](docs/security-evidence.md).

## Known limitations

- Enforcement stops at AgentShield. Direct tool calls bypass it.
- Execution is at-most-once inside one backend process, not exactly-once across every failure.
- Rate limits and the Gemini limiter are process-local.
- Row-level security is forced, and the runtime policies allow that role's statements. Ownership is enforced by the API, not by a per-tenant database policy.
- Registration returns HTTP 409 when the email already exists.
- Free-tier hosting can cold-start. A slow or lost mutation is uncertain. Do not send it again until the stored record has been read.
- The historical approved-payment performance runs at concurrency 2 remain unresolved: 300 attempts, 46 HTTP 200, 4 HTTP 500, and 250 HTTP 503.
- Clipboard copy of a new API key depends on browser permission.

## Documentation

- [Architecture](docs/architecture.md)
- [Production](docs/production.md)
- [Production hardening record](docs/production-hardening.md)
- [Frontend API contract](docs/frontend-api-contract.md)
- [Python SDK](docs/sdk.md)
- [Security evidence](docs/security-evidence.md)
- [Demo guide](docs/demo-guide.md)
- [Hackathon presentation](docs/hackathon-presentation.md)
- [Optional Gemini explanations](docs/gemini-integration.md)
