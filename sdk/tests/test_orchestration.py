"""Orchestration tests with a fake clock. They do not wait in real time."""

import math
import uuid

import httpx
import pytest

from agentshield import (
    AgentShield,
    ApprovalExpired,
    ApprovalRejected,
    ApprovalTimeout,
    ApprovalUnavailable,
    BackendUnavailable,
    ConfigurationError,
    Execution,
    ExecutionAlreadyFinished,
    ExecutionInProgress,
    InconsistentState,
    InvalidCredentials,
    MalformedResponse,
    PolicyDenied,
    UncertainExecution,
    UncertainSubmission,
    UnexpectedResponse,
    UnknownOutcome,
)

KEY = "synthetic-key-do-not-log"
AGENT = "8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60"
ACTION = "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314"
LEAK = "orchestration-secret-value"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _submission(
    decision: str = "ALLOW",
    status: str = "allowed",
    arguments: dict | None = None,
) -> dict:
    return {
        "id": ACTION,
        "agent_id": AGENT,
        "tool": "email",
        "action": "send",
        "resource": None,
        "arguments": {} if arguments is None else arguments,
        "decision": decision,
        "status": status,
        "created_at": "2026-12-01T12:00:00Z",
    }


def _execution(**overrides) -> dict:
    body = {
        "action_request_id": ACTION,
        "decision": "ALLOW",
        "approval_status": None,
        "action_status": "allowed",
        "execution_status": "succeeded",
        "tool": "email",
        "action": "send",
        "simulated": True,
        "result": {"outcome": "sent", "password": LEAK},
    }
    body.update(overrides)
    return body


def _observed(**overrides) -> dict:
    body = {
        "action_request_id": ACTION,
        "decision": "REQUIRE_APPROVAL",
        "action_status": "pending_approval",
        "approval_status": "pending",
        "approval_effectively_expired": False,
        "pending_expires_at": "2026-12-02T12:00:00Z",
        "expires_at": None,
        "execution_status": "not_started",
        "execution_claimed_at": None,
        "executed_at": None,
        "execution_result": None,
    }
    body.update(overrides)
    return body


def _approved() -> dict:
    return _observed(
        action_status="approved",
        approval_status="approved",
        approval_effectively_expired=False,
        expires_at="2026-12-02T12:00:00Z",
    )


def _client(items, **kwargs):
    clock = Clock()
    calls: list[tuple[str, str]] = []
    remaining = list(items)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        item = remaining.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(clock)
        status, payload = item
        return httpx.Response(status, json=payload)

    client = AgentShield(
        KEY,
        "https://api.example.com",
        agent_id=kwargs.pop("agent_id", AGENT),
        poll_interval=kwargs.pop("poll_interval", 2),
        approval_timeout=kwargs.pop("approval_timeout", 120),
        _transport=httpx.MockTransport(handler),
        _clock=clock,
        _sleep=clock.sleep,
        **kwargs,
    )
    return client, calls, clock


def _posts(calls: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [call for call in calls if call[0] == "POST"]


def test_allow_submits_once_and_executes_once():
    email = {"to": "person@example.com", "subject": "Hello", "body": "A short note"}
    client, calls, clock = _client([(201, _submission(arguments=email)), (200, _execution())])
    finished = client.run("email", "send", email)
    assert isinstance(finished, Execution)
    assert finished.result.outcome == "sent"
    assert LEAK not in finished.model_dump_json()
    assert calls == [("POST", "/actions"), ("POST", f"/actions/{ACTION}/execute")]
    assert clock.sleeps == []
    client.close()


def test_inconsistent_allow_stops_before_execute():
    client, calls, _clock = _client([(201, _submission(status="pending_approval"))])
    with pytest.raises(InconsistentState) as raised:
        client.run("email", "send", {})
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert calls == [("POST", "/actions")]
    client.close()


def test_block_does_not_poll_or_execute():
    client, calls, clock = _client([(201, _submission("BLOCK", "blocked"))])
    with pytest.raises(PolicyDenied) as raised:
        client.run("email", "send", {})
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert calls == [("POST", "/actions")]
    assert clock.sleeps == []
    client.close()


def test_approval_waits_until_it_is_usable():
    client, calls, clock = _client(
        [
            (201, _submission("REQUIRE_APPROVAL", "pending_approval")),
            (200, _observed()),
            (200, _observed()),
            (200, _approved()),
            (200, _execution(decision="REQUIRE_APPROVAL", approval_status="approved", action_status="approved")),
        ]
    )
    finished = client.run("email", "send", {})
    assert finished.result.outcome == "sent"
    assert calls == [
        ("POST", "/actions"),
        ("GET", f"/actions/{ACTION}/status"),
        ("GET", f"/actions/{ACTION}/status"),
        ("GET", f"/actions/{ACTION}/status"),
        ("POST", f"/actions/{ACTION}/execute"),
    ]
    assert clock.sleeps == [2, 2]
    client.close()


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (_observed(approval_status="rejected", action_status="rejected", approval_effectively_expired=False), ApprovalRejected),
        (_observed(approval_effectively_expired=True), ApprovalExpired),
        (_approved() | {"approval_effectively_expired": True}, ApprovalExpired),
        (_approved() | {"expires_at": None}, InconsistentState),
        (_observed(approval_status=None), ApprovalUnavailable),
        (_observed(decision=None), InconsistentState),
        (_observed(action_status="unrecognized"), InconsistentState),
        (_observed(approval_status="unrecognized"), InconsistentState),
        (_observed(execution_status="unrecognized"), InconsistentState),
        (_approved() | {"action_status": "pending_approval"}, InconsistentState),
        (_observed(execution_status="executing"), ExecutionInProgress),
        (_observed(execution_status="succeeded", action_status="approved", approval_status="approved"), ExecutionAlreadyFinished),
        (_observed(execution_status="unknown"), UnknownOutcome),
    ],
)
def test_unsafe_approval_states_do_not_execute(payload, expected):
    client, calls, _clock = _client([(201, _submission("REQUIRE_APPROVAL", "pending_approval")), (200, payload)])
    with pytest.raises(expected) as raised:
        client.run("email", "send", {})
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert _posts(calls) == [("POST", "/actions")]
    assert LEAK not in str(raised.value)
    client.close()


