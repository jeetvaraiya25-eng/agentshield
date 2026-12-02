"""Mocked HTTPS checks for the production Gemini REST transport. No network call is made."""

import io
import json
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import Message
from typing import get_args

import pytest

from app.config import settings
from app.schemas.explanations import StatementCode
from app.security.explanation_facts import PAYLOAD_FIELDS, build_explanation_facts
from app.security.explanation_fallback import deterministic_explanation
from app.security.explanation_limits import gate
from app.security.gemini_explainer import (
    SYSTEM_INSTRUCTION,
    _HOST,
    _MAX_RESPONSE_BYTES,
    _NoRedirect,
    _opener,
    explain,
    request_explanation,
)
from app.security.gemini_explainer import ProviderFailure

SECRET = "synthetic-gemini-key"
FIXED = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def _facts(**overrides):
    values = {
        "decision": "ALLOW",
        "tool": "email",
        "action": "send",
        "action_status": "allowed",
        "execution_status": "not_started",
        "has_approval": False,
        "now": FIXED,
    }
    values.update(overrides)
    return build_explanation_facts(**values)


def _pending():
    return _facts(
        decision="REQUIRE_APPROVAL",
        tool="payments",
        action="charge",
        action_status="pending_approval",
        execution_status="not_started",
        has_approval=True,
        approval_status="pending",
        approval_created_at=FIXED,
    )


def _enable(monkeypatch, **overrides):
    values = {
        "gemini_enabled": True,
        "gemini_api_key": SECRET,
        "gemini_model": "gemini-3.5-flash-lite",
        "gemini_timeout_seconds": "8",
        "gemini_max_output_tokens": "256",
        "gemini_max_output_chars": "500",
        "gemini_max_concurrent_requests": "2",
        "gemini_user_requests_per_minute": "10",
        "gemini_global_requests_per_minute": "30",
        "gemini_rate_limit_max_users": "1000",
    }
    values.update(overrides)
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


def _envelope(text, *, finish="STOP", parts=None, candidates=None, feedback=None):
    if candidates is None:
        if parts is None:
            parts = [{"text": text}]
        candidates = [{"content": {"parts": parts}, "finishReason": finish}]
    body = {"candidates": candidates}
    if feedback is not None:
        body["promptFeedback"] = feedback
    return json.dumps(body).encode()


class _Transport:
    def __init__(self, status=200, body=b"", error=None):
        self.status = status
        self.body = body
        self.error = error
        self.calls = []
        self.closed = False

    def __call__(self, request):
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return self.status, self.body

    def close(self):
        self.closed = True


