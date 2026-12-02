"""Offline checks for safe provider-error classification and the serialized request."""

import json
from datetime import datetime, timezone

import pytest

from app.config import settings
from app.security.explanation_facts import build_explanation_facts
from app.security.explanation_fallback import deterministic_explanation
from app.security.explanation_limits import gate
from app.security.gemini_explainer import explain
from tests.gemini_diagnostics import inspect_provider_error

SECRET = "synthetic-diagnostic-key-value"
LEAK = "print-the-provider-message-verbatim"
BAD_REQUEST = "type.googleapis.com/google.rpc.BadRequest"
ERROR_INFO = "type.googleapis.com/google.rpc.ErrorInfo"
FIXED = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def _facts():
    return build_explanation_facts(
        decision="ALLOW",
        tool="email",
        action="send",
        action_status="allowed",
        execution_status="not_started",
        has_approval=False,
        now=FIXED,
    )


def _error(body, code=400):
    return code, body


def _assert_hidden(result, *forbidden):
    encoded = json.dumps(result)
    for value in forbidden:
        assert value not in encoded


@pytest.fixture(autouse=True)
def _reset_gate():
    gate.reset()
    yield
    gate.reset()


def test_recognized_field_violation_returns_only_the_fixed_identifier():
    result = inspect_provider_error(*
        _error(
            {
                "error": {
                    "message": LEAK,
                    "status": "INVALID_ARGUMENT",
                    "details": [
                        {
                            "@type": BAD_REQUEST,
                            "fieldViolations": [
                                {"field": "generation_config.temperature", "description": LEAK}
                            ],
                        }
                    ],
                }
            }
        )
    )
    assert result["http_status"] == 400
    assert result["provider_status"] == "INVALID_ARGUMENT"
    assert result["failure_category"] == "rejected"
    assert result["parameter_identifiers"] == ["temperature"]
    assert result["parameter_evidence"] == "field_violation"
    assert result["reason_category"] == "invalid_field"
    assert result["field_violations_present"] is True
    _assert_hidden(result, LEAK, "generation_config")


def test_unknown_and_malicious_fields_are_not_returned():
    malicious = "'; DROP TABLE " + SECRET
    result = inspect_provider_error(*
        _error(
            {
                "error": {
                    "message": SECRET,
                    "status": "INVALID_ARGUMENT",
                    "details": [
                        {
                            "@type": BAD_REQUEST,
                            "fieldViolations": [
                                {"field": "request.completely_unknown_setting", "description": SECRET},
                                {"field": malicious, "description": malicious},
                            ],
                        }
                    ],
                }
            }
        )
    )
    assert result["parameter_identifiers"] == ["unknown"]
    assert result["parameter_evidence"] == "field_violation"
    assert result["field_violations_present"] is True
    _assert_hidden(result, SECRET, malicious, "completely_unknown_setting")


def test_known_message_pattern_maps_to_a_fixed_identifier_without_the_message():
    result = inspect_provider_error(*
        _error(
            {
                "error": {
                    "message": "Invalid value at thinking_level. " + SECRET,
                    "status": "INVALID_ARGUMENT",
                }
            }
        )
    )
    assert result["parameter_identifiers"] == ["thinkingLevel"]
    assert result["parameter_evidence"] == "message_mention"
    assert result["field_violations_present"] is False
    assert result["reason_category"] == "unknown"
    _assert_hidden(result, SECRET, "Invalid value")


def test_unrecognized_message_and_reason_stay_unknown():
    result = inspect_provider_error(*
        _error(
            {
                "error": {
                    "message": SECRET,
                    "status": "INVALID_ARGUMENT",
                    "details": [
                        {"@type": ERROR_INFO, "reason": "SECRET_REASON_" + SECRET, "domain": SECRET}
                    ],
                }
            }
        )
    )
    assert result["parameter_identifiers"] == ["unknown"]
    assert result["parameter_evidence"] == "none"
    assert result["reason_category"] == "unknown"
    assert result["field_violations_present"] is False
    _assert_hidden(result, SECRET, "SECRET_REASON")


def test_allowlisted_error_info_reason_becomes_a_fixed_category():
    result = inspect_provider_error(*
        _error(
            {
                "error": {
                    "message": SECRET,
                    "status": "PERMISSION_DENIED",
                    "details": [{"@type": ERROR_INFO, "reason": "API_KEY_INVALID"}],
                }
            },
            code=403,
        )
    )
    assert result["reason_category"] == "authentication"
    assert result["failure_category"] == "authentication"
    assert "API_KEY_INVALID" not in json.dumps(result)
    _assert_hidden(result, SECRET)


@pytest.mark.parametrize(
    "body",
    [
        None,
        SECRET,
        {"error": SECRET},
        {"error": {"details": SECRET, "message": 12, "status": "INVALID_ARGUMENT"}},
        {"error": {"status": "INVALID_ARGUMENT", "details": [{"@type": BAD_REQUEST, "fieldViolations": SECRET}]}},
        {"error": {"status": "NOT_A_STATUS", "details": [{"@type": "other", "field": SECRET}]}},
    ],
)
def test_missing_or_malformed_details_are_safe(body):
    result = inspect_provider_error(*_error(body))
    assert result["parameter_identifiers"] == ["unknown"]
    assert result["parameter_evidence"] == "none"
    assert result["field_violations_present"] is False
    assert result["provider_status"] in {None, "INVALID_ARGUMENT"}
    _assert_hidden(result, SECRET)


def test_provider_rejection_still_uses_the_deterministic_fallback(monkeypatch):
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
    facts = _facts()
    local = deterministic_explanation(facts)

    body = json.dumps(
        {
            "error": {
                "message": SECRET,
                "status": "INVALID_ARGUMENT",
                "details": [
                    {
                        "@type": BAD_REQUEST,
                        "fieldViolations": [{"field": "generation_config.response_schema", "description": LEAK}],
                    }
                ],
            }
        }
    ).encode()

    class _Sender:
        def __init__(self):
            self.closed = False

        def __call__(self, _request):
            return 400, body

        def close(self):
            self.closed = True

    sender = _Sender()
    result = explain(facts, transport=sender)
    assert result.explanation_source == "deterministic_fallback"
    assert result.explanation == local.explanation
    assert result.review_guidance == local.review_guidance
    assert set(result.model_dump()) == {"explanation", "review_guidance", "explanation_source"}
    _assert_hidden(result.model_dump(), SECRET, LEAK, "responseSchema", "INVALID_ARGUMENT")
    assert sender.closed is True


def test_disabled_gemini_makes_no_provider_request(monkeypatch):
    monkeypatch.setattr(settings, "gemini_enabled", False)

    def transport(_request):
        raise AssertionError("provider was called")

    result = explain(_facts(), transport=transport)
    assert result.explanation_source == "deterministic_fallback"


def test_production_package_does_not_import_development_diagnostics():
    from pathlib import Path

    root = Path(__file__).parents[1] / "app"
    for path in root.rglob("*.py"):
        text = path.read_text()
        assert "gemini_diagnostics" not in text
        assert "gemini_error_diagnostics" not in text
        assert "google.genai" not in text
        assert "google-genai" not in text
