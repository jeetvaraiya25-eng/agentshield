"""Tests for the demonstration agent. They use a mock transport and synthetic values."""

import importlib.util
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from agentshield import AgentShield

KEY = "synthetic-demo-key"
AGENT = "8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60"
ACTION = "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314"
EMAIL = {"to": "person@example.com", "subject": "Hello", "body": "A short note"}
FILE_PATH = "demo/fictional-notes.txt"
PAYMENT = {"amount": 20, "currency": "USD"}

_SPEC = importlib.util.spec_from_file_location(
    "demo_agent",
    Path(__file__).parents[1] / "examples" / "demo_agent.py",
)
demo = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(demo)


def _action(tool: str, action: str, decision: str, status: str, arguments: dict, resource: str | None = None) -> dict:
    return {
        "id": ACTION,
        "agent_id": AGENT,
        "tool": tool,
        "action": action,
        "resource": resource,
        "arguments": arguments,
        "decision": decision,
        "status": status,
        "created_at": "2026-12-01T12:00:00Z",
    }


def _status(**overrides) -> dict:
    body = {
        "action_request_id": ACTION,
        "decision": "REQUIRE_APPROVAL",
        "action_status": "approved",
        "approval_status": "approved",
        "approval_effectively_expired": False,
        "pending_expires_at": "2026-12-02T12:00:00Z",
        "expires_at": "2026-12-02T12:00:00Z",
        "execution_status": "not_started",
        "execution_claimed_at": None,
        "executed_at": None,
        "execution_result": None,
    }
    body.update(overrides)
    return body


def _execution(outcome: str = "sent") -> dict:
    return {
        "action_request_id": ACTION,
        "decision": "ALLOW",
        "approval_status": None,
        "action_status": "allowed",
        "execution_status": "succeeded",
        "tool": "email",
        "action": "send",
        "simulated": True,
        "result": {"outcome": outcome},
    }


def _run(items: list) -> tuple[list[str], list[tuple[str, str]]]:
    calls: list[tuple[str, str]] = []
    remaining = list(items)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        status, payload = remaining.pop(0)
        return httpx.Response(status, json=payload)

    lines: list[str] = []
    client = AgentShield(KEY, "https://api.example.com", agent_id=AGENT, _transport=httpx.MockTransport(handler))
    demo.run_demo(client, lines.append)
    client.close()
    return lines, calls


def test_missing_configuration_fails_before_a_client_is_used():
    with pytest.raises(ValueError):
        demo._settings({})


def test_email_block_and_payment_follow_the_observed_decisions():
    lines, calls = _run(
        [
            (201, _action("email", "send", "ALLOW", "allowed", EMAIL)),
            (200, _execution("sent")),
            (201, _action("files", "delete", "BLOCK", "blocked", {"path": FILE_PATH}, FILE_PATH)),
            (201, _action("payments", "charge", "REQUIRE_APPROVAL", "pending_approval", PAYMENT)),
            (200, _status()),
            (200, _execution("charged") | {
                "decision": "REQUIRE_APPROVAL",
                "approval_status": "approved",
                "action_status": "approved",
                "tool": "payments",
                "action": "charge",
                "result": {"outcome": "charged"},
            }),
        ]
    )
    text = "\n".join(lines)
    assert "Scenario: allowed email" in text
    assert "Decision: ALLOW" in text
    assert "Simulated outcome: sent" in text
    assert "Scenario: blocked file deletion" in text
    assert "Execution was not requested." in text
    assert "Scenario: payment requiring approval" in text
    assert f"Action ID: {ACTION}" in text
    assert "Simulated outcome: charged" in text
    assert KEY not in text
    assert "A short note" not in text
    assert FILE_PATH not in text
    assert calls.count(("POST", f"/actions/{ACTION}/execute")) == 2
    assert ("POST", "/actions") in calls


def test_rejected_expired_and_unexpected_payments_are_not_executed():
    lines, calls = _run(
        [
            (201, _action("email", "send", "BLOCK", "blocked", EMAIL)),
            (201, _action("files", "delete", "ALLOW", "allowed", {"path": FILE_PATH}, FILE_PATH)),
            (201, _action("payments", "charge", "REQUIRE_APPROVAL", "pending_approval", PAYMENT)),
            (200, _status(approval_status="rejected", action_status="rejected", approval_effectively_expired=False)),
        ]
    )
    text = "\n".join(lines)
    assert "not ALLOW" in text
    assert "not BLOCK" in text
    assert "rejected" in text
    assert calls == [
        ("POST", "/actions"),
        ("POST", "/actions"),
        ("POST", "/actions"),
        ("GET", f"/actions/{ACTION}/status"),
    ]
    assert KEY not in text


def test_timeout_preserves_the_action_id_and_uncertain_execution_is_not_retried():
    calls: list[tuple[str, str]] = []
    remaining: list[object] = [
        (201, _action("email", "send", "ALLOW", "allowed", EMAIL)),
        httpx.ReadTimeout("lost"),
        (201, _action("files", "delete", "BLOCK", "blocked", {"path": FILE_PATH}, FILE_PATH)),
        (201, _action("payments", "charge", "REQUIRE_APPROVAL", "pending_approval", PAYMENT)),
        (200, _status(approval_effectively_expired=True, action_status="pending_approval", approval_status="pending")),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        item = remaining.pop(0)
        if isinstance(item, Exception):
            raise item
        status, payload = item
        return httpx.Response(status, json=payload)

    output: list[str] = []
    client = AgentShield(KEY, "https://api.example.com", agent_id=AGENT, _transport=httpx.MockTransport(handler))
    demo.run_demo(client, output.append)
    client.close()
    text = "\n".join(output)
    assert "may have reached the backend" in text
    assert "expired" in text
    assert str(UUID(ACTION)) in text
    assert calls.count(("POST", f"/actions/{ACTION}/execute")) == 1
    assert KEY not in text