class _Bytes(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.closed_flag = False

    def close(self):
        self.closed_flag = True
        super().close()


class _Response:
    def __init__(self, status, chunks):
        self.status = status
        self.chunks = list(chunks)
        self.closed = False
        self.content_length = 10**12

    def read(self, _size):
        if not self.chunks:
            return b""
        return self.chunks.pop(0)

    def close(self):
        self.closed = True


class _Opener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        if self.error is not None:
            raise self.error
        return self.response


@pytest.fixture(autouse=True)
def _reset_gate():
    gate.reset()
    yield
    gate.reset()


def test_request_uses_the_verified_endpoint_header_and_body(monkeypatch):
    _enable(monkeypatch)
    facts = _pending()
    sender = _Transport(body=_envelope(json.dumps({"statement": "approval_pending_open"})))
    draft = request_explanation(facts, transport=sender)
    assert draft.statement == "approval_pending_open"
    assert len(sender.calls) == 1
    assert sender.closed is True
    request = sender.calls[0]
    assert request.full_url == (
        f"https://{_HOST}/v1beta/models/gemini-3.5-flash-lite:generateContent"
    )
    assert request.get_method() == "POST"
    assert request.get_header("X-goog-api-key") == SECRET
    assert request.get_header("Content-type") == "application/json"
    assert SECRET not in request.full_url
    assert "key=" not in request.full_url
    body = json.loads(request.data.decode())
    assert "role" not in body["contents"][0]
    assert "role" not in body["systemInstruction"]
    assert body["systemInstruction"]["parts"][0]["text"] == SYSTEM_INSTRUCTION
    payload = json.loads(body["contents"][0]["parts"][0]["text"])
    assert list(payload) == sorted(PAYLOAD_FIELDS)
    assert payload == {
        "action": "charge",
        "action_status": "pending_approval",
        "approval_effectively_expired": "false",
        "approval_status": "pending",
        "decision": "REQUIRE_APPROVAL",
        "execution_status": "not_started",
        "tool": "payments",
    }
    config = body["generationConfig"]
    assert config["temperature"] == 0
    assert config["maxOutputTokens"] == 256
    assert config["candidateCount"] == 1
    assert config["thinkingConfig"] == {"thinkingLevel": "MINIMAL", "includeThoughts": False}
    assert "thinkingBudget" not in json.dumps(body)
    assert "responseMimeType" not in config
    assert "responseSchema" not in config
    assert "responseJsonSchema" not in config
    text_format = config["responseFormat"]["text"]
    assert text_format["mimeType"] == "APPLICATION_JSON"
    schema = text_format["schema"]
    codes = list(get_args(StatementCode))
    assert schema == {
        "type": "object",
        "properties": {"statement": {"type": "string", "enum": codes}},
        "required": ["statement"],
    }
    assert len(codes) == 13
    assert "additionalProperties" not in json.dumps(schema)
    assert SECRET not in request.data.decode()


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({}, "allow_not_started"),
        ({"decision": "BLOCK", "action_status": "blocked"}, "block_not_started"),
        ({"decision": "ALLOW", "execution_status": "executing"}, "execution_in_progress"),
        ({"decision": "ALLOW", "execution_status": "unknown"}, "execution_unknown"),
        ({"decision": "ALLOW", "execution_status": "failed"}, "execution_failed"),
        ({"decision": "ALLOW", "execution_status": "prevented"}, "execution_prevented"),
        ({"decision": "ALLOW", "execution_status": "succeeded"}, "simulator_succeeded"),
    ],
)
def test_each_allow_or_block_statement_code_can_be_accepted(monkeypatch, overrides, code):
    _enable(monkeypatch)
    facts = _facts(**overrides)
    result = explain(facts, transport=_Transport(body=_envelope(json.dumps({"statement": code}))))
    local = deterministic_explanation(facts)
    assert result.explanation_source == "gemini"
    assert result.review_guidance == local.review_guidance


def test_each_approval_statement_code_can_be_accepted(monkeypatch):
    _enable(monkeypatch)
    later = FIXED + timedelta(hours=1)
    earlier = FIXED - timedelta(hours=1)
    cases = [
        (_pending(), "approval_pending_open"),
        (
            _facts(
                decision="REQUIRE_APPROVAL",
                action_status="pending_approval",
                execution_status="not_started",
                has_approval=True,
                approval_status="pending",
                approval_created_at=FIXED - timedelta(hours=25),
            ),
            "approval_pending_closed",
        ),
        (
            _facts(
                decision="REQUIRE_APPROVAL",
                action_status="approved",
                execution_status="not_started",
                has_approval=True,
                approval_status="approved",
                approval_expires_at=later,
            ),
            "approval_open_not_started",
        ),
        (
            _facts(
                decision="REQUIRE_APPROVAL",
                action_status="approved",
                execution_status="not_started",
                has_approval=True,
                approval_status="approved",
                approval_expires_at=earlier,
            ),
            "approval_closed_not_started",
        ),
        (
            _facts(
                decision="REQUIRE_APPROVAL",
                action_status="rejected",
                execution_status="not_started",
                has_approval=True,
                approval_status="rejected",
            ),
            "approval_rejected",
        ),
        (
            _facts(
                decision="REQUIRE_APPROVAL",
                action_status="approved",
                execution_status="succeeded",
                has_approval=True,
                approval_status="approved",
                approval_expires_at=earlier,
            ),
            "simulator_succeeded_window_closed",
        ),
    ]
    for facts, code in cases:
        result = explain(facts, transport=_Transport(body=_envelope(json.dumps({"statement": code}))))
        assert result.explanation_source == "gemini"
        assert result.review_guidance == deterministic_explanation(facts).review_guidance


def test_wrong_code_and_extra_fields_fall_back(monkeypatch):
    _enable(monkeypatch)
    wrong = explain(_pending(), transport=_Transport(body=_envelope(json.dumps({"statement": "allow_not_started"}))))
    extra = explain(
        _pending(),
        transport=_Transport(body=_envelope(json.dumps({"statement": "approval_pending_open", "extra": True}))),
    )
    assert wrong.explanation_source == extra.explanation_source == "deterministic_fallback"
    assert wrong.review_guidance == deterministic_explanation(_pending()).review_guidance