def test_approval_timeout_keeps_the_action_and_does_not_execute():
    client, calls, clock = _client(
        [(201, _submission("REQUIRE_APPROVAL", "pending_approval"))] + [(200, _observed())] * 10,
        approval_timeout=5,
        poll_interval=2,
    )
    with pytest.raises(ApprovalTimeout) as raised:
        client.run("email", "send", {})
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert _posts(calls) == [("POST", "/actions")]
    assert calls.count(("GET", f"/actions/{ACTION}/status")) == 3
    assert clock.sleeps == [2, 2, 1]
    assert clock.now == 5
    assert all(delay >= 0.5 for delay in clock.sleeps)
    client.close()


def test_ready_approval_after_the_deadline_is_not_executed():
    def late(clock: Clock) -> httpx.Response:
        clock.now = 10
        return httpx.Response(200, json=_approved())

    client, calls, _clock = _client(
        [(201, _submission("REQUIRE_APPROVAL", "pending_approval")), late],
        approval_timeout=5,
    )
    with pytest.raises(ApprovalTimeout):
        client.run("email", "send", {})
    assert _posts(calls) == [("POST", "/actions")]
    client.close()


def test_backend_can_still_refuse_after_an_apparently_usable_approval():
    client, calls, _clock = _client(
        [
            (201, _submission("REQUIRE_APPROVAL", "pending_approval")),
            (200, _approved()),
            (403, {"detail": "The current policy blocks execution."}),
        ]
    )
    with pytest.raises(PolicyDenied):
        client.run("email", "send", {})
    assert calls[-1] == ("POST", f"/actions/{ACTION}/execute")
    assert calls.count(("POST", f"/actions/{ACTION}/execute")) == 1
    client.close()


def test_status_retries_do_not_reset_the_approval_deadline():
    client, calls, clock = _client(
        [
            (201, _submission("REQUIRE_APPROVAL", "pending_approval")),
            (503, {"detail": "The database could not complete the request."}),
            (200, _observed()),
            (200, _approved()),
            (200, _execution()),
        ],
        approval_timeout=5,
        poll_interval=2,
    )
    client.run("email", "send", {})
    assert clock.now < 5
    assert calls.count(("GET", f"/actions/{ACTION}/status")) == 3
    assert clock.sleeps[0] == 0.5
    client.close()


def test_status_retry_budget_is_two_extra_attempts():
    client, calls, clock = _client(
        [(201, _submission("REQUIRE_APPROVAL", "pending_approval"))]
        + [(503, {"detail": "The database could not complete the request."})] * 3
    )
    with pytest.raises(BackendUnavailable):
        client.run("email", "send", {})
    assert calls.count(("GET", f"/actions/{ACTION}/status")) == 3
    assert clock.sleeps == [0.5, 0.5]
    client.close()


def test_permanent_and_malformed_status_responses_are_not_retried():
    client, calls, _clock = _client(
        [(201, _submission("REQUIRE_APPROVAL", "pending_approval")), (401, {"detail": "Invalid API key."})]
    )
    with pytest.raises(InvalidCredentials):
        client.run("email", "send", {})
    assert calls.count(("GET", f"/actions/{ACTION}/status")) == 1
    client.close()

    client, calls, _clock = _client(
        [(201, _submission("REQUIRE_APPROVAL", "pending_approval")), (200, {"decision": "ALLOW"})]
    )
    with pytest.raises(MalformedResponse):
        client.run("email", "send", {})
    assert calls.count(("GET", f"/actions/{ACTION}/status")) == 1
    client.close()


