# Demonstration guide

This guide uses the deployed website and the repository SDK. It does not create the records for you. Create them during the demonstration, then remove them afterward.

All four tools are simulators. `email/send` does not send mail. `files/delete` does not delete a file. `payments/charge` does not move money. `database/read` does not query a customer database. A successful database result is the fixed simulated outcome `read` with `row_count` 1.

Do not put an API key in a slide, a shell history you plan to share, or this file. Read keys from the environment.

## Accounts and agents

Register one fictional operator on [https://agentshield-five-theta.vercel.app](https://agentshield-five-theta.vercel.app). Create four agents:

| Agent name | Tool | Action | Effect | Priority |
| --- | --- | --- | --- | ---: |
| Demo Mail Agent | `email` | `send` | Allow | 10 |
| Demo File Agent | `files` | `delete` | Block | 10 |
| Demo Payment Agent | `payments` | `charge` | Require approval | 10 |
| Demo Database Agent | `database` | `read` | Allow | 10 |

Leave the tool and action fields exact. A blank field, `*`, or `any` would match more than the demonstration intends.

Create one credential for each agent. Copy each key once into an environment variable, then close the dialog. The dashboard cannot show the secret again.

```bash
export AGENTSHIELD_BASE_URL="https://agentshield-five-theta.vercel.app/api"
export AGENTSHIELD_MAIL_AGENT_ID="paste-the-mail-agent-uuid"
export AGENTSHIELD_MAIL_API_KEY="paste-the-one-time-mail-key"
export AGENTSHIELD_FILE_AGENT_ID="paste-the-file-agent-uuid"
export AGENTSHIELD_FILE_API_KEY="paste-the-one-time-file-key"
export AGENTSHIELD_PAYMENT_AGENT_ID="paste-the-payment-agent-uuid"
export AGENTSHIELD_PAYMENT_API_KEY="paste-the-one-time-payment-key"
export AGENTSHIELD_DATABASE_AGENT_ID="paste-the-database-agent-uuid"
export AGENTSHIELD_DATABASE_API_KEY="paste-the-one-time-database-key"
```

Install the SDK from `sdk/` with `pip install -e .` inside a virtual environment. Python 3.11 or newer is required.

## 1. Email allowed

Policy: Demo Mail Agent, tool `email`, action `send`, effect Allow.

```python
import os
from agentshield import AgentShield

with AgentShield(
    api_key=os.environ["AGENTSHIELD_MAIL_API_KEY"],
    base_url=os.environ["AGENTSHIELD_BASE_URL"],
    agent_id=os.environ["AGENTSHIELD_MAIL_AGENT_ID"],
) as client:
    submitted = client.submit(
        "email",
        "send",
        {
            "to": "person@example.com",
            "subject": "Demo note",
            "body": "This message is simulated.",
        },
    )
    print(submitted.id, submitted.decision, submitted.status)
    finished = client.execute(submitted.id)
    print(finished.execution_status, finished.result)
```

Expected after submit: decision `ALLOW`, lifecycle `allowed`, approval `null`, execution `not_started`.

Expected after execute: execution `succeeded`, `simulated` true, outcome `sent`.

Dashboard and audit: the action is Allowed and the audit includes the execution success. The simulator did not send email.

## 2. File deletion blocked

Policy: Demo File Agent, tool `files`, action `delete`, effect Block.

```python
import os
from agentshield import AgentShield, PolicyDenied

with AgentShield(
    api_key=os.environ["AGENTSHIELD_FILE_API_KEY"],
    base_url=os.environ["AGENTSHIELD_BASE_URL"],
    agent_id=os.environ["AGENTSHIELD_FILE_AGENT_ID"],
) as client:
    submitted = client.submit(
        "files",
        "delete",
        {"path": "demo/notes.txt"},
    )
    print(submitted.id, submitted.decision, submitted.status)
    try:
        client.execute(submitted.id)
    except PolicyDenied as error:
        print(error)
    print(client.status(submitted.id).execution_status)
```

Expected after submit: decision `BLOCK`, lifecycle `blocked`, execution `not_started`.

Expected after execute: `PolicyDenied`. Stored execution becomes `prevented`. The simulator is not called. A blocked operation cannot be executed by calling execute again.

## 3. Payment held for a person

Policy: Demo Payment Agent, tool `payments`, action `charge`, effect Require approval.

```python
import os
from agentshield import AgentShield, ApprovalUnavailable

with AgentShield(
    api_key=os.environ["AGENTSHIELD_PAYMENT_API_KEY"],
    base_url=os.environ["AGENTSHIELD_BASE_URL"],
    agent_id=os.environ["AGENTSHIELD_PAYMENT_AGENT_ID"],
) as client:
    submitted = client.submit(
        "payments",
        "charge",
        {"amount": 20, "currency": "USD"},
    )
    print(submitted.id, submitted.decision, submitted.status, submitted.approval_status)
    try:
        client.execute(submitted.id)
    except ApprovalUnavailable as error:
        print(error)
    current = client.status(submitted.id)
    print(current.approval_status, current.execution_status)
```

Expected after submit: decision `REQUIRE_APPROVAL`, lifecycle `pending_approval`, approval `pending`, execution `not_started`.

Expected if execute is called before a decision: `ApprovalUnavailable`. Execution stays `not_started`.

On the website, open Approvals, approve that request, and return to the action. Expected then: lifecycle `approved`, approval `approved`, execution still `not_started`. Approval alone does not execute.

Run execute once after that approval:

```python
finished = client.execute(submitted.id)
print(finished.execution_status, finished.result)
```

Expected: execution `succeeded`, outcome `charged`, simulated true. The audit shows the human decision and, only after this call, the execution.

`amount` must be an integer. `currency` must be three uppercase letters.

## 4. Database read allowed

Policy: Demo Database Agent, tool `database`, action `read`, effect Allow.

```python
import os
from agentshield import AgentShield

with AgentShield(
    api_key=os.environ["AGENTSHIELD_DATABASE_API_KEY"],
    base_url=os.environ["AGENTSHIELD_BASE_URL"],
    agent_id=os.environ["AGENTSHIELD_DATABASE_AGENT_ID"],
) as client:
    submitted = client.submit(
        "database",
        "read",
        {"table": "customers", "limit": 1},
    )
    finished = client.execute(submitted.id)
    print(finished.execution_status, finished.result)
```

`table` must be `customers` or `orders`. `limit` must be an integer from 1 to 5. Do not send `query`.

Expected: decision `ALLOW`, then execution `succeeded`, outcome `read`, `row_count` 1, `simulated` true.

## Duplicate execution

After the mail or database action has succeeded, call execute one more time with the same id.

```python
from agentshield import ExecutionConflict

try:
    client.execute(submitted.id)
except ExecutionConflict as error:
    print(error)
print(client.status(submitted.id).execution_status)
```

Expected: `ExecutionConflict` with the action id. Status remains `succeeded`. The simulator does not run again.

## Invalid arguments

Do not use this as the main demonstration. If a payload omits a required field or adds an unknown field, execute stores `prevented` with reason `invalid_arguments` and the simulator does not run. Install the SDK from this repository. That client raises `RequestRejected` for the exact detail `The stored arguments are not valid for this tool.` and does not retry. A previously installed copy of version `0.1.0` still raises `UncertainExecution` for the same detail. Read `status()` and leave the action alone.

## Cold-start fallback

Render's free tier can take longer than a minute to wake. If the website shows that the service is waking, or a request returns a gateway timeout:

1. Open the site and wait for the health check to finish.
2. Read the action page or call `client.status(action_id)` before submitting or executing again.
3. Do not repeat a POST that returned `UncertainSubmission` or `UncertainExecution`.
4. If the status is still `not_started` and the decision is allowed or approved, one new execute is a deliberate choice, not an automatic retry.
5. If the website itself will not load, show the local security evaluation page from a previously built frontend, or walk through the recorded metrics in [security-evidence.md](security-evidence.md). Say that the live execution could not be shown because the host was unavailable.

## After the demonstration

Revoke the four credentials in the dashboard. Delete the four agents if the demonstration account should not keep them. Do not leave the API keys in the shell profile.