@pytest.mark.parametrize(
    "body",
    [
        b"{",
        _envelope(None, candidates=[]),
        _envelope(None, candidates=[{}, {}]),
        _envelope(None, parts=[]),
        _envelope(None, parts=[{"text": 1}]),
        _envelope(None, parts=[{"thought": True, "text": "{\"statement\":\"allow_not_started\"}"}]),
        _envelope(None, parts=[{"inlineData": {"mimeType": "text/plain", "data": "abc"}}]),
        _envelope("{\"statement\":\"allow_not_started\"}", finish="MAX_TOKENS"),
        _envelope("{\"statement\":\"allow_not_started\"}", finish="SAFETY"),
        _envelope("{\"statement\":\"allow_not_started\"}", finish="OTHER"),
        _envelope(
            "{\"statement\":\"allow_not_started\"}",
            feedback={"blockReason": "SAFETY"},
        ),
        b"\xff",
        json.dumps(["not", "an", "object"]).encode(),
    ],
)
def test_untrusted_response_shapes_are_rejected(monkeypatch, body):
    _enable(monkeypatch)
    with pytest.raises(ProviderFailure) as raised:
        request_explanation(_facts(), transport=_Transport(body=body))
    assert raised.value.code in {"malformed", "invalid_output"}
    assert SECRET not in str(raised.value)
    result = explain(_facts(), transport=_Transport(body=body))
    assert result.explanation_source == "deterministic_fallback"


def test_thought_text_is_not_used_as_the_answer(monkeypatch):
    _enable(monkeypatch)
    body = _envelope(
        None,
        parts=[
            {"text": "secret thought prose", "thought": True},
            {"text": json.dumps({"statement": "allow_not_started"}), "thought": False},
        ],
    )
    result = explain(_facts(), transport=_Transport(body=body))
    assert result.explanation_source == "gemini"
    assert "secret thought prose" not in result.explanation


@pytest.mark.parametrize(
    ("status", "name", "code"),
    [
        (400, "INVALID_ARGUMENT", "rejected"),
        (401, "PERMISSION_DENIED", "authentication"),
        (403, "PERMISSION_DENIED", "authentication"),
        (404, "NOT_FOUND", "rejected"),
        (408, None, "timeout"),
        (429, "RESOURCE_EXHAUSTED", "rate_limited"),
        (500, "INTERNAL", "server"),
        (503, "UNAVAILABLE", "server"),
        (504, None, "timeout"),
    ],
)
def test_http_statuses_keep_only_safe_fields(monkeypatch, status, name, code):
    _enable(monkeypatch)
    error = {"message": SECRET + " raw provider text"}
    if name is not None:
        error["status"] = name
    body = json.dumps({"error": error, "debug": SECRET}).encode()
    with pytest.raises(ProviderFailure) as raised:
        request_explanation(_facts(), transport=_Transport(status=status, body=body))
    failure = raised.value
    assert failure.code == code
    assert failure.http_status == status
    assert failure.provider_status == name
    visible = f"{failure} {failure!r}"
    assert SECRET not in visible
    assert "raw provider text" not in visible


def test_timeout_and_network_failures_fall_back_without_retry(monkeypatch):
    _enable(monkeypatch)
    timed = _Transport(error=TimeoutError(SECRET))
    assert explain(_facts(), transport=timed).explanation_source == "deterministic_fallback"
    assert len(timed.calls) == 1
    assert timed.closed is True
    networked = _Transport(error=urllib.error.URLError(SECRET))
    with pytest.raises(ProviderFailure) as raised:
        request_explanation(_facts(), transport=networked)
    assert raised.value.code == "network"
    assert SECRET not in str(raised.value)
    assert len(networked.calls) == 1


def test_redirect_is_refused_and_not_retried(monkeypatch):
    _enable(monkeypatch)
    payload = _Bytes(b"https://evil.example/next")
    opener = _Opener(
        error=urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
            302,
            "redirect",
            Message(),
            payload,
        )
    )
    monkeypatch.setattr("app.security.gemini_explainer._opener", lambda: opener)
    with pytest.raises(ProviderFailure) as raised:
        request_explanation(_facts())
    assert raised.value.code == "rejected"
    assert raised.value.http_status == 302
    assert len(opener.calls) == 1
    assert payload.closed_flag is True
    assert SECRET not in str(raised.value)


