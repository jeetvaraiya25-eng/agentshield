"""Optional Gemini explanation adapter.

The security workflow does not import this module. A provider failure selects
the local sentences and does not change stored records. This module does not
retry a request.

The provider may return one statement code. The displayed sentence for that
code is fixed in this file. Review guidance is always the local sentence.
Limits are per process and are checked only after the caller has decided the
provider can be used.
"""

import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from re import compile as _compile

from app.config import GeminiRuntime, settings
from app.schemas.explanations import ExplanationResult, ProviderDraft
from app.security.explanation_facts import ExplanationFacts, is_consistent
from app.security.explanation_fallback import deterministic_explanation
from app.security.explanation_limits import gate

SYSTEM_INSTRUCTION = (
    "You classify one AgentShield security record. The user message is a JSON object of stored tokens. "
    "Choose the single statement code that matches those tokens exactly. "
    "A decision is not proof that a tool ran. Approval is not execution. "
    "An execution status describes a simulator inside AgentShield, not an external email, "
    "file deletion, payment, or customer database query. "
    "Do not add a policy name, threshold, path, person, link, or instruction. "
    "Return only the statement field."
)

STATEMENT_TEXT = {
    "allow_not_started": (
        "Supplementary note: ALLOW is only stored permission. This record does not show a completed tool call."
    ),
    "block_not_started": (
        "Supplementary note: BLOCK means the action cannot proceed. Execution has not started."
    ),
    "approval_pending_open": (
        "Supplementary note: the human approval is still pending. Pending is not authorization to execute."
    ),
    "approval_pending_closed": (
        "Supplementary note: the pending approval window has closed. The closed window is not authorization."
    ),
    "approval_open_not_started": (
        "Supplementary note: a person approved the request and the execution window is open. The tool has not run."
    ),
    "approval_closed_not_started": (
        "Supplementary note: the approval window has closed. The closed window does not authorize a run."
    ),
    "approval_rejected": "Supplementary note: a person rejected the request. Execution has not started.",
    "execution_in_progress": (
        "Supplementary note: execution is claimed and still in progress. The outcome is not known."
    ),
    "execution_unknown": (
        "Supplementary note: the execution outcome is unknown. Do not retry automatically."
    ),
    "execution_failed": (
        "Supplementary note: the simulator reported failure. That is not a successful execution."
    ),
    "execution_prevented": (
        "Supplementary note: execution was prevented. The stored decision is not current authorization."
    ),
    "simulator_succeeded": (
        "Supplementary note: the simulator reported success inside AgentShield. "
        "That is not an external email, file deletion, payment, or customer database query."
    ),
    "simulator_succeeded_window_closed": (
        "Supplementary note: the simulator reported success inside AgentShield. "
        "The closed approval window does not authorize another run."
    ),
}

_PROVIDER_CODES = frozenset(
    {
        "disabled",
        "missing_api_key",
        "missing_model",
        "invalid_configuration",
        "authentication",
        "rate_limited",
        "timeout",
        "network",
        "server",
        "empty",
        "malformed",
        "invalid_output",
        "rejected",
    }
)
# Canonical provider status names only. Any other text, including a message, is dropped.
_CANONICAL_PROVIDER_STATUSES = frozenset(
    {
        "INVALID_ARGUMENT",
        "FAILED_PRECONDITION",
        "PERMISSION_DENIED",
        "NOT_FOUND",
        "RESOURCE_EXHAUSTED",
        "UNAVAILABLE",
        "INTERNAL",
        "UNKNOWN",
    }
)

# Direct service calls that do not come from a human session share this id.
DIRECT_USER = "00000000-0000-4000-8000-000000000001"
_HOST = "generativelanguage.googleapis.com"
_MAX_RESPONSE_BYTES = 65536
_MODEL_RE = _compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
Transport = Callable[[urllib.request.Request], tuple[int, bytes]]


