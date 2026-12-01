"""Run three simulated AgentShield scenarios against a configured backend.

The example does not send email, delete files, move money, or query a database.
Every execution goes through the AgentShield backend, which currently simulates
those tools. It does not read backend/.env or approve its own requests.
"""

import os
import sys
from collections.abc import Callable, Mapping
from uuid import UUID

from agentshield import (
    AgentShield,
    AgentShieldError,
    ConfigurationError,
    ApprovalExpired,
    ApprovalRejected,
    ApprovalTimeout,
    Execution,
    UncertainExecution,
)

EMAIL_ARGUMENTS = {"to": "person@example.com", "subject": "Hello", "body": "A short note"}
FILE_ARGUMENTS = {"path": "demo/fictional-notes.txt"}
FILE_RESOURCE = "demo/fictional-notes.txt"
PAYMENT_ARGUMENTS = {"amount": 20, "currency": "USD"}
Write = Callable[[str], None]


def main() -> int:
    """Load environment settings and run the three scenarios."""
    try:
        settings = _settings(os.environ)
        client = AgentShield(
            settings["api_key"],
            settings["base_url"],
            agent_id=settings["agent_id"],
            approval_timeout=settings["approval_timeout"],
            poll_interval=settings["poll_interval"],
        )
    except (ValueError, ConfigurationError) as exc:
        print(f"Configuration: {exc.__class__.__name__}", file=sys.stderr)
        return 2
    with client:
        run_demo(client, print)
    return 0


def run_demo(client: AgentShield, write: Write) -> None:
    """Run the email, file, and payment scenarios. Unexpected decisions are not executed."""
    _email(client, write)
    _file(client, write)
    _payment(client, write)


def _settings(env: Mapping[str, str]) -> dict:
    base_url = _required(env, "AGENTSHIELD_BASE_URL")
    api_key = _required(env, "AGENTSHIELD_API_KEY")
    agent_id = _required(env, "AGENTSHIELD_AGENT_ID")
    UUID(agent_id)
    return {
        "base_url": base_url,
        "api_key": api_key,
        "agent_id": agent_id,
        "approval_timeout": _optional_number(env, "AGENTSHIELD_APPROVAL_TIMEOUT", 120),
        "poll_interval": _optional_number(env, "AGENTSHIELD_POLL_INTERVAL", 2),
    }


def _email(client: AgentShield, write: Write) -> None:
    write("Scenario: allowed email")
    write("Tool: email")
    write("Action: send")
    submitted = client.submit("email", "send", EMAIL_ARGUMENTS)
    _identity(write, submitted.id, submitted.decision)
    if submitted.decision != "ALLOW" or submitted.status != "allowed":
        write("Result: the policy decision was not ALLOW, so execution was not requested.")
        return
    _finish(client, write, submitted.id, attempted=False)


def _file(client: AgentShield, write: Write) -> None:
    write("Scenario: blocked file deletion")
    write("Tool: files")
    write("Action: delete")
    submitted = client.submit("files", "delete", FILE_ARGUMENTS, resource=FILE_RESOURCE)
    _identity(write, submitted.id, submitted.decision)
    if submitted.decision == "BLOCK" and submitted.status == "blocked":
        write("Result: the policy blocked the action. Execution was not requested.")
        return
    write("Result: the policy decision was not BLOCK, so execution was not requested.")


def _payment(client: AgentShield, write: Write) -> None:
    write("Scenario: payment requiring approval")
    write("Tool: payments")
    write("Action: charge")
    submitted = client.submit("payments", "charge", PAYMENT_ARGUMENTS)
    _identity(write, submitted.id, submitted.decision)
    if submitted.decision != "REQUIRE_APPROVAL" or submitted.status != "pending_approval":
        write("Result: the policy decision was not REQUIRE_APPROVAL, so execution was not requested.")
        return
    write("Approval: waiting for a human decision on this new action.")
    try:
        observed = client.resume(submitted.id)
    except ApprovalRejected:
        write("Approval: rejected.")
        write("Result: execution was not requested.")
        return
    except ApprovalExpired:
        write("Approval: expired.")
        write("Result: execution was not requested.")
        return
    except ApprovalTimeout:
        write("Approval: the wait ended before a usable approval was observed.")
        write(f"Action ID: {submitted.id}")
        write("Result: execution was not requested. Inspect this action later.")
        return
    except AgentShieldError as exc:
        _safe_error(write, exc, submitted.id)
        return
    if not _usable_new_approval(observed) or observed.execution_status != "not_started":
        write(f"Execution status: {observed.execution_status}")
        write("Result: this action is not a fresh approved request, so execution was not requested.")
        return
    write("Approval: usable.")
    _finish(client, write, submitted.id, attempted=False)


def _finish(client: AgentShield, write: Write, action_id: UUID, *, attempted: bool) -> None:
    if attempted or action_id is None:
        write("Result: execution was not requested again.")
        return
    try:
        finished = client.execute(action_id)
    except UncertainExecution:
        write(f"Action ID: {action_id}")
        write("Result: the execution request may have reached the backend. It was not repeated.")
        return
    except AgentShieldError as exc:
        _safe_error(write, exc, action_id)
        return
    if not isinstance(finished, Execution):
        write("Result: execution was not confirmed.")
        return
    write("Execution requested: yes")
    write("Execution status: succeeded")
    write(f"Simulated outcome: {finished.result.outcome}")
    write("Result: the backend reported a simulated success.")


def _identity(write: Write, action_id: UUID, decision: str | None) -> None:
    write(f"Action ID: {action_id}")
    write(f"Decision: {decision if decision is not None else 'unrecognized'}")


def _usable_new_approval(observed) -> bool:
    return (
        observed.decision == "REQUIRE_APPROVAL"
        and observed.action_status == "approved"
        and observed.approval_status == "approved"
        and observed.approval_effectively_expired is False
        and observed.expires_at is not None
    )


def _safe_error(write: Write, exc: AgentShieldError, action_id: UUID) -> None:
    write(f"Action ID: {action_id}")
    write(f"Result: {exc.__class__.__name__}. Execution was not repeated.")


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required.")
    return value.strip()


def _optional_number(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number.") from None
    if value <= 0:
        raise ValueError(f"{name} must be positive.")
    return value


if __name__ == "__main__":
    raise SystemExit(main())
