"""Development-only structural summary of a Gemini generateContent response.

The result uses fixed categories and bounded counts. It does not copy response
text, thought text, thought signatures, provider messages, or arbitrary keys.
Production application code does not import this module.
"""

from __future__ import annotations

import json

from pydantic import ValidationError

from app.schemas.explanations import ProviderDraft
from app.security.explanation_facts import ExplanationFacts
from app.security.gemini_explainer import compatible_statement

_FINISH_REASONS = frozenset(
    {
        "FINISH_REASON_UNSPECIFIED",
        "STOP",
        "MAX_TOKENS",
        "SAFETY",
        "RECITATION",
        "LANGUAGE",
        "OTHER",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "MALFORMED_FUNCTION_CALL",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "IMAGE_OTHER",
        "NO_IMAGE",
        "IMAGE_RECITATION",
        "UNEXPECTED_TOOL_CALL",
        "TOO_MANY_TOOL_CALLS",
        "MISSING_THOUGHT_SIGNATURE",
        "MALFORMED_RESPONSE",
        "ESCALATION",
        "PUP_LIMITED_DISABLED",
        "CONTINUATION",
    }
)
_TEXT_KEYS = frozenset({"text", "thought", "thoughtSignature"})
_COUNT_LIMIT = 32
_TEXT_LIMIT = 4000


def inspect_response_shape(payload: object, *, facts: ExplanationFacts | None = None) -> dict[str, object]:
    """Summarize one response body without retaining its content."""
    decoded = _decode(payload)
    result = {
        "top_level": decoded[0],
        "candidate_count": "absent",
        "prompt_blocked": "absent",
        "finish_reason": "absent",
        "part_count": 0,
        "text_part_count": 0,
        "thought_part_count": 0,
        "non_text_part": False,
        "thought_signature_present": False,
        "candidate_text_present": False,
        "candidate_text_json": "absent",
        "provider_draft": "not_applicable",
        "statement_match": "not_applicable",
    }
    body = decoded[1]
    if not isinstance(body, dict):
        return result
    result["prompt_blocked"] = _prompt_blocked(body.get("promptFeedback"))
    candidates = body.get("candidates")
    if not isinstance(candidates, list):
        return result
    result["candidate_count"] = min(len(candidates), _COUNT_LIMIT)
    if len(candidates) != 1 or not isinstance(candidates[0], dict):
        return result
    finish = candidates[0].get("finishReason")
    if isinstance(finish, str):
        result["finish_reason"] = finish if finish in _FINISH_REASONS else "unexpected"
    content = candidates[0].get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return result
    texts: list[str] = []
    inspected = 0
    for part in parts:
        if inspected >= _COUNT_LIMIT:
            break
        inspected += 1
        if not isinstance(part, dict):
            result["non_text_part"] = True
            continue
        if "thoughtSignature" in part:
            result["thought_signature_present"] = True
        if set(part) - _TEXT_KEYS:
            result["non_text_part"] = True
        if part.get("thought") is True:
            result["thought_part_count"] += 1
            continue
        if isinstance(part.get("text"), str):
            result["text_part_count"] += 1
            texts.append(part["text"])
    result["part_count"] = inspected
    if texts:
        result["candidate_text_present"] = True
        _classify_text(result, texts, facts)
    return result


def _decode(payload: object) -> tuple[str, object]:
    if isinstance(payload, (bytes, bytearray)):
        try:
            payload = bytes(payload).decode("utf-8")
        except UnicodeError:
            return "unreadable", None
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return "unreadable", None
    if isinstance(payload, dict):
        return "object", payload
    if isinstance(payload, list):
        return "array", None
    return "other", None


def _prompt_blocked(feedback: object) -> str:
    if not isinstance(feedback, dict) or "blockReason" not in feedback:
        return "absent"
    reason = feedback.get("blockReason")
    if isinstance(reason, str) and reason not in {"", "BLOCK_REASON_UNSPECIFIED"}:
        return "true"
    return "false"


def _classify_text(result: dict[str, object], texts: list[str], facts: ExplanationFacts | None) -> None:
    if sum(len(text) for text in texts) > _TEXT_LIMIT:
        result["candidate_text_json"] = "too_large"
        return
    try:
        body = json.loads("".join(texts))
    except json.JSONDecodeError:
        result["candidate_text_json"] = "unreadable"
        return
    result["candidate_text_json"] = "object" if isinstance(body, dict) else "other"
    if not isinstance(body, dict):
        return
    try:
        draft = ProviderDraft.model_validate(body)
    except ValidationError:
        result["provider_draft"] = "rejected"
        return
    result["provider_draft"] = "accepted"
    if facts is None:
        return
    result["statement_match"] = "match" if compatible_statement(draft.statement, facts) is not None else "mismatch"