# Fixed internal reasons for response validation. They are not public API fields.
_REASON_CODES = frozenset(
    {
        "invalid_utf8",
        "malformed_response_json",
        "unexpected_response_type",
        "response_too_large",
        "blocked_prompt",
        "missing_candidates",
        "unexpected_candidate_count",
        "invalid_candidate",
        "missing_finish_reason",
        "unexpected_finish_reason",
        "missing_content",
        "missing_parts",
        "invalid_part",
        "unexpected_non_text_part",
        "unexpected_part_metadata",
        "thought_only_response",
        "multiple_text_parts",
        "missing_candidate_text",
        "empty_candidate_text",
        "malformed_statement_json",
        "invalid_statement_schema",
        "incompatible_statement",
    }
)


class ProviderFailure(Exception):
    """An expected provider problem.

    The exception text is the fixed local code. http_status is a numeric HTTP
    code when the response supplied one. provider_status is an allowlisted
    canonical name when the response supplied one. reason is a fixed internal
    validation code when one applies. Messages, headers, and response bodies
    are not stored. These fields are not part of the public API.
    """

    def __init__(
        self,
        code: str,
        *,
        http_status: int | None = None,
        provider_status: str | None = None,
        reason: str | None = None,
    ):
        if code not in _PROVIDER_CODES:
            raise ValueError("Unknown provider failure code.")
        if reason is not None and reason not in _REASON_CODES:
            raise ValueError("Unknown provider failure reason.")
        self.code = code
        self.http_status = http_status if type(http_status) is int and 100 <= http_status <= 599 else None
        self.provider_status = (
            provider_status if isinstance(provider_status, str) and provider_status in _CANONICAL_PROVIDER_STATUSES else None
        )
        self.reason = reason
        super().__init__(code)

    def __repr__(self) -> str:
        return f"ProviderFailure({self.code})"


def select_explanation(
    facts: ExplanationFacts,
    *,
    user_key: str = DIRECT_USER,
    transport: Transport | None = None,
) -> ExplanationResult:
    """Choose the response. Review guidance is always the local sentence.

    Inconsistent facts, a disabled provider, and an unavailable limit do not
    contact Gemini and do not consume an attempt. An accepted result keeps the
    local summary and appends the one fixed sentence for the selected code.
    """
    local = deterministic_explanation(facts)
    fallback = ExplanationResult(
        explanation=local.explanation,
        review_guidance=local.review_guidance,
        explanation_source="deterministic_fallback",
    )
    if not is_consistent(facts):
        return fallback
    runtime, _reason = settings.gemini_runtime()
    if runtime is None:
        return fallback
    reservation = gate.begin(
        user_key,
        concurrency=runtime.max_concurrent_requests,
        user_limit=runtime.user_requests_per_minute,
        global_limit=runtime.global_requests_per_minute,
        max_users=runtime.max_tracked_users,
    )
    if reservation != "ready":
        return fallback
    try:
        try:
            draft = request_explanation(facts, transport=transport)
            sentence = _compatible_sentence(draft.statement, facts)
        except ProviderFailure:
            return fallback
        return ExplanationResult(
            explanation=f"{local.explanation}\n\n{sentence}",
            review_guidance=local.review_guidance,
            explanation_source="gemini",
        )
    finally:
        gate.release()


def explain(
    facts: ExplanationFacts,
    *,
    user_key: str = DIRECT_USER,
    transport: Transport | None = None,
) -> ExplanationResult:
    """Return the public explanation. Guidance is the local sentence either way."""
    return select_explanation(facts, user_key=user_key, transport=transport)


