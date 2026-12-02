"""Offline reason codes for the production response parser. No network call is made."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.config import settings
from app.security.explanation_facts import build_explanation_facts
from app.security.explanation_fallback import deterministic_explanation
from app.security.explanation_limits import gate
from app.security import gemini_explainer
from app.security.gemini_explainer import (
    STATEMENT_TEXT,
    _MAX_RESPONSE_BYTES,
    ProviderFailure,
    _compatible_sentence,
    explain,
    request_explanation,
)
from tests.gemini_response_shape import inspect_response_shape

SECRET = "synthetic-gemini-key"
LEAK = "provider-controlled-text-must-not-leak"
SIGNATURE = "sig-sensitive-opaque-value"
USER = "00000000-0000-4000-8000-0000000000bb"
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


def _enable(monkeypatch):
    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", SECRET)
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "gemini_timeout_seconds", "8")
    monkeypatch.setattr(settings, "gemini_max_output_tokens", "256")
    monkeypatch.setattr(settings, "gemini_max_output_chars", "500")
    monkeypatch.setattr(settings, "gemini_max_concurrent_requests", "2")
    monkeypatch.setattr(settings, "gemini_user_requests_per_minute", "10")
    monkeypatch.setattr(settings, "gemini_global_requests_per_minute", "30")
    monkeypatch.setattr(settings, "gemini_rate_limit_max_users", "1000")


def _body(text=None, *, parts=None, finish="STOP", candidates=None, feedback=None, omit_finish=False):
    if candidates is None:
        if parts is None:
            parts = [{"text": text}]
        candidate = {"content": {"parts": parts, "role": "model"}}
        if not omit_finish:
            candidate["finishReason"] = finish
        candidates = [candidate]
    payload = {"candidates": candidates, "usageMetadata": {"totalTokenCount": 1}, LEAK: "hidden"}
    if feedback is not None:
        payload["promptFeedback"] = feedback
    return json.dumps(payload).encode()


class _Transport:
    def __init__(self, status=200, body=b""):
        self.status = status
        self.body = body
        self.closed = False

    def __call__(self, _request):
        return self.status, self.body

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _reset_gate():
    gate.reset()
    yield
    gate.reset()


def _failure(monkeypatch, body, status=200):
    _enable(monkeypatch)
    sender = _Transport(status=status, body=body)
    with pytest.raises(ProviderFailure) as raised:
        request_explanation(_facts(), transport=sender)
    assert sender.closed is True
    assert LEAK not in str(raised.value)
    assert LEAK not in repr(raised.value)
    assert SECRET not in str(raised.value)
    return raised.value


@pytest.mark.parametrize(
    ("body", "reason", "category"),
    [
        (b"\xff", "invalid_utf8", "malformed"),
        (b"{", "malformed_response_json", "malformed"),
        (json.dumps(["array"]).encode(), "unexpected_response_type", "malformed"),
        (_body(feedback={"blockReason": "SAFETY", "message": LEAK}), "blocked_prompt", "invalid_output"),
        (_body(candidates=[]), "missing_candidates", "invalid_output"),
        (_body(candidates=[{}, {}]), "unexpected_candidate_count", "invalid_output"),
        (_body(candidates=["candidate"]), "invalid_candidate", "invalid_output"),
        (_body("{}", omit_finish=True), "missing_finish_reason", "invalid_output"),
        (_body("{}", finish="MAX_TOKENS"), "unexpected_finish_reason", "invalid_output"),
        (_body("{}", finish=LEAK), "unexpected_finish_reason", "invalid_output"),
        (_body(candidates=[{"finishReason": "STOP"}]), "missing_content", "invalid_output"),
        (_body(parts=[]), "missing_parts", "invalid_output"),
        (_body(parts=["part"]), "invalid_part", "invalid_output"),
        (_body(parts=[{"inlineData": {"data": LEAK}}]), "unexpected_non_text_part", "invalid_output"),
        (_body(parts=[{"text": "{}", "providerNote": LEAK}]), "unexpected_part_metadata", "invalid_output"),
        (_body(parts=[{"text": "{}", "thoughtSignature": {"value": LEAK}}]), "unexpected_part_metadata", "invalid_output"),
        (_body(parts=[{"thought": True, "text": LEAK}]), "thought_only_response", "invalid_output"),
        (
            _body(parts=[{"text": '{"statement":"allow_not_started"}'}, {"text": '{"statement":"allow_not_started"}'}]),
            "multiple_text_parts",
            "invalid_output",
        ),
        (_body(parts=[{"thought": False}]), "missing_candidate_text", "invalid_output"),
        (_body("   "), "empty_candidate_text", "empty"),
        (_body("{"), "malformed_statement_json", "malformed"),
        (_body(json.dumps(["not-an-object"])), "malformed_statement_json", "malformed"),
        (_body(json.dumps({"statement": "allow_not_started", "extra": LEAK})), "invalid_statement_schema", "invalid_output"),
        (_body(json.dumps({})), "invalid_statement_schema", "invalid_output"),
        (_body(json.dumps({"statement": "not_a_code"})), "invalid_statement_schema", "invalid_output"),
        (_body(json.dumps({"statement": " allow_not_started "})), "invalid_statement_schema", "invalid_output"),
    ],
)
def test_each_validation_branch_has_one_fixed_reason(monkeypatch, body, reason, category):
    failure = _failure(monkeypatch, body)
    assert failure.reason == reason
    assert failure.code == category
    assert failure.http_status == 200
    assert LEAK not in json.dumps({"reason": failure.reason, "code": failure.code})
    result = explain(_facts(), transport=_Transport(body=body))
    local = deterministic_explanation(_facts())
    assert result.explanation_source == "deterministic_fallback"
    assert result.explanation == local.explanation
    assert result.review_guidance == local.review_guidance
    assert gate.snapshot()["active"] == 0
    assert LEAK not in result.explanation


def test_valid_single_part_response_is_accepted(monkeypatch):
    _enable(monkeypatch)
    body = _body(json.dumps({"statement": "allow_not_started"}))
    draft = request_explanation(_facts(), transport=_Transport(body=body))
    assert draft.statement == "allow_not_started"
    result = explain(_facts(), transport=_Transport(body=body))
    assert result.explanation_source == "gemini"
    assert "Supplementary note:" in result.explanation
    assert LEAK not in result.explanation


def test_incompatible_statement_uses_its_own_reason_and_falls_back(monkeypatch):
    _enable(monkeypatch)
    body = _body(json.dumps({"statement": "allow_not_started"}))
    result = explain(_pending(), transport=_Transport(body=body))
    assert result.explanation_source == "deterministic_fallback"
    assert result.review_guidance == deterministic_explanation(_pending()).review_guidance
    assert "allow_not_started" not in result.explanation
    assert gate.snapshot()["active"] == 0
    with pytest.raises(ProviderFailure) as raised:
        _compatible_sentence("allow_not_started", _pending())
    assert raised.value.reason == "incompatible_statement"
    assert raised.value.code == "invalid_output"
    assert raised.value.http_status == 200
    assert LEAK not in str(raised.value)


def test_oversized_response_keeps_a_distinct_reason(monkeypatch):
    _enable(monkeypatch)
    body = b"x" * (_MAX_RESPONSE_BYTES + 1)
    failure = _failure(monkeypatch, body)
    assert failure.code == "rejected"
    assert failure.reason == "response_too_large"
    assert failure.http_status == 200
    assert gate.snapshot()["active"] == 0


def test_response_shape_helper_reports_only_fixed_categories():
    facts = _facts()
    body = _body(
        None,
        parts=[
            {"text": LEAK, "thought": True, "thoughtSignature": LEAK},
            {"text": json.dumps({"statement": "allow_not_started"}), "thoughtSignature": LEAK},
        ],
    )
    shape = inspect_response_shape(body, facts=facts)
    encoded = json.dumps(shape)
    assert LEAK not in encoded
    assert SECRET not in encoded
    assert shape["top_level"] == "object"
    assert shape["candidate_count"] == 1
    assert shape["finish_reason"] == "STOP"
    assert shape["thought_part_count"] == 1
    assert shape["text_part_count"] == 1
    assert shape["thought_signature_present"] is True
    assert shape["provider_draft"] == "accepted"
    assert shape["statement_match"] == "match"
    blocked = inspect_response_shape(_body("{}", feedback={"blockReason": LEAK}))
    assert blocked["prompt_blocked"] == "true"
    assert LEAK not in json.dumps(blocked)
    unknown = inspect_response_shape(_body("{}", finish="NOT_A_DOCUMENTED_REASON"))
    assert unknown["finish_reason"] == "unexpected"
    assert "NOT_A_DOCUMENTED_REASON" not in json.dumps(unknown)


def test_response_shape_reports_split_text_without_accepting_it(monkeypatch):
    parts = [{"text": '{"statement":'}, {"text": '"allow_not_started"}'}]
    shape = inspect_response_shape(_body(None, parts=parts), facts=_facts())
    assert shape["text_part_count"] == 2
    assert shape["provider_draft"] == "accepted"
    assert shape["statement_match"] == "match"
    _enable(monkeypatch)
    failure = _failure(monkeypatch, _body(None, parts=parts))
    assert failure.reason == "multiple_text_parts"


def test_production_package_does_not_import_the_shape_helper():
    root = Path(__file__).parents[1] / "app"
    for path in root.rglob("*.py"):
        text = path.read_text()
        assert "gemini_response_shape" not in text


def _statement(code="allow_not_started", **part):
    body = {"text": json.dumps({"statement": code})}
    body.update(part)
    return _body(parts=[body])


def _assert_no_signature(value):
    encoded = value if isinstance(value, str) else json.dumps(value)
    assert SIGNATURE not in encoded
    assert LEAK not in encoded


@pytest.mark.parametrize(
    "part",
    [
        {},
        {"thoughtSignature": SIGNATURE},
        {"thought": False, "thoughtSignature": SIGNATURE},
        {"thoughtSignature": ""},
    ],
)
def test_string_thought_signature_is_ignored(monkeypatch, caplog, part):
    _enable(monkeypatch)
    sender = _Transport(body=_statement(**part))
    draft = request_explanation(_facts(), transport=sender)
    assert draft.statement == "allow_not_started"
    assert sender.closed is True
    result = explain(_facts(), user_key=USER, transport=_Transport(body=_statement(**part)))
    local = deterministic_explanation(_facts())
    assert result.explanation_source == "gemini"
    assert result.explanation == f"{local.explanation}\n\n{STATEMENT_TEXT['allow_not_started']}"
    assert result.review_guidance == local.review_guidance
    assert set(result.model_dump()) == {"explanation", "review_guidance", "explanation_source"}
    _assert_no_signature(result.model_dump())
    _assert_no_signature(caplog.text)
    assert gate.snapshot()["active"] == 0


@pytest.mark.parametrize("signature", [{"value": SIGNATURE}, [SIGNATURE], 7, True, None])
def test_malformed_thought_signature_is_rejected(monkeypatch, caplog, signature):
    failure = _failure(monkeypatch, _statement(thoughtSignature=signature))
    assert failure.reason == "unexpected_part_metadata"
    assert failure.code == "invalid_output"
    assert failure.http_status == 200
    _assert_no_signature(str(failure))
    _assert_no_signature(repr(failure))
    _assert_no_signature(caplog.text)


def test_signature_with_unknown_or_non_text_fields_is_rejected(monkeypatch):
    unknown = _failure(
        monkeypatch,
        _statement(thoughtSignature=SIGNATURE, providerNote=LEAK),
    )
    assert unknown.reason == "unexpected_part_metadata"
    assert unknown.http_status == 200
    non_text = _failure(
        monkeypatch,
        _statement(thoughtSignature=SIGNATURE, inlineData={"data": SIGNATURE}),
    )
    assert non_text.reason == "unexpected_non_text_part"
    assert non_text.http_status == 200
    _assert_no_signature(str(unknown))
    _assert_no_signature(str(non_text))


def test_signature_without_ordinary_answer_text_is_rejected(monkeypatch):
    thought = _failure(
        monkeypatch,
        _body(parts=[{"thought": True, "text": SIGNATURE, "thoughtSignature": SIGNATURE}]),
    )
    assert thought.reason == "thought_only_response"
    assert thought.http_status == 200
    signature_only = _failure(monkeypatch, _body(parts=[{"thoughtSignature": SIGNATURE}]))
    assert signature_only.reason == "missing_candidate_text"
    assert signature_only.http_status == 200
    split = _failure(
        monkeypatch,
        _body(
            parts=[
                {"text": '{"statement":', "thoughtSignature": SIGNATURE},
                {"text": '"allow_not_started"}', "thoughtSignature": SIGNATURE},
            ]
        ),
    )
    assert split.reason == "multiple_text_parts"
    assert split.http_status == 200


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"omit_finish": True}, "missing_finish_reason"),
        ({"finish": "MAX_TOKENS"}, "unexpected_finish_reason"),
        ({"feedback": {"blockReason": "SAFETY", "message": SIGNATURE}}, "blocked_prompt"),
    ],
)
def test_signature_does_not_bypass_response_guards(monkeypatch, kwargs, reason):
    text = json.dumps({"statement": "allow_not_started"})
    failure = _failure(
        monkeypatch,
        _body(parts=[{"text": text, "thoughtSignature": SIGNATURE}], **kwargs),
    )
    assert failure.reason == reason
    assert failure.http_status == 200
    assert SIGNATURE not in str(failure)


@pytest.mark.parametrize(
    "text",
    [
        "{",
        json.dumps({"statement": "allow_not_started", "extra": SIGNATURE}),
        json.dumps({"statement": "not_a_code"}),
    ],
)
def test_signature_does_not_bypass_statement_validation(monkeypatch, text):
    failure = _failure(monkeypatch, _body(parts=[{"text": text, "thoughtSignature": SIGNATURE}]))
    assert failure.reason in {"malformed_statement_json", "invalid_statement_schema"}
    assert failure.http_status == 200
    assert SIGNATURE not in str(failure)


def test_incompatible_statement_with_signature_falls_back(monkeypatch):
    _enable(monkeypatch)
    body = _statement("allow_not_started", thoughtSignature=SIGNATURE)
    result = explain(_pending(), user_key=USER, transport=_Transport(body=body))
    local = deterministic_explanation(_pending())
    assert result.explanation_source == "deterministic_fallback"
    assert result.explanation == local.explanation
    assert result.review_guidance == local.review_guidance
    assert SIGNATURE not in result.explanation
    with pytest.raises(ProviderFailure) as raised:
        _compatible_sentence("allow_not_started", _pending())
    assert raised.value.reason == "incompatible_statement"
    assert raised.value.http_status == 200
    assert gate.snapshot()["active"] == 0


def test_observed_live_shape_is_accepted_and_disabled_stays_local(monkeypatch, caplog):
    _enable(monkeypatch)
    body = _body(
        parts=[
            {
                "text": json.dumps({"statement": "approval_pending_open"}),
                "thoughtSignature": SIGNATURE,
            }
        ]
    )
    sender = _Transport(body=body)
    result = explain(_pending(), user_key=USER, transport=sender)
    local = deterministic_explanation(_pending())
    assert sender.closed is True
    assert result.explanation_source == "gemini"
    assert result.explanation == f"{local.explanation}\n\n{STATEMENT_TEXT['approval_pending_open']}"
    assert result.review_guidance == local.review_guidance
    assert "approved" not in result.explanation.lower()
    assert "executed" not in result.explanation.lower()
    _assert_no_signature(result.model_dump())
    _assert_no_signature(caplog.text)
    shape = inspect_response_shape(body, facts=_pending())
    assert shape["thought_signature_present"] is True
    assert shape["provider_draft"] == "accepted"
    assert shape["statement_match"] == "match"
    assert SIGNATURE not in json.dumps(shape)
    snapshot = gate.snapshot()
    assert snapshot["active"] == 0
    assert snapshot["global_attempts"] == 1
    assert snapshot["user_attempts"] == {USER: 1}

    monkeypatch.setattr(settings, "gemini_enabled", False)

    def unavailable(*_args, **_kwargs):
        raise AssertionError("provider")

    monkeypatch.setattr(gemini_explainer, "_exchange", unavailable)
    monkeypatch.setattr(gemini_explainer, "_opener", unavailable)
    disabled = explain(_pending(), user_key=USER, transport=unavailable)
    assert disabled.explanation_source == "deterministic_fallback"
    assert disabled.explanation == local.explanation
    assert disabled.review_guidance == local.review_guidance
    assert gate.snapshot()["global_attempts"] == 1
    assert gate.snapshot()["active"] == 0
