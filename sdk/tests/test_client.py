"""SDK unit tests. They use a mock transport and do not open a network connection."""

import uuid

import httpx
import pytest

from agentshield import (
    ActionNotFound,
    AgentActionStatus,
    AgentMismatch,
    AgentShield,
    ApprovalUnavailable,
    BackendUnavailable,
    ClientClosed,
    ConfigurationError,
    Execution,
    ExecutionConflict,
    InactiveAgent,
    InvalidCredentials,
    MalformedResponse,
    NetworkTimeout,
    PolicyDenied,
    RateLimited,
    RequestRejected,
    SimulatorFailed,
    UncertainExecution,
    UncertainSubmission,
    UnexpectedResponse,
    UnknownOutcome,
)

KEY = "synthetic-key-do-not-log"
AGENT = "8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60"
ACTION = "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314"
LEAK = "submitted-password-secret"
OTHER_ACTION = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _client(handler, **kwargs):
    requests = []

    def transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = AgentShield(
        KEY,
        kwargs.pop("base_url", "https://api.example.com"),
        agent_id=kwargs.pop("agent_id", AGENT),
        _transport=httpx.MockTransport(transport),
        **kwargs,
    )
    return client, requests


def _submission(agent_id: str = AGENT) -> dict:
    return {
        "id": ACTION,
        "agent_id": agent_id,
        "tool": "email",
        "action": "send",
        "resource": "inbox",
        "arguments": {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
        "decision": "ALLOW",
        "status": "allowed",
        "created_at": "2026-12-01T12:00:00Z",
    }


def _status(action_id: str = ACTION, **overrides) -> dict:
    body = {
        "action_request_id": action_id,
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
        "result": {"outcome": "sent"},
    }
    body.update(overrides)
    return body


def _json(status: int, payload: object) -> httpx.Response:
    return httpx.Response(status, json=payload)


def test_configuration_rejects_unsafe_values():
    for base_url in (
        "https://api.example.com",
        "http://localhost:8000",
        "http://127.0.0.1:8000/",
        "http://[::1]:8000",
    ):
        client = AgentShield(KEY, base_url)
        assert client._client.follow_redirects is False
        assert client._client.trust_env is False
        client.close()
    with pytest.raises(ConfigurationError):
        AgentShield(KEY, "http://api.example.com")
    with pytest.raises(ConfigurationError):
        AgentShield(KEY, "http://localhost.example.com")
    with pytest.raises(ConfigurationError) as embedded:
        AgentShield(KEY, "http://user:secret-password@127.0.0.1:8000")
    assert "secret-password" not in str(embedded.value)
    with pytest.raises(ConfigurationError):
        AgentShield(KEY, "https://api.example.com?token=secret")
    with pytest.raises(ConfigurationError):
        AgentShield(KEY, "https://api.example.com#fragment")
    with pytest.raises(ConfigurationError):
        AgentShield("", "https://api.example.com")
    with pytest.raises(ConfigurationError):
        AgentShield("   ", "https://api.example.com")
    for timeout in (0, -1, True, float("nan")):
        with pytest.raises(ConfigurationError):
            AgentShield(KEY, "https://api.example.com", timeout=timeout)
    with pytest.raises(ConfigurationError):
        AgentShield(KEY, "https://api.example.com", agent_id="not-a-uuid")
    with pytest.raises(TypeError):
        AgentShield(KEY, "https://api.example.com", verify=False)


def test_submit_status_and_execute_use_the_documented_requests():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/actions":
            return _json(201, _submission())
        if request.method == "GET" and request.url.path == f"/actions/{ACTION}/status":
            return _json(200, _status())
        if request.method == "POST" and request.url.path == f"/actions/{ACTION}/execute":
            assert request.content == b""
            return _json(200, _execution())
        raise AssertionError(request.method + " " + request.url.path)

    client, requests = _client(handler, base_url="http://127.0.0.1:8000/")
    submitted = client.submit(
        "email",
        "send",
        {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
        resource="inbox",
    )
    current = client.status(ACTION)
    finished = client.execute(ACTION)
    assert isinstance(submitted, type(submitted))
    assert submitted.decision == "ALLOW"
    assert submitted.id == uuid.UUID(ACTION)
    assert isinstance(current, AgentActionStatus)
    assert isinstance(finished, Execution)
    assert finished.result.outcome == "sent"
    assert finished.result.row_count is None
    assert [request.method for request in requests] == ["POST", "GET", "POST"]
    assert requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert requests[0].url == "http://127.0.0.1:8000/actions"
    sent = requests[0].read() if False else requests[0].content
    assert b"decision" not in sent
    assert b'"agent_id"' in sent
    assert requests[2].content == b""
    client.close()


def test_submit_requires_an_agent_id_and_does_not_execute():
    client, requests = _client(lambda _request: _json(201, _submission()), agent_id=None)
    with pytest.raises(ConfigurationError):
        client.submit("email", "send", {})
    assert requests == []
    client.close()


def test_status_accepts_nulls_and_unrecognized_values():
    body = _status(
        decision=None,
        action_status="unrecognized",
        approval_status=None,
        approval_effectively_expired=None,
        pending_expires_at=None,
        execution_status="unrecognized",
        execution_result={"outcome": "unrecognized", "password": LEAK},
    )
    client, _requests = _client(lambda _request: _json(200, body))
    current = client.status(ACTION)
    assert current.decision is None
    assert current.action_status == "unrecognized"
    assert current.approval_status is None
    assert current.execution_result is not None
    assert current.execution_result.outcome == "unrecognized"
    assert not hasattr(current.execution_result, "password")
    assert LEAK not in current.model_dump_json()
    client.close()


def test_response_validation_fails_closed():
    cases = [
        _status(action_request_id="not-a-uuid"),
        _status(action_request_id=OTHER_ACTION),
        _status(pending_expires_at="yesterday"),
        _status(approval_effectively_expired="false"),
        _status(decision="allow"),
        _status(decision="MAYBE"),
        _status(execution_result={"outcome": "read", "row_count": True}),
        _status(execution_result={"outcome": "read", "row_count": 1.5}),
        _status(execution_result={"outcome": "read", "row_count": "1"}),
        _status(execution_result=[]),
        {"decision": "ALLOW"},
    ]
    for body in cases:
        client, requests = _client(lambda _request, body=body: _json(200, body))
        with pytest.raises(MalformedResponse) as raised:
            client.status(ACTION)
        assert LEAK not in str(raised.value)
        assert "false" not in str(raised.value).lower() or body.get("approval_effectively_expired") != "false"
        assert len(requests) == 1
        client.close()


def test_successful_execution_discards_extra_result_fields():
    payload = _execution(result={"outcome": "sent", "password": LEAK, "row_count": 4})
    client, _requests = _client(lambda _request: _json(200, payload))
    finished = client.execute(ACTION)
    assert finished.result.model_dump() == {"outcome": "sent", "row_count": None}
    assert LEAK not in finished.model_dump_json()
    client.close()


def test_execution_does_not_treat_http_success_as_tool_success():
    payloads = [
        _execution(execution_status="not_started", result=None),
        _execution(simulated="true"),
        _execution(result={"outcome": "deleted"}),
        _execution(result={"outcome": "sent", "row_count": True, "password": LEAK}),
        _execution(action_request_id=OTHER_ACTION),
    ]
    for payload in payloads:
        client, requests = _client(lambda _request, payload=payload: _json(200, payload))
        with pytest.raises(UncertainExecution) as raised:
            client.execute(ACTION)
        assert raised.value.action_id == uuid.UUID(ACTION)
        assert LEAK not in str(raised.value)
        assert len(requests) == 1
        client.close()


def test_database_read_accepts_only_an_integer_row_count():
    payload = _execution(
        tool="database",
        action="read",
        result={"outcome": "read", "row_count": 1, "note": LEAK},
    )
    client, _requests = _client(lambda _request: _json(200, payload))
    finished = client.execute(ACTION)
    assert finished.result.outcome == "read"
    assert finished.result.row_count == 1
    assert LEAK not in finished.model_dump_json()
    client.close()


def test_http_errors_map_without_exposing_server_text():
    secret_detail = {"detail": f"internal {LEAK}"}
    cases = [
        (401, {"detail": "Invalid API key."}, InvalidCredentials, "status"),
        (403, {"detail": "This agent is inactive."}, InactiveAgent, "status"),
        (403, {"detail": "The API key does not match this agent."}, AgentMismatch, "submit"),
        (403, {"detail": "A blocked action cannot be executed."}, PolicyDenied, "execute"),
        (403, {"detail": "The current policy blocks execution."}, PolicyDenied, "execute"),
        (404, {"detail": "Action not found."}, ActionNotFound, "execute"),
        (409, {"detail": "This action is waiting for approval."}, ApprovalUnavailable, "execute"),
        (409, {"detail": {"message": "This action cannot be executed again.", "result": {"password": LEAK}}}, ExecutionConflict, "execute"),
        (409, {"detail": {"message": "The execution claim expired with an uncertain outcome and will not be retried."}}, UnknownOutcome, "execute"),
        (413, {"detail": f"too large {LEAK}"}, RequestRejected, "submit"),
        (422, {"detail": [{"msg": LEAK}]}, RequestRejected, "submit"),
        (429, {"detail": "Too many requests. Try again later."}, UncertainExecution, "execute"),
        (429, {"detail": "Too many requests. Try again later."}, UncertainSubmission, "submit"),
        (429, {"detail": "Too many requests. Try again later."}, RateLimited, "status"),
        (429, {"detail": f"gateway {LEAK}", "Retry-After": "999999"}, UncertainExecution, "execute"),
        (429, {"detail": f"gateway {LEAK}"}, UncertainSubmission, "submit"),
        (429, {"detail": f"gateway {LEAK}"}, UnexpectedResponse, "status"),
        (502, {"detail": {"message": "The simulated tool reported a failure.", "result": {"password": LEAK}}}, SimulatorFailed, "execute"),
        (503, {"detail": "The database could not complete the request."}, BackendUnavailable, "status"),
        (503, {"detail": {"message": "The execution outcome is uncertain and will not be retried."}}, UnknownOutcome, "execute"),
        (418, secret_detail, UnexpectedResponse, "status"),
    ]
    for status, payload, expected, operation in cases:
        client, requests = _client(lambda _request, payload=payload, status=status: _json(status, payload))
        with pytest.raises(expected) as raised:
            _call(client, operation)
        assert LEAK not in str(raised.value)
        expected_calls = 3 if operation == "status" and expected is BackendUnavailable else 1
        assert len(requests) == expected_calls
        client.close()


def test_invalid_argument_refusal_is_definite_and_other_403s_stay_uncertain():
    detail = "The stored arguments are not valid for this tool."
    client, requests = _client(lambda _request: _json(403, {"detail": detail}))
    with pytest.raises(RequestRejected) as refused:
        client.execute(ACTION)
    assert refused.value.status_code == 403
    assert refused.value.action_id == uuid.UUID(ACTION)
    assert str(refused.value) == "The backend rejected the stored arguments."
    assert detail not in str(refused.value)
    assert len(requests) == 1
    client.close()

    for payload in (
        {"detail": "The stored arguments are not valid for this tool"},
        {"detail": f"{detail} {LEAK}"},
        {"detail": "This refusal is not recognized."},
    ):
        client, requests = _client(lambda _request, payload=payload: _json(403, payload))
        with pytest.raises(UncertainExecution) as uncertain:
            client.execute(ACTION)
        assert uncertain.value.action_id == uuid.UUID(ACTION)
        assert uncertain.value.status_code == 403
        assert LEAK not in str(uncertain.value)
        assert len(requests) == 1
        client.close()

    client, requests = _client(lambda _request: _json(403, {"detail": "A blocked action cannot be executed."}))
    with pytest.raises(PolicyDenied) as denied:
        client.execute(ACTION)
    assert denied.value.status_code == 403
    assert len(requests) == 1
    client.close()

    client, requests = _client(lambda _request: _json(403, {"detail": detail}))
    with pytest.raises(RequestRejected):
        client.status(ACTION)
    assert len(requests) == 1
    client.close()


def test_submit_and_execute_are_not_retried_or_chained():
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return _json(503, {"detail": "The database could not complete the request."})

    client, _requests = _client(handler)
    with pytest.raises(UncertainSubmission):
        client.submit("email", "send", {"body": LEAK})
    assert calls["count"] == 1
    with pytest.raises(UncertainExecution) as raised:
        client.execute(ACTION)
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert calls["count"] == 2
    client.close()


def test_transport_failures_do_not_claim_the_action_was_absent():
    def connect(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    def read_timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    submit_client, _requests = _client(connect)
    with pytest.raises(NetworkTimeout):
        submit_client.submit("email", "send", {})
    submit_client.close()

    delayed, delayed_requests = _client(read_timeout)
    with pytest.raises(UncertainSubmission):
        delayed.submit("email", "send", {})
    assert len(delayed_requests) == 1
    with pytest.raises(UncertainExecution) as raised:
        delayed.execute(ACTION)
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert len(delayed_requests) == 2
    with pytest.raises(NetworkTimeout):
        delayed.status(ACTION)
    assert len(delayed_requests) == 5
    delayed.close()


def test_redirects_are_not_followed():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://evil.example/collect"})

    client, requests = _client(handler)
    with pytest.raises(UnexpectedResponse) as raised:
        client.status(ACTION)
    assert len(requests) == 1
    assert "evil.example" not in str(raised.value)
    assert KEY not in str(raised.value)
    client.close()


def test_credentials_are_absent_from_text_and_errors():
    client, _requests = _client(lambda _request: _json(401, {"detail": KEY}))
    assert KEY not in repr(client)
    assert KEY not in str(client)
    with pytest.raises(InvalidCredentials) as raised:
        client.status(ACTION)
    assert KEY not in str(raised.value)
    assert KEY not in repr(raised.value)
    client.close()


def test_malformed_json_and_cleanup():
    client, _requests = _client(lambda _request: httpx.Response(201, content=b"not-json"))
    with pytest.raises(UncertainSubmission):
        client.submit("email", "send", {})
    with client:
        assert client._closed is False
    assert client._closed is True
    client.close()
    with pytest.raises(ClientClosed):
        client.status(ACTION)


def test_submission_must_match_the_configured_agent_and_operation():
    foreign = _submission(agent_id=OTHER_ACTION)
    client, requests = _client(lambda _request: _json(201, foreign))
    with pytest.raises(UncertainSubmission) as mismatched_agent:
        client.submit("email", "send", {})
    assert mismatched_agent.value.action_id is None
    assert len(requests) == 1
    client.close()

    changed = _submission()
    changed["tool"] = "files"
    client, requests = _client(lambda _request: _json(201, changed))
    with pytest.raises(UncertainSubmission) as mismatched_tool:
        client.submit("email", "send", {})
    assert mismatched_tool.value.action_id == uuid.UUID(ACTION)
    assert "files" not in str(mismatched_tool.value)
    assert len(requests) == 1
    client.close()


def test_submission_rejects_a_changed_resource_without_echoing_it():
    body = _submission()
    body["resource"] = "private-resource-value"
    client, requests = _client(lambda _request: _json(201, body))
    with pytest.raises(UncertainSubmission) as raised:
        client.submit("email", "send", {"to": "person@example.com", "subject": "Hello", "body": "A short note"}, resource="inbox")
    assert raised.value.action_id == uuid.UUID(ACTION)
    assert "private-resource-value" not in str(raised.value)
    assert len(requests) == 1
    client.close()


def test_a_copied_rate_limit_detail_does_not_prove_the_action_was_unchanged():
    detail = {"detail": "Too many requests. Try again later."}
    client, requests = _client(lambda _request: _json(429, detail))
    with pytest.raises(UncertainExecution) as executed:
        client.execute(ACTION)
    assert executed.value.status_code == 429
    assert "may have reached the backend" in str(executed.value)
    assert "before changing" not in str(executed.value)
    assert "did not" not in str(executed.value).replace("did not retry", "")
    assert len(requests) == 1
    client.close()
    client, requests = _client(lambda _request: _json(429, detail))
    with pytest.raises(UncertainSubmission) as submitted:
        client.submit("email", "send", {"body": "note"})
    assert submitted.value.status_code == 429
    assert "may have reached the backend" in str(submitted.value)
    assert "before changing" not in str(submitted.value)
    assert len(requests) == 1
    client.close()
    client, requests = _client(lambda _request: _json(429, detail))
    with pytest.raises(RateLimited) as limited:
        client.status(ACTION)
    assert str(limited.value) == "The response was HTTP 429."
    assert limited.value.status_code == 429
    assert "before changing" not in str(limited.value)
    assert len(requests) == 1
    client.close()


def test_invalid_action_id_is_rejected_before_a_request():
    client, requests = _client(lambda _request: _json(200, _status()))
    with pytest.raises(ConfigurationError):
        client.status("not-a-uuid")
    with pytest.raises(ConfigurationError):
        client.execute("../actions")
    assert requests == []
    client.close()


def _call(client: AgentShield, operation: str) -> None:
    if operation == "submit":
        client.submit("email", "send", {})
    elif operation == "status":
        client.status(ACTION)
    else:
        client.execute(ACTION)