def request_explanation(facts: ExplanationFacts, *, transport: Transport | None = None):
    """Call the provider once. Configuration and response problems raise ProviderFailure."""
    runtime, reason = settings.gemini_runtime()
    if runtime is None:
        raise ProviderFailure(reason)
    if not _model_is_safe(runtime.model):
        raise ProviderFailure("invalid_configuration")
    request = _http_request(runtime, provider_request_body(facts, runtime.max_output_tokens))
    if runtime.api_key and runtime.api_key in request.full_url:
        raise ProviderFailure("invalid_configuration")
    try:
        status, payload = _exchange(request, runtime.timeout_milliseconds / 1000, transport)
    except ProviderFailure:
        raise
    except Exception as exc:
        failure = _transport_failure(exc)
        if failure is None:
            raise
        raise failure from None
    if status != 200:
        raise _failure_for_status(status, payload)
    text = _candidate_text(payload, http_status=status)
    return _draft_from_text(text, http_status=status)


def provider_request_body(facts: ExplanationFacts, max_output_tokens: int) -> dict:
    """Build the verified generateContent JSON body.

    The schema is provider guidance. The response is still parsed locally with
    ProviderDraft, which keeps extra=forbid.
    """
    from typing import get_args

    from app.schemas.explanations import StatementCode

    codes = list(get_args(StatementCode))
    return {
        "contents": [
            {
                "parts": [
                    {
                        "text": json.dumps(
                            facts.provider_payload(),
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                    }
                ]
            }
        ],
        "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": max_output_tokens,
            "candidateCount": 1,
            "thinkingConfig": {"thinkingLevel": "MINIMAL", "includeThoughts": False},
            "responseFormat": {
                "text": {
                    "mimeType": "APPLICATION_JSON",
                    "schema": {
                        "type": "object",
                        "properties": {"statement": {"type": "string", "enum": codes}},
                        "required": ["statement"],
                    },
                }
            },
        },
    }


def _compatible_sentence(code: str, facts: ExplanationFacts) -> str:
    """Return the fixed sentence, or raise when the code does not match the facts."""
    sentence = compatible_statement(code, facts)
    if sentence is None:
        raise ProviderFailure("invalid_output", http_status=200, reason="incompatible_statement")
    return sentence


def compatible_statement(code: str, facts: ExplanationFacts) -> str | None:
    """Return the fixed sentence for the one code that matches these facts.

    Any other code is rejected. This does not interpret free prose.
    """
    if code != _required_statement(facts):
        return None
    return STATEMENT_TEXT.get(code)


def _required_statement(facts: ExplanationFacts) -> str | None:
    if not is_consistent(facts):
        return None
    execution = facts.execution_status
    if execution == "executing":
        return "execution_in_progress"
    if execution == "unknown":
        return "execution_unknown"
    if execution == "failed":
        return "execution_failed"
    if execution == "prevented":
        return "execution_prevented"
    if execution == "succeeded":
        if facts.approval_effectively_expired == "true":
            return "simulator_succeeded_window_closed"
        return "simulator_succeeded"
    if facts.decision == "ALLOW":
        return "allow_not_started"
    if facts.decision == "BLOCK":
        return "block_not_started"
    if facts.approval_status == "pending" and facts.approval_effectively_expired == "false":
        return "approval_pending_open"
    if facts.approval_status == "pending" and facts.approval_effectively_expired == "true":
        return "approval_pending_closed"
    if facts.approval_status == "approved" and facts.approval_effectively_expired == "false":
        return "approval_open_not_started"
    if facts.approval_status == "approved" and facts.approval_effectively_expired == "true":
        return "approval_closed_not_started"
    if facts.approval_status == "rejected":
        return "approval_rejected"
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect. The provider endpoint does not use one."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


def _model_is_safe(model: object) -> bool:
    if not isinstance(model, str) or _MODEL_RE.fullmatch(model) is None or ".." in model:
        return False
    return model == urllib.parse.quote(model, safe="-._")


def _http_request(runtime: GeminiRuntime, body: dict) -> urllib.request.Request:
    if not _model_is_safe(runtime.model):
        raise ProviderFailure("invalid_configuration")
    url = f"https://{_HOST}/v1beta/models/{runtime.model}:generateContent"
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != _HOST
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
    ):
        raise ProviderFailure("invalid_configuration")
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    return urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": runtime.api_key},
    )