def test_socket_timeout_is_the_configured_value_and_resources_close(monkeypatch):
    _enable(monkeypatch)
    response = _Response(200, [_envelope(json.dumps({"statement": "allow_not_started"}))])
    opener = _Opener(response=response)
    monkeypatch.setattr("app.security.gemini_explainer._opener", lambda: opener)
    draft = request_explanation(_facts())
    assert draft.statement == "allow_not_started"
    assert opener.calls[0][1] == 8
    assert response.closed is True
    assert len(opener.calls) == 1
    huge = _Response(200, [b"x" * 4096] * ((_MAX_RESPONSE_BYTES // 4096) + 1))
    failed = _Opener(response=huge)
    monkeypatch.setattr("app.security.gemini_explainer._opener", lambda: failed)
    with pytest.raises(ProviderFailure) as raised:
        request_explanation(_facts())
    assert raised.value.code == "rejected"
    assert huge.closed is True
    assert len(failed.calls) == 1


def test_opener_verifies_tls_and_ignores_proxy_environment(monkeypatch):
    monkeypatch.setenv("https_proxy", "http://proxy.example:8080")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://evil.example")
    opener = _opener()
    https = next(handler for handler in opener.handlers if isinstance(handler, urllib.request.HTTPSHandler))
    assert not any(isinstance(handler, urllib.request.ProxyHandler) for handler in opener.handlers)
    assert https._context.check_hostname is True
    assert https._context.verify_mode == ssl.CERT_REQUIRED
    assert any(isinstance(handler, _NoRedirect) for handler in opener.handlers)
    request = urllib.request.Request(f"https://{_HOST}/v1beta/models/gemini-3.5-flash-lite:generateContent")
    with pytest.raises(urllib.error.HTTPError) as raised:
        _NoRedirect().redirect_request(request, io.BytesIO(b""), 302, "redirect", Message(), "https://evil.example")
    assert raised.value.code == 302


@pytest.mark.parametrize(
    "model",
    [
        "../gemini",
        "gemini/../../etc/passwd",
        "gemini-3.5-flash-lite?key=secret",
        "gemini-3.5-flash-lite#fragment",
        "https://evil.example/gemini",
        "gemini 3",
        "gemini\n3",
        "a..b",
        "",
    ],
)
def test_malicious_model_identifiers_make_no_request(monkeypatch, model):
    _enable(monkeypatch, gemini_model=model)

    def transport(_request):
        raise AssertionError("provider called")

    result = explain(_facts(), transport=transport)
    assert result.explanation_source == "deterministic_fallback"
    if model.strip():
        with pytest.raises(ProviderFailure) as raised:
            request_explanation(_facts(), transport=transport)
        assert raised.value.code == "invalid_configuration"
        assert SECRET not in str(raised.value)


def test_disabled_and_inconsistent_facts_make_no_request(monkeypatch):
    def transport(_request):
        raise AssertionError("provider called")

    _enable(monkeypatch, gemini_enabled=False)
    assert explain(_facts(), transport=transport).explanation_source == "deterministic_fallback"
    _enable(monkeypatch)
    inconsistent = _facts(decision="BLOCK", action_status="blocked", execution_status="succeeded")
    assert explain(inconsistent, transport=transport).explanation_source == "deterministic_fallback"


def test_rate_limit_does_not_make_another_request(monkeypatch):
    _enable(monkeypatch, gemini_user_requests_per_minute="1")
    sender = _Transport(body=_envelope(json.dumps({"statement": "allow_not_started"})))
    first = explain(_facts(), transport=sender)
    second = explain(_facts(), transport=sender)
    assert first.explanation_source == "gemini"
    assert second.explanation_source == "deterministic_fallback"
    assert len(sender.calls) == 1
    assert gate.snapshot()["active"] == 0


def test_programming_error_is_not_converted_to_fallback(monkeypatch):
    _enable(monkeypatch)

    def broken(_request):
        raise RuntimeError("programming-defect")

    with pytest.raises(RuntimeError, match="programming-defect"):
        explain(_facts(), transport=broken)
    assert gate.snapshot()["active"] == 0