def test_uncertain_posts_are_not_repeated():
    client, calls, _clock = _client([httpx.ReadTimeout("timed out")])
    with pytest.raises(UncertainSubmission):
        client.run("email", "send", {})
    assert calls == [("POST", "/actions")]
    client.close()

    client, calls, _clock = _client([(201, _submission()), httpx.ReadTimeout("timed out")])
    with pytest.raises(UncertainExecution) as raised:
        client.run("email", "send", {})
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert calls == [("POST", "/actions"), ("POST", f"/actions/{ACTION}/execute")]
    client.close()

    client, calls, _clock = _client([(201, _submission()), (200, {"ok": True})])
    with pytest.raises(UncertainExecution):
        client.run("email", "send", {})
    assert calls.count(("POST", f"/actions/{ACTION}/execute")) == 1
    client.close()

    client, calls, _clock = _client([(201, _submission()), (418, {"detail": LEAK})])
    with pytest.raises(UncertainExecution) as raised:
        client.run("email", "send", {})
    assert LEAK not in str(raised.value)
    assert calls.count(("POST", f"/actions/{ACTION}/execute")) == 1
    client.close()


def test_not_started_after_an_uncertain_execution_does_not_execute_again():
    first, calls, _clock = _client([(201, _submission()), httpx.ReadTimeout("timed out")])
    with pytest.raises(UncertainExecution):
        first.run("email", "send", {})
    first.close()

    second, later, _clock = _client([(200, _observed(decision="ALLOW", action_status="allowed", approval_status=None))])
    observed = second.resume(ACTION)
    assert observed.execution_status == "not_started"
    assert later == [("GET", f"/actions/{ACTION}/status")]
    assert calls.count(("POST", f"/actions/{ACTION}/execute")) == 1
    second.close()


def test_resume_monitors_without_posting():
    client, calls, clock = _client([(200, _observed()), (200, _observed()), (200, _approved())], approval_timeout=10)
    observed = client.resume(ACTION)
    assert observed.approval_status == "approved"
    assert observed.approval_effectively_expired is False
    assert calls == [("GET", f"/actions/{ACTION}/status")] * 3
    assert clock.sleeps == [2, 2]
    client.close()


def test_resume_reports_terminal_states_and_stops_for_closed_approvals():
    client, calls, _clock = _client([(200, _observed(execution_status="executing"))])
    assert client.resume(ACTION).execution_status == "executing"
    assert calls == [("GET", f"/actions/{ACTION}/status")]
    client.close()

    client, calls, _clock = _client([(200, _observed(execution_status="succeeded"))])
    assert client.resume(ACTION).execution_status == "succeeded"
    assert all(method == "GET" for method, _path in calls)
    client.close()

    client, _calls, _clock = _client([(200, _observed(approval_status="rejected", action_status="rejected"))])
    with pytest.raises(ApprovalRejected) as rejected:
        client.resume(ACTION)
    assert rejected.value.action_id == uuid.UUID(ACTION)
    client.close()

    client, _calls, _clock = _client([(200, _observed(approval_effectively_expired=True))])
    with pytest.raises(ApprovalExpired) as expired:
        client.resume(ACTION)
    assert expired.value.action_id == uuid.UUID(ACTION)
    client.close()


def test_resume_timeout_and_a_new_client_do_not_execute():
    client, calls, _clock = _client([(200, _observed())] * 5, approval_timeout=3, poll_interval=2)
    with pytest.raises(ApprovalTimeout) as raised:
        client.resume(ACTION)
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert all(method == "GET" for method, _path in calls)
    client.close()

    restarted, calls, _clock = _client([(200, _approved())])
    observed = restarted.resume(ACTION, approval_timeout=4)
    assert observed.approval_status == "approved"
    assert calls == [("GET", f"/actions/{ACTION}/status")]
    restarted.close()


def test_invalid_polling_configuration_is_rejected_before_submission():
    client, calls, _clock = _client([(201, _submission())])
    for value in (0, -1, True, False, math.nan, math.inf):
        with pytest.raises(ConfigurationError):
            client.run("email", "send", {}, approval_timeout=value)
        with pytest.raises(ConfigurationError):
            client.run("email", "send", {}, poll_interval=value)
    assert calls == []
    with pytest.raises(ConfigurationError):
        AgentShield(KEY, "https://api.example.com", poll_interval=0.5)
    client.close()


def test_per_call_poll_interval_overrides_the_client_default():
    client, _calls, clock = _client(
        [(201, _submission("REQUIRE_APPROVAL", "pending_approval")), (200, _observed()), (200, _approved()), (200, _execution())],
        poll_interval=5,
        approval_timeout=10,
    )
    client.run("email", "send", {}, poll_interval=1)
    assert clock.sleeps == [1]
    client.close()