def _opener() -> urllib.request.OpenerDirector:
    """Build one opener for the fixed Gemini host.

    An empty ProxyHandler suppresses the default handler, which would read
    proxy environment variables. urllib does not install that empty handler
    because it defines no protocol methods, so the resulting opener has no
    proxy handler at all.
    """
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
        _NoRedirect(),
    )


def _exchange(
    request: urllib.request.Request,
    timeout_seconds: float,
    transport: Transport | None,
) -> tuple[int, bytes]:
    """Make one HTTPS attempt.

    timeout_seconds is the socket timeout passed to urlopen. It bounds each
    blocking connect or read, not a wall clock around request construction,
    JSON parsing, or the surrounding explanation call.
    """
    if transport is not None:
        try:
            status, body = transport(request)
        finally:
            close = getattr(transport, "close", None)
            if callable(close):
                close()
        if type(status) is not int or not isinstance(body, (bytes, bytearray)):
            raise TypeError("Transport returned an invalid response.")
        payload = bytes(body)
        if len(payload) > _MAX_RESPONSE_BYTES:
            raise ProviderFailure("rejected", http_status=status, reason="response_too_large")
        return status, payload
    response = None
    try:
        try:
            response = _opener().open(request, timeout=timeout_seconds)
        except urllib.error.HTTPError as exc:
            response = exc
        status = getattr(response, "status", None)
        if type(status) is not int:
            status = getattr(response, "code", None)
        try:
            payload = _read_capped(response)
        except ProviderFailure as exc:
            raise ProviderFailure(exc.code, http_status=status, reason=exc.reason) from None
        if type(status) is not int:
            raise ProviderFailure("rejected", reason="unexpected_response_type")
        return status, payload
    finally:
        if response is not None:
            response.close()


def _read_capped(response: object) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(4096)
        if not chunk:
            break
        if not isinstance(chunk, bytes):
            raise ProviderFailure("rejected", reason="unexpected_response_type")
        total += len(chunk)
        if total > _MAX_RESPONSE_BYTES:
            raise ProviderFailure("rejected", reason="response_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


def _failure_for_status(status: int, body: bytes) -> ProviderFailure:
    http_status = status if type(status) is int and 100 <= status <= 599 else None
    provider_status = _provider_status(body)
    if status in {401, 403}:
        code = "authentication"
    elif status == 429:
        code = "rate_limited"
    elif status in {408, 504}:
        code = "timeout"
    elif type(status) is int and 500 <= status <= 599:
        code = "server"
    else:
        code = "rejected"
    return ProviderFailure(code, http_status=http_status, provider_status=provider_status)


def _provider_status(body: bytes) -> str | None:
    """Read only an allowlisted error.status. The message is discarded."""
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError, ValueError):
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    status = error.get("status") if isinstance(error, dict) else None
    if isinstance(status, str) and status in _CANONICAL_PROVIDER_STATUSES:
        return status
    return None


def _output_failure(category: str, reason: str, http_status: int) -> ProviderFailure:
    return ProviderFailure(category, http_status=http_status, reason=reason)


# Documented non-text part payloads. Any other extra key is unsupported metadata.
_NON_TEXT_PART_FIELDS = frozenset(
    {
        "inlineData",
        "functionCall",
        "functionResponse",
        "fileData",
        "executableCode",
        "codeExecutionResult",
    }
)


