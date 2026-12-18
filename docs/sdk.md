# AgentShield Python SDK

The SDK is a synchronous client for the AgentShield HTTP API. It lives in `sdk/` and does not import the backend. The backend decides policy, stores approvals, and is the only component that can call a simulator.

Python 3.11 or newer. Runtime dependencies are `httpx` and `pydantic`. Tests use `pytest`. FastAPI, SQLAlchemy, and database drivers are not required to install or import the SDK.

## Install

```bash
cd sdk
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[test]"
```

Do not publish this package to PyPI.

## Client

```python
from agentshield import AgentShield

with AgentShield(
    api_key="replace-with-the-agent-api-key",
    base_url="http://127.0.0.1:8000",
    agent_id="replace-with-the-agent-uuid",
    timeout=10,
    poll_interval=2,
    approval_timeout=120,
) as client:
    submitted = client.submit("email", "send", {"to": "person@example.com", "subject": "Hello", "body": "A short note"})
    current = client.status(submitted.id)
    finished = client.execute(submitted.id)
```

`agent_id` is optional until `submit()`. `connect_timeout` and `read_timeout` can replace those two parts of `timeout`.

HTTPS is required except for a host that is exactly `localhost`, `127.0.0.1`, or `::1`. Usernames, passwords, query strings, and fragments are rejected. Certificate checks stay on. Redirects are not followed. The client does not take proxy settings from the environment.

The API key is omitted from `str` and `repr`. It remains in process memory. The SDK cannot hide it from the host program, a debugger, or another library.

## Methods

`submit(tool, action, arguments=None, resource=None)` sends one `POST /actions`. The body contains the configured agent id. The returned tool, action, resource, and arguments must match that request. The backend stores those strings unchanged. A mismatch raises `UncertainSubmission` because the server may already have stored a row.

`status(action_id)` sends `GET /actions/{action_id}/status`. A connection failure, a timeout, or HTTP 503 may be tried two more times, with 0.5 seconds between tries. Other failures are not retried.

`execute(action_id)` sends `POST /actions/{action_id}/execute` with an empty body. It returns `Execution` only when the response is a simulated success for a registered tool: `email/send` to `sent`, `files/delete` to `deleted`, `payments/charge` to `charged`, and `database/read` to `read`. `row_count` is kept only for a non-negative integer on `read`. Extra result fields are dropped. HTTP 200 with any other shape is not success.

`run(...)` submits once. `BLOCK` stops. `ALLOW` with lifecycle `allowed` executes once. `REQUIRE_APPROVAL` with lifecycle `pending_approval` polls status until the approval is usable, then executes once. A usable approval has decision `REQUIRE_APPROVAL`, lifecycle `approved`, approval `approved`, `approval_effectively_expired` false, a present `expires_at`, and execution `not_started`. The backend expiry flag is authoritative. The SDK wait does not change it.

`resume(action_id)` only reads status. It never submits and never executes, including from a new process. A returned `AgentActionStatus` is an observation. An `Execution` is a successful execute response.

`close()` closes the connection pool. Calling it again is safe.

## Exceptions

Messages are fixed. They do not include response bodies, request payloads, or the API key. The action id is attached when it is already known.

- `ConfigurationError` is raised before a request.
- `InvalidCredentials`, `InactiveAgent`, `AgentMismatch`, and `ActionNotFound` come from authentication and ownership.
- `PolicyDenied` means the action is blocked.
- `RequestRejected` means the request was rejected as invalid or too large, or execute returned the exact invalid-argument detail below. The SDK does not retry that POST.
- `ApprovalUnavailable` means execute reported that no usable approval exists. A status read uses the more specific classes below.
- `ApprovalRejected`, `ApprovalExpired`, and `ApprovalTimeout` come from polling. A timeout leaves the backend approval unchanged.
- `InconsistentState` means the stored fields do not form a state the SDK will execute.
- `ExecutionInProgress` and `ExecutionAlreadyFinished` are observations. They are not new execute responses.
- `ExecutionConflict`, `SimulatorFailed`, and `UnknownOutcome` come from the execute response.
- `UncertainSubmission` and `UncertainExecution` mean the POST may have reached the backend. The SDK does not send it again. An unexpected status, an HTTP 429, or a lost response is not proof that nothing happened. The application uses the detail `Too many requests. Try again later.` when it refuses a request before changing an action. An intermediary can copy that detail, so `submit()` and `execute()` still report uncertainty.
- `RateLimited` is only a status read that received HTTP 429 with that same detail. It names the status. It does not prove the response's origin and it does not describe an execution.
- `NetworkTimeout` means the connection was not completed, or a status read timed out.
- `MalformedResponse` means a read did not match the contract.
- `UnexpectedResponse` is used for a read outside the contract, not for an ambiguous POST.
- `BackendUnavailable` means a status read could not be completed.
- `ClientClosed` means the client was closed.

