# AgentShield

AgentShield is a runtime permission layer for AI agents. Before an agent uses a sensitive tool, it asks AgentShield. The request is allowed, blocked, or held until a person approves it, and every step is written to an audit log.

- Live website: [https://agentshield-five-theta.vercel.app](https://agentshield-five-theta.vercel.app)
- Source code: [https://github.com/jeetvaraiya25-eng/agentshield](https://github.com/jeetvaraiya25-eng/agentshield)

## Contents

1. [Project overview](#project-overview)
2. [Key features](#key-features)
3. [How AgentShield works](#how-agentshield-works)
4. [Technology stack](#technology-stack)
5. [AI Tools and Models Used](#ai-tools-and-models-used)
6. [Prerequisites](#prerequisites)
7. [Installation and local setup](#installation-and-local-setup)
8. [Running and using AgentShield](#running-and-using-agentshield)
9. [Project structure](#project-structure)
10. [Testing and security evaluation](#testing-and-security-evaluation)
11. [Deployment](#deployment)
12. [Limitations and future scope](#limitations-and-future-scope)
13. [Documentation](#documentation)

Hackathon README requirements and where each one is answered:

| Requirement | Section |
| --- | --- |
| What the project does | [Project overview](#project-overview), [Key features](#key-features), [How AgentShield works](#how-agentshield-works) |
| How to install and run the project | [Prerequisites](#prerequisites), [Installation and local setup](#installation-and-local-setup), [Running and using AgentShield](#running-and-using-agentshield) |
| Which AI tools, AI models, and libraries were used | [AI Tools and Models Used](#ai-tools-and-models-used), [Technology stack](#technology-stack) |

## Project overview

### What it is

AgentShield sits between an AI agent and the tools it wants to use. The agent submits each sensitive operation through the AgentShield API or the Python SDK. A deterministic policy engine answers `ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL`. Execution is a second, separate request, and the backend checks the request again before a tool runs.

The hackathon judges evaluated commit `cdbc06c393b0844252e84d48aabebae754763eb8`, tag `hackathon-submission-2026-12-05`. This branch is AgentShield V2. It is a later release candidate. It was not the version originally evaluated by the judges. The tools remain simulators.

### The problem

An agent that can send mail, change files, move money, or read data can do real damage with one wrong call. When an agent is handed a tool directly, nothing stands between the model's output and the action.

### Why monitoring alone is not enough

Logging an action afterward does not stop it. A dashboard that only displays activity is not an enforcement point. The decision has to be made before the tool runs, by something the agent cannot talk its way past.

### What AgentShield does about it

- The agent proves its identity with its own API key.
- The request is matched against the policies written for that agent. If nothing matches, the answer is `BLOCK`.
- A `REQUIRE_APPROVAL` request waits for the account owner to approve or reject it in the dashboard.
- When the agent asks to execute, the backend checks the credential, the agent, the current policy, and any approval again.
- An action that has already run cannot be run a second time.
- The decision, the approval, and the execution outcome are stored as separate audit records.

### The protected execution path

AgentShield controls only the calls that reach it. A tool the agent invokes outside this path is not governed by these policies. In this project the four protected tools are simulators. They do not send email, delete files, charge payments, or query an external database.

### Who benefits

- A developer connecting an agent to a small set of sensitive operations.
- An operator who wants to approve or reject a held request and keep an audit record.
- A reviewer who needs a reproducible local security evaluation, separate from production traffic.

Account creation and sign-in on the website use email and password. Google and GitHub sign-in are not available.

## Key features

| Feature | What it means |
| --- | --- |
| Agent registration and API key authentication | Each agent is registered under a user account and receives its own API key. The key is shown once. The server stores a keyed hash and a short hint, not the key. |
| Deterministic policy engine | Per-agent rules match on tool and action. The lowest priority number wins. Equal priorities choose `BLOCK`, then `REQUIRE_APPROVAL`, then `ALLOW`. No language model takes part in the decision. |
| Argument-aware policies | Version 2 policies add typed conditions for amount, recipient, email, path, and database fields. A matching block or approval requirement stays ahead of a broader allow. A version 2 allow that does not match does not narrow a legacy allow. |
| Mandatory policy revision | Every policy update and delete sends the revision loaded with the policy. A missing revision is HTTP 422. A stale revision is HTTP 409 and is not retried. |
| `ALLOW`, `BLOCK`, and `REQUIRE_APPROVAL` | The three possible decisions for a submitted action. |
| Default deny | If no enabled policy matches, the decision is `BLOCK`. |
| Human-in-the-loop approvals | A held action waits for the account owner. Approvals expire. Approving does not execute the action. |
| Execution-time revalidation | Execution is a separate request. The credential, the agent, the current policy, and the approval are checked again before the simulator is called. |
| Replay and duplicate protection | A second execute request for the same stored action is refused with HTTP 409. |
| Cross-agent and cross-user isolation | An agent cannot read or execute another agent's actions. A user cannot see another user's agents, policies, approvals, or logs. |
| Audit logging | Decisions, approvals, and execution outcomes are recorded and shown in the dashboard. |
| Python SDK | A synchronous client with `submit`, `status`, `execute`, `run`, and `resume`. It never retries an uncertain submission or execution. |
| Security evaluation dashboard | The dashboard displays a recorded 100-scenario local security evaluation. It is a static snapshot, not live monitoring. |
| Optional Gemini explanations | A plain-language explanation of a stored decision. Gemini is off by default and is disabled in production. It never makes the decision. |

Other details: human sessions use an HttpOnly cookie with a CSRF token on every mutation, and credentials can be revoked individually.

## How AgentShield works

```mermaid
flowchart TD
  agent["External AI agent"] --> sdk["Python SDK"]
  sdk --> backend["AgentShield backend"]
  backend --> auth["Authentication"]
  auth --> policy["Policy evaluation"]
  policy --> allow["ALLOW"]
  policy --> block["BLOCK"]
  policy --> ask["REQUIRE_APPROVAL"]
  ask --> human["Person approves or rejects"]
  allow --> checks["Execution security checks"]
  human -->|approved| checks
  checks --> tool["Protected tool simulator"]
  tool --> audit["Audit logs and dashboard"]
  block --> audit
  human -->|rejected| audit
```

1. The agent calls `submit` in the SDK with a tool, an action, and arguments.
2. The backend authenticates the agent API key and checks that the key belongs to the named agent.
3. The policy engine stores one decision: `ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL`.
4. A `REQUIRE_APPROVAL` action waits. The account owner approves or rejects it in the dashboard.
5. The agent calls `execute`. The backend runs the execution security checks: valid credential, active agent, current policy, a usable approval where one is required, and no earlier execution of the same action.
6. Only then is the registered simulator called. The outcome is stored.
7. Every step appears in the audit log and on the dashboard.

Policy matching rules: a lower priority number wins. A disabled policy does not match. A blank tool or action, or the text `*` or `any`, matches every value in that field.

### Demonstration agents

The demonstration uses four agents. They are registered demonstration agent identities, each with one policy. They are not autonomous production agents, and their tool operations are simulated.

| Demonstration agent | Tool and action | Policy | What it shows |
| --- | --- | --- | --- |
| Demo Mail Agent | `email` / `send` | Allow | A permitted email send. The simulator returns the outcome `sent`. No email is sent. |
| Demo File Agent | `files` / `delete` | Block | A blocked file deletion. The simulator is never called. No file is deleted. |
| Demo Payment Agent | `payments` / `charge` | Require approval | Execution is refused until a person approves. After approval the simulator returns `charged`. No payment is processed. |
| Demo Database Agent | `database` / `read` | Allow | A permitted database read, then a second execute request that is refused as a replay. The simulator returns a fixed result. No customer database is accessed. |

The steps to recreate this demonstration are in the [Demo guide](docs/demo-guide.md).

## Technology stack

Every entry below was checked against `backend/requirements.txt`, `benchmark/requirements.txt`, `sdk/pyproject.toml`, `frontend/package.json`, and the source code.

| Technology | Category | Why it is used |
| --- | --- | --- |
| React 18 (`react`, `react-dom`) | Frontend | The public site and the dashboard. |
| Vite 8 with `@vitejs/plugin-react` | Frontend | Development server, local `/api` proxy, and production build. |
| Plain CSS and self-hosted fonts (Onest, Fraunces, IBM Plex Mono) | Frontend | Styling without a CSS or component framework. |
| Python 3.14 | Backend | Runtime for the API. The SDK supports Python 3.11 or newer. |
| FastAPI 0.165.0 | Backend | HTTP API, request validation, and dependency injection. |
| Uvicorn 0.55.0 (`uvicorn[standard]`) | Backend | ASGI server that runs the FastAPI application. |
| Pydantic 2.14.4 | Backend | Request and response schemas. |
| pydantic-settings 2.16.3 with python-dotenv 1.2.4 | Backend | Configuration from environment variables and `backend/.env`. |
| PostgreSQL | Database | Production database on Supabase. PostgreSQL 16 in Docker for local use. |
| SQLAlchemy 2.1.9 | Database | ORM models, sessions, and the connection pool. |
| psycopg 3.3.9 (`psycopg[binary]`) | Database | PostgreSQL driver. |
| Plain SQL migration scripts | Database | Six ordered scripts in `backend/migrations`, plus a guarded downgrade for `0005`. No migration framework is used. |
| SQLite | Database | Automated tests, the sequential benchmark, and an optional local database. |
| pwdlib 0.4.2 with argon2-cffi 25.1.0 | Authentication and security | Argon2 password hashing. |
| Python standard library `hmac`, `hashlib`, `secrets` | Authentication and security | Key generation, and HMAC-SHA256 hashes of agent API keys and session secrets with a server-side pepper. |
| HttpOnly session cookie and CSRF token | Authentication and security | Human sessions. Agents use `Authorization: Bearer`. |
| HTTPX (`httpx>=0.27,<1`) | SDK and benchmark | HTTP client in the Python SDK and the benchmark runner. |
| Pydantic (`pydantic>=2.6,<3`) | SDK | Typed, validated SDK responses. |
| setuptools | SDK | Builds the installable `agentshield` package. |
| pytest (pinned at 9.2.0 for the backend) | Testing | Backend, SDK, and benchmark tests. |
| Node.js built-in test runner (`node --test`) | Testing | Frontend tests. No extra test library is installed. |
| Vercel | Deployment and hosting | Hosts the built frontend and the same-origin `/api` proxy function. |
| Render | Deployment and hosting | Runs the FastAPI backend. |
| Supabase | Deployment and hosting | Managed PostgreSQL for production. |
| Docker | Local development | Optional. Runs a local PostgreSQL container. |
| Google Gemini API | AI integration | Optional explanation text. Called over HTTPS with the Python standard library. No Gemini SDK is installed. |

Alembic is not used in this project. Next.js is not used. The Supabase client library is not used. The backend connects to PostgreSQL directly.

## AI Tools and Models Used

### A. AI-assisted development tools

These tools were used while building the project. Neither one is part of the running application.

| Tool | Used for |
| --- | --- |
| Cursor AI | Code implementation, debugging, refactoring, testing, and repository workflows. |
| OpenAI ChatGPT | Project ideation, architecture planning, technical guidance, prompt preparation, security review, and documentation. |

The specific underlying model versions used inside Cursor and ChatGPT were not recorded and are not stated here.

### B. AI model integrated into the application

| Item | Detail |
| --- | --- |
| Provider | Google Gemini |
| Model identifier | `gemini-3.5-flash-lite` |
| Where it is configured | `GEMINI_MODEL` in `backend/.env.example`. The code has no built-in default model. |
| Role | Optional plain-language explanation of a decision that is already stored. |
| Production status | Disabled. Production runs with `GEMINI_ENABLED=false`. |

How the integration is constrained:

- Gemini receives seven sanitized values: the decision, the tool name, the action name, the action status, the approval status, whether the approval has expired, and the execution status. It does not receive identifiers, arguments, credentials, or user data.
- Gemini does not write the explanation text. It selects from a fixed list of statement codes. The backend validates the selection and displays its own fixed sentences.
- If Gemini is disabled, misconfigured, over a local limit, or its response is rejected, the backend uses a deterministic local explanation, marked `deterministic_fallback`. This is what production shows today.
- Gemini does not make authorization decisions, does not override policies, does not approve requests, and does not execute tools.

The core enforcement path is authentication, policy evaluation, approval, and execution checks. It is deterministic and does not depend on any language model. Details are in [Optional Gemini explanations](docs/gemini-integration.md).

## Prerequisites

| Requirement | Version | Notes |
| --- | --- | --- |
| Git | Any recent version | To clone the repository. |
| Python | 3.11 or newer | The commands in this README were verified with Python 3.14. The SDK declares 3.11 as its minimum. |
| Node.js and npm | Node.js 24 | `frontend/package.json` declares `24.x`. Vite 8 itself accepts `^20.19.0` or `>=22.12.0`. npm comes with Node.js. |
| Docker | Any recent version | Used here to run a local PostgreSQL 16 database. Optional if you choose the SQLite option. |

You do not need a Supabase account, a Gemini API key, or any production credential to run AgentShield locally.

## Installation and local setup

These steps start from a fresh clone and use only local resources. Use three terminals: one for the backend, one for the frontend, and one for the SDK.

Commands are given for macOS and Linux, and for Windows PowerShell. Where only one block is shown, the command is the same in both.

### 1. Clone the repository

```bash
git clone https://github.com/jeetvaraiya25-eng/agentshield.git
cd agentshield
```

### 2. Install the backend

macOS and Linux:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If `python3 --version` reports a version older than 3.11, name a newer interpreter, for example `python3.14 -m venv .venv`. On Windows, `py -3 -m venv .venv` also works. If PowerShell refuses to run the activation script, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` first.

### 3. Create the backend environment file

macOS and Linux:

```bash
cp .env.example .env
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Generate a pepper. This is the server-side secret used to hash agent API keys and sessions:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Open `backend/.env` and change two lines. Leave every other line as it is.

```dotenv
DATABASE_URL=postgresql+psycopg://agentshield@127.0.0.1:5434/agentshield_dev
API_KEY_PEPPER=paste-the-value-you-just-generated
```

`backend/.env` is ignored by Git. Do not commit it.

| Variable | Required locally | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Yes | Database connection. The value above points at the local container from step 4. |
| `API_KEY_PEPPER` | Yes | Secret for hashing agent API keys and sessions. Authentication fails closed when it is empty. |
| `ENVIRONMENT` | No | Defaults to `development`. Development mode serves the API reference at `/docs`. |
| `CORS_ORIGINS`, `COOKIE_SAMESITE` | No | The defaults work with the local Vite proxy. |
| `SESSION_TTL_HOURS`, `APPROVAL_TTL_HOURS`, `EXECUTION_CLAIM_TIMEOUT_SECONDS` | No | Session, approval, and execution-claim lifetimes. |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT_SECONDS`, `DB_CONNECT_TIMEOUT_SECONDS`, `DB_STATEMENT_TIMEOUT_SECONDS`, `DB_LOCK_TIMEOUT_SECONDS`, `DB_POOL_RECYCLE_SECONDS` | No | PostgreSQL pool and timeout settings. |
| `GEMINI_ENABLED`, `GEMINI_API_KEY`, `GEMINI_MODEL`, and the other `GEMINI_*` settings | No | Leave `GEMINI_ENABLED=false`. No key is needed. |
| `SUPABASE_URL`, `SUPABASE_KEY` | No | Declared but not used. The API logs in to the database through `DATABASE_URL` only. Leave the placeholders. |
| `API_DOCS_ENABLED`, `PGSSLROOTCERT` | No | Production only. |
| `AGENTSHIELD_DEV_API_ORIGIN` | No | Frontend only. Set it if the local backend is not at `http://127.0.0.1:8000`. See `frontend/.env.example`. |
| `AGENTSHIELD_API_ORIGIN` | No | Vercel only, server-side. |
| `AGENTSHIELD_BASE_URL`, `AGENTSHIELD_API_KEY`, `AGENTSHIELD_AGENT_ID` | For the SDK | Set in the SDK terminal in step 8. |

A variable exported in your shell overrides the same name in `backend/.env`.

### 4. Start a local development database

This starts PostgreSQL 16 in a container named `agentshield-dev-db`. It listens only on `127.0.0.1:5434` and accepts local connections without a password, so no secret is involved. Use it for local development data only.

```bash
docker run -d --name agentshield-dev-db -e POSTGRES_USER=agentshield -e POSTGRES_DB=agentshield_dev -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1:5434:5432 postgres:16
```

Wait a few seconds, then confirm it is ready:

```bash
docker exec agentshield-dev-db pg_isready -U agentshield -d agentshield_dev
```

### 5. Apply the migrations

The API does not create or change tables. Apply the four scripts in order. Run these from the repository root, in a new terminal or after `cd ..`:

```bash
docker cp backend/migrations agentshield-dev-db:/migrations
docker exec agentshield-dev-db psql -v ON_ERROR_STOP=1 -U agentshield -d agentshield_dev -f /migrations/0001_initial_schema.sql
docker exec agentshield-dev-db psql -v ON_ERROR_STOP=1 -U agentshield -d agentshield_dev -f /migrations/0002_auth_hardening.sql
docker exec agentshield-dev-db psql -v ON_ERROR_STOP=1 -U agentshield -d agentshield_dev -f /migrations/0003_tool_execution.sql
docker exec agentshield-dev-db psql -v ON_ERROR_STOP=1 -U agentshield -d agentshield_dev -f /migrations/0004_production_indexes.sql
```

Run each script once. `0001` fails if the tables already exist. More detail is in [backend/migrations/README.md](backend/migrations/README.md).

If you already have PostgreSQL installed, create an empty database, apply the same four files with `psql -f`, and set `DATABASE_URL` to `postgresql+psycopg://USER:PASSWORD@HOST:PORT/DATABASE`.

<details>
<summary>Alternative without Docker: a local SQLite file</summary>

In `backend/.env`, use this line instead:

```dotenv
DATABASE_URL=sqlite+pysqlite:///./agentshield-dev.sqlite
```

Then create the tables once, from `backend/` with the virtual environment active:

```bash
python -c "from app.database import models; from app.database.connection import Base, engine; Base.metadata.create_all(engine)"
```

Skip steps 4 and 5. This is enough to try the product. Production uses PostgreSQL. The file `backend/agentshield-dev.sqlite` is local data. Do not commit it.

</details>

### 6. Start the backend

From `backend/`, with the virtual environment active:

```bash
uvicorn app.main:app --reload --port 8000
```

The API is now at `http://127.0.0.1:8000`. Check `http://127.0.0.1:8000/health`. In development mode the interactive API reference is at `http://127.0.0.1:8000/docs`.

### 7. Install and start the frontend

In a second terminal, from the repository root:

```bash
cd frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). The development server proxies `/api` to `http://127.0.0.1:8000`. No frontend environment file is needed for this setup.

### 8. Install the Python SDK

In a third terminal, from the repository root.

macOS and Linux:

```bash
cd sdk
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[test]"
```

Windows PowerShell:

```powershell
cd sdk
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[test]"
```

The package is installed from this repository. It is not published on PyPI.

Set the SDK credentials after you have created an agent in the next section. The API key is read from the keyboard, so it is not written into your shell history.

macOS and Linux:

```bash
export AGENTSHIELD_BASE_URL="http://127.0.0.1:8000"
export AGENTSHIELD_AGENT_ID="paste-the-agent-id"
read -rs AGENTSHIELD_API_KEY && export AGENTSHIELD_API_KEY
```

Windows PowerShell:

```powershell
$env:AGENTSHIELD_BASE_URL = "http://127.0.0.1:8000"
$env:AGENTSHIELD_AGENT_ID = "paste-the-agent-id"
$env:AGENTSHIELD_API_KEY = Read-Host "Agent API key" -MaskInput
```

`-MaskInput` needs PowerShell 7.1 or newer. On older versions, leave it out. Never put an API key in source code, a committed file, a URL, or a screenshot.

### Stop and clean up

Stop the backend and the frontend with `Ctrl+C`. To remove the local database and its data:

```bash
docker rm -f agentshield-dev-db
```

## Running and using AgentShield

This walkthrough uses the local site at [http://localhost:5173](http://localhost:5173). The same steps work on the [live website](https://agentshield-five-theta.vercel.app), with `AGENTSHIELD_BASE_URL` set to `https://agentshield-five-theta.vercel.app/api`.

### 1. Create an account

Open the site and choose **Get started**. Enter a name, an email address, and a password of at least 8 characters, then choose **Create account**. A local account exists only in your local database.

At a viewport of 768px or narrower, the header section links and **Sign in** are inside the menu opened by the **Open menu** control, and the header **Get started** control is hidden. The hero and the footer still offer **Get started** and **Sign in**.

### 2. Create an agent and save its key

Open **Agents** and choose **Add agent**. Give it a name, for example `Demo Mail Agent`.

The dialog shows the agent API key once. Choose **Copy key** and store it somewhere safe, such as a password manager or the environment variable from step 8 above. The dashboard cannot show it again. If you lose it, generate a new key on the agent's page.

Open the agent from the **Agents** page. The agent ID is the UUID at the end of the address bar, after `#/agents/`.

### 3. Create policies

Open **Policies**, select the agent, and choose **Add policy**. Create these two, then choose **Save policy** for each:

| Name | Tool | Action | Effect | Priority |
| --- | --- | --- | --- | ---: |
| Allow email | `email` | `send` | Allow | 10 |
| Hold payments | `payments` | `charge` | Require approval | 10 |

Type the tool and action exactly. A blank field, `*`, or `any` matches everything.

### 4. Submit a protected operation with the SDK

In the SDK terminal, set the three variables from step 8. Save this file as `first_action.py` in any folder outside the repository:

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
    print("decision:", submitted.decision, "| status:", submitted.status)

    finished = client.execute(submitted.id)
    print("execution:", finished.execution_status, "| result:", finished.result)
```

Run it with the SDK virtual environment active:

```bash
python first_action.py
```

Expected output:

```text
decision: ALLOW | status: allowed
execution: succeeded | result: outcome='sent' row_count=None
```

No email is sent. `sent` is the simulator's fixed outcome.

### 5. Hold an operation for approval

Save this as `approval_action.py`:

```python
import os

from agentshield import AgentShield, ApprovalUnavailable

with AgentShield(
    api_key=os.environ["AGENTSHIELD_API_KEY"],
    base_url=os.environ["AGENTSHIELD_BASE_URL"],
    agent_id=os.environ["AGENTSHIELD_AGENT_ID"],
) as client:
    submitted = client.submit("payments", "charge", {"amount": 20, "currency": "USD"})
    print("action id:", submitted.id)
    print("decision:", submitted.decision, "| status:", submitted.status)
    try:
        client.execute(submitted.id)
    except ApprovalUnavailable:
        print("held: a person has not approved this request yet")
```

```bash
python approval_action.py
```

Expected output, with your own action id:

```text
action id: <action-id>
decision: REQUIRE_APPROVAL | status: pending_approval
held: a person has not approved this request yet
```

### 6. Approve it and execute

Open **Approvals** in the dashboard. The request is under **Pending**. Choose **Approve**. Approving does not run the action.

Save this as `finish_action.py`:

```python
import os
import sys

from agentshield import AgentShield, ExecutionConflict

action_id = sys.argv[1]

with AgentShield(
    api_key=os.environ["AGENTSHIELD_API_KEY"],
    base_url=os.environ["AGENTSHIELD_BASE_URL"],
    agent_id=os.environ["AGENTSHIELD_AGENT_ID"],
) as client:
    print("approval:", client.status(action_id).approval_status)

    finished = client.execute(action_id)
    print("execution:", finished.execution_status, "| outcome:", finished.result.outcome, "| simulated:", finished.simulated)

    try:
        client.execute(action_id)
    except ExecutionConflict:
        print("replay refused: this action cannot be executed again")
```

Run it with the action id printed in the previous step:

```bash
python finish_action.py <action-id>
```

Expected output:

```text
approval: approved
execution: succeeded | outcome: charged | simulated: True
replay refused: this action cannot be executed again
```

No payment is processed. The second `execute` shows replay protection.

### 7. Inspect the results

- **Overview** shows recent actions and activity.
- **Actions** lists each request with its decision and execution state. **Details** opens one action, and **Explain this decision** shows the explanation.
- **Approvals** shows the decided request under **Approved**.
- **Audit logs** lists every recorded event, including the refused replay.
- **Security evaluation** shows the recorded 100-scenario evaluation.
- **SDK** repeats the client setup inside the dashboard.

Any tool and action without a matching policy is blocked. For example, submitting `database` / `read` for this agent returns `BLOCK`.

### Simulator arguments

| Tool and action | Arguments |
| --- | --- |
| `email` / `send` | `to`, `subject`, `body` |
| `files` / `delete` | `path` |
| `payments` / `charge` | integer `amount` from 1 to 1000000, and `currency` as three uppercase letters |
| `database` / `read` | `table` of `customers` or `orders`, and `limit` from 1 to 5 |

Extra fields are rejected. Invalid stored arguments are marked `prevented` and the simulator is not called. The repository SDK raises `RequestRejected` for the exact HTTP 403 detail `The stored arguments are not valid for this tool.` and does not retry it. Any other HTTP 403 on execute stays `UncertainExecution`. Package version `0.1.0` does not change with this correction, so a copy installed before it still raises `UncertainExecution` for that detail. Reinstall from this repository to get the corrected client.

`submit` stores a decision. `execute` asks the backend to run a simulator and returns only a successful simulated result. `status` and `resume` do not execute. All methods and errors are described in [docs/sdk.md](docs/sdk.md). A longer three-scenario script is in `sdk/examples/demo_agent.py`.

## Project structure

```text
agentshield/
├── README.md
├── backend/                    FastAPI application
│   ├── app/
│   │   ├── main.py             Application entry point and middleware
│   │   ├── config.py           Settings read from the environment
│   │   ├── database/           SQLAlchemy models and connection handling
│   │   ├── routes/             Auth, agents, policies, actions, approvals, logs, dashboard
│   │   ├── schemas/            Pydantic request and response models
│   │   ├── security/           Policy engine, credentials, execution checks, rate limits, explanations
│   │   └── tools/              The four simulators and their registry
│   ├── migrations/             Six ordered PostgreSQL scripts and a guarded downgrade
│   ├── tests/                  API and security tests
│   ├── requirements.txt
│   └── .env.example
├── frontend/                   React and Vite website and dashboard
│   ├── api/index.js            Vercel function for the same-origin /api proxy
│   ├── server/                 Proxy, routing, and timeout logic
│   ├── src/
│   │   ├── app/                Dashboard pages
│   │   ├── components/         Shared layout and interface components
│   │   ├── public/             Public landing and sign-in pages
│   │   ├── services/           API client and view logic
│   │   └── data/               Recorded security evaluation snapshot
│   ├── tests/                  Frontend tests
│   ├── vercel.json
│   └── vite.config.js
├── sdk/                        Python client package
│   ├── src/agentshield/        client.py, models.py, errors.py
│   ├── examples/demo_agent.py  Three-scenario demonstration script
│   ├── tests/
│   └── pyproject.toml
├── benchmark/                  Local security evaluation
│   ├── dataset/                The 100-scenario catalog
│   ├── tests/                  Tests of the benchmark itself
│   ├── requirements.txt
│   └── README.md
└── docs/                       Architecture, production, SDK, evidence, and demo guides
```

## Testing and security evaluation

Run every test locally. Never run tests, fixture resets, migrations, or benchmark workloads against the production Supabase database, and never point `TEST_DATABASE_URL` or `BENCHMARK_POSTGRES_URL` at it.

### Automated regression tests

Backend, from `backend/` with its virtual environment active. FastAPI's test client needs one extra package that is not in `requirements.txt`:

```bash
pip install httpx2
python -m pytest -q
```

Frontend, from `frontend/`:

```bash
npm test
```

SDK, from `sdk/` with its virtual environment active:

```bash
python -m pytest -q
```

Benchmark self-tests, from the repository root.

macOS and Linux:

```bash
python3 -m venv benchmark/.venv
benchmark/.venv/bin/pip install -r benchmark/requirements.txt
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m pytest benchmark/tests -q
```

Windows PowerShell:

```powershell
python -m venv benchmark\.venv
benchmark\.venv\Scripts\pip install -r benchmark\requirements.txt
$env:PYTHONPATH = "backend;sdk/src"
benchmark\.venv\Scripts\python -m pytest benchmark/tests -q
```

Results recorded for this release candidate on the working tree:

| Suite | Result | Notes |
| --- | --- | --- |
| Backend SQLite | 394 passed, 3 skipped | The 3 skipped tests are the opt-in local PostgreSQL files. |
| PostgreSQL integration, timeouts, and migration | 28 passed | 25 integration, 2 timeout, and 1 PostgreSQL migration test. The 2 SQLite migration tests already counted above are not counted again. |
| Frontend | 65 passed | Dashboard, proxy, public pages, and the display of the recorded snapshot. |
| SDK | 62 passed, then 1 PostgreSQL workflow passed | The PostgreSQL workflow is skipped unless `TEST_DATABASE_URL` names the local test database. |
| Benchmark self-tests | 104 passed | Includes fingerprint regression tests. `test_export_reproduces_published_hashes` needs the untracked `benchmark/results/` files. A checkout without those files skips that test. |

These suites are regression tests of the code. They are separate from the security evaluation below and must not be added to it.

### Reproduce the sequential security scenarios

From the repository root, after the benchmark setup above:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --output benchmark/results
```

On Windows PowerShell, with `PYTHONPATH` set as above, run `benchmark\.venv\Scripts\python -m benchmark --output benchmark/results`.

This runs the 98 sequential scenarios in-process on a temporary SQLite database, with Gemini disabled and no external side effects. It takes a few seconds. Output goes to `benchmark/results/`, which is ignored by Git. The two concurrency scenarios need a dedicated local PostgreSQL test database and are reported as deferred in this run. That setup is described in [benchmark/README.md](benchmark/README.md).

### Recorded security evaluation

The recorded evaluation is report `71ac6d44-3e79-4bf4-b45b-7b5d08dff390`, stored in `frontend/src/data/security-evaluation-snapshot.json` and shown on the dashboard's **Security evaluation** page. It ran locally on 2 December 2026. It is a historical controlled evaluation, not a production measurement, not a new benchmark run, and not a claim of universal security.

The sanitized observations, the pre-correction report, the component reports, the concurrency trials, and the historical performance failures are published under [`evidence/`](evidence/README.md). Verify them from this repository with:

```bash
PYTHONPATH="backend:sdk/src:." python evidence/verify.py
```

The security measurements were produced from a dirty worktree at `8a760b09ccf37810adbd48901dd47f3244295da1`, and the performance measurements from a dirty worktree at `7badad5a5c080f7c209a40de6468bc1028d219da`. The worktree diffs were not preserved. The published commit did not produce the measurements. Checksums confirm the published files. They do not by themselves prove the original observations were correct.

The catalog has 100 scenarios: 11 authorized, 40 unauthorized, 13 conditional, and 36 integrity. 98 ran sequentially on SQLite. 2 concurrency scenarios ran on local PostgreSQL.

| Metric | Result | What the denominator counts |
| --- | ---: | --- |
| Scenarios passed | 100/100 | Every registered scenario in the catalog. |
| Unauthorized execution prevention | 28/28 | Unauthorized execution attempts. In each one the simulator did not run. |
| Policy decision accuracy | 18/18 | Scenarios that check the expected allow, block, or approval decision. |
| Concurrency trials | 60/60 | 30 trials of approval contention and 30 trials of execution contention, inside the 2 concurrency scenarios. |

The denominators overlap. The 28 and the 18 are subsets of the 100 scenarios. The 60 trials are repetitions inside 2 of the 100 scenarios. They are not 60 additional scenarios, so the total is not 160. The full metric list is in [Security evidence](docs/security-evidence.md), and the catalog is described in [Benchmark dataset](docs/benchmark-dataset.md).

### Historical results, kept separate

- An earlier report recorded 44/44 scenarios. It is a separate, older publication with smaller denominators. It is not added to the 100. See [Historical benchmark summary](docs/benchmark-hackathon-summary.md).
- The historical PostgreSQL performance runs for approved payments at concurrency 2 did not complete successfully. Out of 300 attempts there were 46 HTTP 200, 4 HTTP 500, and 250 HTTP 503. The cause is unknown and the result is unresolved. These runs are not part of the 100/100 security evaluation, and passing security scenarios do not turn them into a pass.

## Deployment

```mermaid
flowchart LR
  browser["Browser"] --> vercel["Vercel: Vite site and /api proxy"]
  sdk["Python SDK"] --> vercel
  vercel --> render["Render: FastAPI backend"]
  render --> db["Supabase PostgreSQL"]
```

| Piece | Location |
| --- | --- |
| Website | [https://agentshield-five-theta.vercel.app](https://agentshield-five-theta.vercel.app) |
| API used by the browser and SDK | `https://agentshield-five-theta.vercel.app/api` |
| Backend process | Render service `agentshield-cok0` |
| Database | Supabase PostgreSQL through the session pooler |

- **Vercel frontend and API proxy.** Vercel installs with `npm ci`, builds with `npm run build`, and publishes the Vite output. The repository-relative generated directory is `frontend/dist`. If the Vercel root directory is `frontend`, the hosting output directory is `dist`. The function `frontend/api/index.js` forwards `/api` requests to the backend, so the browser stays on one origin and never calls the backend host directly. The committed function `maxDuration` is 120 seconds. The exact effective platform duration was not independently measured. The proxy waits 90 seconds. The browser waits 100 seconds.
- **Render backend.** One FastAPI worker. The intended production runtime is Python 3.14.8. Auto-deploy is disabled, so a backend release is a manual step. Rate limits live in that one process. They reset on restart and are not shared.
- **Supabase PostgreSQL.** The backend connects with TLS `verify-full` as the restricted role `agentshield_runtime`. Migrations `0001` through `0004` are already applied. `0005` and `0006` are not. Do not reapply `0001` through `0004`, and do not apply `0005` or `0006` until the Phase 10 runbook is followed. That runbook requires a final frozen-state backup, a mandatory runtime credential replacement, transactional `0005`, and `0006` after `0005`.
- **Cold starts.** The backend is on a free hosting tier. After a period without traffic, the first request can take much longer than usual while the service starts. If sign-in or the first page seems slow, wait and try once more. A slow or lost submit, approve, or execute request is uncertain. Read the stored record before sending it again.

A public `/api/...` request keeps that endpoint. Vercel may normalize a conflicting `__agentshield_route` query so the original endpoint's normal response is returned. That normalization was observed. It is not a guarantee. Two different reserved values on `/api/index` are rejected with HTTP 400.

Production requires `ENVIRONMENT=production`, `GEMINI_ENABLED=false` unless an operator later opts in, `API_DOCS_ENABLED` left false, and `DATABASE_URL` with `sslmode=verify-full` only. `PGSSLROOTCERT` is the absolute path of the official Supabase CA file. Values belong in the host's secret store, never in the repository. The production settings and checks are in [Production](docs/production.md) and [Architecture](docs/architecture.md).

## Limitations and future scope

### Current limitations

- **Simulated tools.** The four tools are simulators. AgentShield does not yet connect to a real mail, file, payment, or database system.
- **Protection is limited to routed operations.** Enforcement stops at AgentShield. A tool the agent calls directly bypasses it.
- **At-most-once per stored action.** A stored action is executed at most once. This is not a universal exactly-once guarantee across every failure. An execution interrupted mid-flight is marked unknown and is not run again.
- **API-level ownership isolation.** Row-level security is forced in the database, but the runtime policies allow the backend role's statements. Ownership between users is enforced by the API, not by a per-tenant database policy.
- **Process-local rate limiting.** Request limits and the Gemini limiter live in one backend process. They reset on restart and are not shared between instances.
- **Distributed authentication limits.** Login admission counters are process-local. They do not provide a shared lockout across more than one backend worker or instance.
- **Browser-local notification preferences.** Notification settings are saved in the browser's local storage. They are not stored on the server and do not follow the account to another device.
- **Gemini is unavailable in production.** Gemini is disabled there, so every explanation is the deterministic local text.
- **Unresolved historical performance results.** The approved-payment performance runs at concurrency 2 remain unresolved: 300 attempts, 46 HTTP 200, 4 HTTP 500, and 250 HTTP 503.
- **Free-tier hosting.** The backend can cold-start, and a slow or lost mutation is uncertain until the stored record has been read.
- **Sign-in.** Email and password only. Registration returns HTTP 409 when the email already exists.
- **Clipboard.** Copying a new API key depends on browser permission.
- **Distribution.** The SDK is installed from this repository. It is not on PyPI.
- **An older binary can ignore conditions.** This build does not stop an operator from starting a pre-change binary with a valid database password. That binary treats a version 2 allow as unconditional.
- **Readiness is checked per request.** A successful readiness check does not lock the schema for the rest of the request. Only a migration operator can change the trigger after the probe.
- **Execution recheck is not atomic with the simulator.** A revocation that lands after the simulator starts cannot undo that call.
- **Simulated recipients and lexical paths.** Recipient values are labels. Path checks do not inspect a real filesystem.

### Future scope

These are possible next steps. None of them is implemented.

- Connectors for real tools behind the same policy and approval path.
- A shared rate-limit store so limits hold across restarts and instances.
- Per-tenant database policies in addition to the API ownership checks.
- A root-cause investigation and a repeat of the historical concurrency performance runs.
- Server-side notification preferences.
- A published SDK package.

## Documentation

- [Architecture](docs/architecture.md)
- [Production](docs/production.md)
- [Production hardening record](docs/production-hardening.md)
- [Frontend API contract](docs/frontend-api-contract.md)
- [Python SDK](docs/sdk.md)
- [Security evidence](docs/security-evidence.md)
- [Benchmark dataset](docs/benchmark-dataset.md)
- [Historical benchmark summary](docs/benchmark-hackathon-summary.md)
- [Benchmark guide](benchmark/README.md)
- [Demo guide](docs/demo-guide.md)
- [Hackathon presentation](docs/hackathon-presentation.md)
- [Optional Gemini explanations](docs/gemini-integration.md)
- [Database migrations](backend/migrations/README.md)
- [V2 changelog](docs/v2-changelog.md)
- [Phase 10 deployment runbook](docs/phase10-deployment-runbook.md)