def _candidate_text(body: bytes, *, http_status: int) -> str:
    """Return the one ordinary text part. Thought text is never the answer.

    An ordinary part may contain string text, optional thought set to false,
    and an optional string thoughtSignature. The signature is opaque metadata
    and is ignored. Every other extra field still fails.
    """
    try:
        payload = json.loads(body.decode("utf-8"))
    except UnicodeError:
        raise _output_failure("malformed", "invalid_utf8", http_status) from None
    except (json.JSONDecodeError, ValueError):
        raise _output_failure("malformed", "malformed_response_json", http_status) from None
    if not isinstance(payload, dict):
        raise _output_failure("malformed", "unexpected_response_type", http_status)
    feedback = payload.get("promptFeedback")
    if isinstance(feedback, dict):
        block = feedback.get("blockReason")
        if isinstance(block, str) and block not in {"", "BLOCK_REASON_UNSPECIFIED"}:
            raise _output_failure("invalid_output", "blocked_prompt", http_status)
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or len(candidates) == 0:
        raise _output_failure("invalid_output", "missing_candidates", http_status)
    if len(candidates) != 1:
        raise _output_failure("invalid_output", "unexpected_candidate_count", http_status)
    if not isinstance(candidates[0], dict):
        raise _output_failure("invalid_output", "invalid_candidate", http_status)
    candidate = candidates[0]
    finish = candidate.get("finishReason")
    if finish is None:
        raise _output_failure("invalid_output", "missing_finish_reason", http_status)
    if finish != "STOP":
        raise _output_failure("invalid_output", "unexpected_finish_reason", http_status)
    content = candidate.get("content")
    if not isinstance(content, dict):
        raise _output_failure("invalid_output", "missing_content", http_status)
    parts = content.get("parts")
    if not isinstance(parts, list) or len(parts) == 0:
        raise _output_failure("invalid_output", "missing_parts", http_status)
    texts: list[str] = []
    saw_thought = False
    for part in parts:
        if not isinstance(part, dict):
            raise _output_failure("invalid_output", "invalid_part", http_status)
        thought = part.get("thought")
        if thought is True:
            saw_thought = True
            continue
        if "thought" in part and thought is not False:
            raise _output_failure("invalid_output", "invalid_part", http_status)
        extra = set(part) - {"text", "thought", "thoughtSignature"}
        if extra & _NON_TEXT_PART_FIELDS:
            raise _output_failure("invalid_output", "unexpected_non_text_part", http_status)
        if extra:
            raise _output_failure("invalid_output", "unexpected_part_metadata", http_status)
        if "thoughtSignature" in part and not isinstance(part.get("thoughtSignature"), str):
            raise _output_failure("invalid_output", "unexpected_part_metadata", http_status)
        text = part.get("text")
        if not isinstance(text, str):
            raise _output_failure("invalid_output", "missing_candidate_text", http_status)
        texts.append(text)
    if len(texts) > 1:
        raise _output_failure("invalid_output", "multiple_text_parts", http_status)
    if len(texts) == 0:
        reason = "thought_only_response" if saw_thought else "missing_candidate_text"
        raise _output_failure("invalid_output", reason, http_status)
    return texts[0]


def _draft_from_text(raw: str, *, http_status: int) -> ProviderDraft:
    """Apply the existing statement checks and attach a fixed reason on failure."""
    from pydantic import ValidationError

    from app.schemas.explanations import _CONTROL

    if raw.strip() == "":
        raise _output_failure("empty", "empty_candidate_text", http_status)
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise _output_failure("malformed", "malformed_statement_json", http_status) from None
    if not isinstance(body, dict):
        raise _output_failure("malformed", "malformed_statement_json", http_status)
    statement = body.get("statement")
    if isinstance(statement, str) and (statement != statement.strip(" \t\r\n") or _CONTROL.search(statement)):
        raise _output_failure("invalid_output", "invalid_statement_schema", http_status)
    try:
        return ProviderDraft.model_validate(body)
    except ValidationError:
        raise _output_failure("invalid_output", "invalid_statement_schema", http_status) from None


def _transport_failure(exc: Exception) -> ProviderFailure | None:
    """Map a documented transport error. Other exceptions stay errors."""
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return ProviderFailure("timeout")
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return ProviderFailure("timeout")
        return ProviderFailure("network")
    if isinstance(exc, (ConnectionError, ssl.SSLError)):
        return ProviderFailure("network")
    return None
