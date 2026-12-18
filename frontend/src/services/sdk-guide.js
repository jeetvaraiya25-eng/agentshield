export const SDK_INSTALL = `git clone https://github.com/jeetvaraiya25-eng/agentshield.git
cd agentshield/sdk
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Windows, from the sdk directory:
# py -3 -m venv .venv
# .venv\\Scripts\\activate
# py -3 -m pip install -e .`;

export const SDK_SUBMIT = `from agentshield import AgentShield

with AgentShield(
    api_key="replace-with-the-one-time-agent-api-key",
    base_url="http://127.0.0.1:8000",
    agent_id="00000000-0000-4000-8000-000000000001",
    timeout=10,
) as client:
    submitted = client.submit(
        "email",
        "send",
        {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
    )
    current = client.status(submitted.id)`;

export const SDK_EXECUTE = `if current.decision == "ALLOW" and current.action_status == "allowed" and current.execution_status == "not_started":
    finished = client.execute(submitted.id)`;

export const SDK_BLOCKED = `from agentshield import PolicyDenied

try:
    client.run("files", "delete", {"path": "notes.txt"})
except PolicyDenied as error:
    saved_id = error.action_id`;

export const SDK_APPROVAL = `from agentshield import ApprovalTimeout

try:
    finished = client.run(
        "payments",
        "charge",
        {"amount": 20, "currency": "USD"},
        approval_timeout=120,
        poll_interval=2,
    )
except ApprovalTimeout as error:
    # run stopped waiting. It did not approve or execute the action.
    current = client.status(error.action_id)
    try:
        # resume waits for a reportable state and never submits or executes.
        later = client.resume(error.action_id, approval_timeout=120, poll_interval=2)
    except ApprovalTimeout:
        later = current
    if (
        later.approval_status == "approved"
        and later.approval_effectively_expired is False
        and later.execution_status == "not_started"
    ):
        finished = client.execute(error.action_id)`;

export const SDK_UNCERTAIN = `from agentshield import UncertainExecution, UncertainSubmission

try:
    client.submit("database", "read", {"table": "customers", "limit": 1})
except UncertainSubmission:
    # Do not submit again automatically. Another call can create a second action.
    pass
try:
    client.execute("00000000-0000-4000-8000-000000000002")
except UncertainExecution as error:
    # Do not execute again automatically. Read status with the saved action id.
    if error.action_id is not None:
        current = client.status(error.action_id)`

export const SDK_ARGUMENT = `authorized = client.submit(
    "payments", "charge",
    {"amount": 25, "currency": "USD", "recipient": "Shop_1"},
)
needs_approval = client.submit(
    "payments", "charge",
    {"amount": 250, "currency": "USD", "recipient": "Shop_1"},
)
blocked = client.submit(
    "payments", "charge",
    {"amount": 25, "currency": "USD", "recipient": "Other_1"},
)
mail = client.submit(
    "email", "send",
    {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
)
removed = client.submit("files", "delete", {"path": "incoming/report.txt"})
rows = client.submit("database", "read", {"table": "customers", "limit": 5})`

export const SIMULATED_OPERATIONS = [
  ["email", "send", "to, subject, and body"],
  ["files", "delete", "path"],
  ["payments", "charge", "amount as a simulated integer from 1 to 1000000, currency as three uppercase letters, and an optional recipient label"],
  ["database", "read", "table of customers or orders, and limit from 1 to 5"],
];

export const SDK_FACTS = [
  "The package name in this repository is agentshield version 0.1.0. It is installed from the sdk directory with pip install -e . It is not published on PyPI.",
  "submit calls POST /actions and does not execute a tool. status calls GET /actions/{id}/status. execute calls POST /actions/{id}/execute with an empty body.",
  "run submits once and executes only when the stored state is consistent. resume monitors an existing action and never submits or executes.",
  "submit and execute are not retried. A lost response is uncertain, not a confirmed failure or success.",
  "Revocation is a human session request, POST /agents/{agent_id}/credentials/{credential_id}/revoke. The SDK has no revoke method. A revoked key cannot authorize a later request.",
  "Each agent has its own policies. Creating another agent does not change the first agent's rules.",
  "An agent that calls a tool directly, outside AgentShield, is not controlled by these policies.",
  "A payment recipient is a simulated label. It is not a bank beneficiary. A version 2 Allow that does not match does not narrow a broader legacy Allow. A matching version 2 Block or Require approval does. Every policy update and delete sends the loaded revision. A missing or stale revision is refused and is not retried.",
];