Do not retry `submit()` or `execute()` after an uncertain result. A later status of `not_started` is not permission for the SDK to try again. Call `status()` or `resume()`, then decide explicitly whether another `execute()` is appropriate.

The polling deadline uses a monotonic clock. Status-read timeouts are capped by the time remaining, but an HTTP timeout does not forcibly cancel a socket that is already running.

## Simulator arguments

- `email` / `send`: `to`, `subject`, `body`
- `files` / `delete`: `path`
- `payments` / `charge`: positive integer `amount`, and `currency` as three uppercase letters
- `database` / `read`: `table` of `customers` or `orders`, and `limit` from 1 to 5

These calls are simulated. They do not send mail, delete files, move money, or query a customer database.

Unknown or missing fields do not reach the simulator. The backend stores execution `prevented` with reason `invalid_arguments` and returns HTTP 403, detail `The stored arguments are not valid for this tool.` The repository SDK recognizes that exact detail and raises `RequestRejected`. It does not send the POST again. A different HTTP 403, including a longer or shorter sentence, stays `UncertainExecution`. The published package version remains `0.1.0`. A copy installed before this correction still raises `UncertainExecution` for the exact detail. Reinstall from this repository. Call `status()` before deciding whether a new action is appropriate. The prevented action is not executed again by the SDK.

## Demonstration setup

1. Start the backend from `backend/` with its virtual environment: `uvicorn app.main:app --reload`. The local base URL is `http://127.0.0.1:8000`.
2. Register a human with `POST /auth/register` and JSON `email`, `name`, and `password`. The response sets `agentshield_session` and `agentshield_csrf`. The body also returns `csrf_token`.
3. Create an agent with `POST /agents`, header `X-CSRF-Token`, and a browser-style client that keeps cookies. The response includes `id` and a one-time `api_key`. Store the key outside the browser.
4. Create policies with `POST /policies` and the same cookie and CSRF header. A legacy example uses priority 10 and these exact tool and action names: `email/send` ALLOW, `files/delete` BLOCK, `payments/charge` REQUIRE_APPROVAL. Omitting `semantics_version` stores a legacy policy. Argument-aware policies set `semantics_version` to 2 and a `conditions` list. The SDK does not decide those policies and does not update them. A direct API update or delete must send the policy `revision` as `expected_revision`. Omitting it is HTTP 422. It sends `arguments` and reads the stored decision. Payment `recipient` is an optional simulated label, not a bank account. A version 2 allow that does not match does not narrow a broader legacy allow. A matching version 2 block or require-approval does. Examples: an authorized charge `{"amount": 25, "currency": "USD", "recipient": "Shop_1"}`, a charge that the policy holds for approval, a charge the policy blocks, an unapproved recipient, an email whose domain is approved, a file path under an allowed prefix, and a database read limited to `customers` with `limit` 5. `submit` and `execute` are not retried. `resume` only reads status.
5. Export `AGENTSHIELD_BASE_URL`, `AGENTSHIELD_API_KEY`, and `AGENTSHIELD_AGENT_ID`.
6. From `sdk/`, install the package and run `python examples/demo_agent.py`.
7. The payment scenario prints an action id. Approve or reject it with `POST /approvals/{approval_id}/decision`, JSON `{"status": "approved"}` or `{"status": "rejected"}`, the session cookie, and `X-CSRF-Token`. `GET /approvals?status=pending` lists the waiting approval id.
8. Inspect the action with the human session at `GET /actions/{action_id}`, the audit log at `GET /audit-logs`, and the dashboard at `GET /dashboard`.

The dashboard can do the same human steps when it is available. This API sequence does not require it. The example does not create these records for you and does not approve its own payment.

## Tests

From `sdk/` with the test extra installed:

```bash
pytest
```

The FastAPI integration test needs the backend packages and `PYTHONPATH` pointing at `backend/`. It is skipped when FastAPI is not installed. The local PostgreSQL SDK test is a separate command and runs only when `TEST_DATABASE_URL` names the local `agentshield_test` database on `127.0.0.1:5433`.

The SDK does not call `POST /actions/{action_id}/explain` and does not hold a Gemini credential. Explanations are a human session route. See [gemini-integration.md](gemini-integration.md).

## Boundary

A policy decision is not a human approval. An approval is not proof the tool ran. A status observation is not an `Execution`. The SDK approval wait is not the backend approval lifetime. One accepted execute for an action id is at most one simulator call inside AgentShield. It is not exactly-once delivery to an outside system.

The SDK cannot stop a host program that also holds a direct email, file, payment, or database credential. That program can bypass AgentShield. The backend checks the credential, agent, policy, request hash, and approval again before a simulator runs.
