# AgentShield Python SDK

The AgentShield SDK is a synchronous Python client for the AgentShield HTTP API. It submits action requests, reads their status, and asks the backend to execute a stored action.

The backend is the security authority. The SDK does not decide policy, approve actions, or call a tool itself. Every current AgentShield tool is simulated: email is not sent, files are not deleted, payments are not charged, and no customer database is queried.

HTTP 429 on `submit` or `execute` is `UncertainSubmission` or `UncertainExecution`, including when the body repeats this API's admission sentence. That sentence is what the application returns before it changes an action, but the SDK cannot prove the response came from the application, so it does not prove the action was left unchanged. Those POST calls are not retried. A status read that receives the same sentence raises `RateLimited` and reports HTTP 429 without claiming anything about execution. Any other status 429 is `UnexpectedResponse`. HTTP 413 raises `RequestRejected`. The exact execute detail `The stored arguments are not valid for this tool.` also raises `RequestRejected` and is not retried. Any other HTTP 403 on execute stays `UncertainExecution`. A status read retries only a connection failure or a backend-unavailable response, at most twice, and it does not sleep according to `Retry-After`.

`run()` submits once and executes only when the stored state is already consistent. `resume()` reads an existing action and does not execute it. `status()` may retry a connection failure, a timeout, or HTTP 503, at most twice. `submit()` and `execute()` are not retried.

## Requirements

Python 3.11 or newer.

Runtime dependencies are `httpx` and `pydantic`. The SDK does not use FastAPI, SQLAlchemy, or a database.

## Install from this repository

From the `sdk` directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[test]"
```

This does not publish the package. Do not upload it to PyPI.

## Client

```python
from agentshield import AgentShield

with AgentShield(
    api_key="replace-with-the-agent-api-key",
    base_url="http://127.0.0.1:8000",
    agent_id="8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60",
    timeout=10,
) as client:
    submitted = client.submit(
        "email",
        "send",
        {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
    )
    current = client.status(submitted.id)
    finished = client.execute(submitted.id)
```

`agent_id` may be omitted when the client is created, but `submit()` requires it. The SDK places that id in the `POST /actions` body. Callers cannot set the decision, action status, approval status, or execution status.

`status()` calls `GET /actions/{action_id}/status`. A status response describes the stored row. It does not authorize execution.

`execute()` calls `POST /actions/{action_id}/execute` with an empty body. The backend checks the credential, agent, policy, request hash, and approval again before running a simulator.

`close()` closes the HTTP connection pool. Calling it again is safe. Leaving a `with` block closes it too. A request after close raises `ClientClosed`.

`status()` may repeat a failed read up to two more times. It retries only a connection failure, a timeout, or HTTP 503, and it waits 0.5 seconds between those attempts. It does not retry 401, 403, 404, 422, a redirect, or a malformed response.

## run()

`run()` submits one action and executes it only when the stored state is consistent.

```python
finished = client.run(
    "email",
    "send",
    {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
    approval_timeout=120,
    poll_interval=2,
)
```

`BLOCK` stops without a status read and without execution. `ALLOW` executes once when the lifecycle status is `allowed`. `REQUIRE_APPROVAL` polls `GET /actions/{action_id}/status` until the approval is usable, then executes once. A usable approval has decision `REQUIRE_APPROVAL`, lifecycle `approved`, approval `approved`, `approval_effectively_expired` set to false, a present `expires_at`, and execution `not_started`.

The backend's effective-expiry flag is authoritative. The SDK does not calculate a replacement deadline from its own clock. Its polling timeout only controls how long this method waits. It does not change the approval stored by the backend.

`run()` returns an `Execution` only for a new successful simulated execute response. A status body that already says `succeeded` is not turned into that result.

## resume()

`resume()` monitors an existing action id. It never calls `POST /actions` or `POST /actions/{id}/execute`, including after a new process creates a new client.

```python
try:
    finished = client.run("payments", "charge", {"amount": 20, "currency": "USD"})
except ApprovalTimeout as error:
    later = client.resume(error.action_id)
    if later.approval_status == "approved" and later.approval_effectively_expired is False:
        finished = client.execute(error.action_id)
```

If execution may have reached the backend but the response was lost, call `status()` or `resume()` with the saved action id. Do not call `execute()` again unless you decide that a new request is appropriate. A later status of `not_started` is not proof that the first request did nothing, and neither method will send it automatically.

A returned `AgentActionStatus` is an observation. An `Execution` is a successful execute response.

## Polling limits

The default poll interval is 2 seconds. Values below 1 second are rejected. The default approval wait is 120 seconds. Either value can be set on the client or on one `run()` or `resume()` call. Invalid values, including booleans, zero, NaN, and infinity, are rejected before a submission.

The wait uses a monotonic clock and one deadline. Retries and successful reads do not extend it. The first status read happens immediately. Later reads wait, but not past the remaining time. A status request's connect and read limits are also capped by the remaining time. Those HTTPX limits are not a hard cancellation of a socket that is already running, so this is not a real-time guarantee.

## Backend URL and timeouts

Use HTTPS for any host that is not this machine. HTTP is accepted only when the host is exactly `localhost`, `127.0.0.1`, or `::1`. A name such as `localhost.example.com` is rejected. URLs with a username, password, query string, or fragment are rejected.

`timeout` is the default number of seconds for the connection, read, write, and pool. `connect_timeout` and `read_timeout` can set those two limits separately. Certificate verification stays enabled, redirects are not followed, and the client does not read proxy settings from the environment.

## Requests the simulators accept

These are the argument objects the backend simulators validate at execution time. `submit()` stores the arguments; it does not run the simulator.

- `email` / `send`: `to`, `subject`, and `body`
- `files` / `delete`: `path`
- `payments` / `charge`: `amount` as a positive integer, and `currency` as three uppercase letters
- `database` / `read`: `table` of `customers` or `orders`, and `limit` from 1 to 5

Unknown or missing fields are rejected at execution. The backend stores `prevented` with reason `invalid_arguments` and does not call the simulator. That response is HTTP 403 with the detail `The stored arguments are not valid for this tool.` This repository's SDK treats that exact detail as `RequestRejected` and does not retry. A previously installed copy of version `0.1.0` does not. The version number is unchanged, so reinstall from this repository to replace that older behavior. Read `status()` before deciding whether another execute call is appropriate.

```python
client.submit("payments", "charge", {"amount": 20, "currency": "USD"})
client.submit("files", "delete", {"path": "notes.txt"})
client.submit("database", "read", {"table": "customers", "limit": 1})
```

## Errors

Import the exception you need from `agentshield`. Messages do not include the API key, the request body, or the raw server body.

- `ConfigurationError` means the local settings were rejected before a request.
- `InvalidCredentials` means the key was missing, invalid, or revoked.
- `InactiveAgent` means the agent is inactive.
- `AgentMismatch` means the key belongs to another agent.
- `ActionNotFound` means the action is missing for this agent.
- `PolicyDenied` means the backend refused the action because of policy.
- `RequestRejected` means the request was invalid or too large, including the exact invalid-argument execute detail above. The SDK does not retry the POST.
- `ApprovalUnavailable` means there is no usable approval.
- `ApprovalRejected` means the human rejected the action.
- `ApprovalExpired` means the backend reports that the approval window is closed.
- `ApprovalTimeout` means the SDK stopped waiting. The action id is on the exception, and the backend approval is unchanged.
- `InconsistentState` means the stored fields do not form a state the SDK will execute.
- `ExecutionInProgress` means status shows `executing`.
- `ExecutionAlreadyFinished` means status shows a finished execution. It is not a new execute response.
- `ExecutionConflict` means the action cannot be executed again.
- `UnknownOutcome` means the backend recorded an uncertain result and will not retry it.
- `SimulatorFailed` means the simulator reported a failure.
- `BackendUnavailable` means a status read could not be completed.
- `UncertainSubmission` means `POST /actions` may have reached the backend. Do not automatically submit again. Another call can create a second action id.
- `UncertainExecution` means `POST /actions/{id}/execute` may have reached the backend. Do not automatically call it again. A lost response is not proof that the simulator did not run. The exception carries the action id so the caller can read `status()` later.
- `NetworkTimeout` means the connection was not completed, or a status read timed out.
- `MalformedResponse` and `UnexpectedResponse` mean the response was outside the documented contract.

`submit()` and `execute()` are never retried by the SDK. A later status of `not_started` does not make this client call execute again.

The private attribute that holds the API key is not a secret vault. A host application, debugger, or another library in the same process can still observe it. Do not log the client at DEBUG through a transport that prints headers.

## Demonstration

Use a dedicated agent and these policies, with no higher-priority or wildcard rule:

- `email` / `send`: `ALLOW`
- `files` / `delete`: `BLOCK`
- `payments` / `charge`: `REQUIRE_APPROVAL`

From the repository root, with the backend already running:

```bash
cd sdk
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
export AGENTSHIELD_BASE_URL="http://127.0.0.1:8000"
export AGENTSHIELD_API_KEY="replace-with-the-one-time-agent-api-key"
export AGENTSHIELD_AGENT_ID="replace-with-the-agent-uuid"
python examples/demo_agent.py
```

Optional: `AGENTSHIELD_APPROVAL_TIMEOUT` and `AGENTSHIELD_POLL_INTERVAL`.

The example prints the payment action id and waits. Approve or reject that request in the dashboard, or with the human API described in `docs/sdk.md`. It does not approve itself. If the stored decision is not the one named above, it reports the mismatch and does not execute. A lost execution response is not sent again.

The longer setup, method reference, and security boundary are in `docs/sdk.md`.

## What this client does not do

`resume()` continues monitoring. It does not execute. `submit()` and `execute()` are never retried. `run()` does not send a second submission or a second execution after an uncertain response. The SDK does not call email, files, payments, or a database except through AgentShield. A program that also has a direct tool credential can bypass it. The backend still checks the credential, agent, policy, hash, and approval before a simulator runs.
