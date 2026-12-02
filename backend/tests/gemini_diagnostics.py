"""Development-only classification of a Gemini REST error body.

The result contains fixed identifiers. Provider messages, field strings that
are not on the allowlist, headers, and response bodies are not copied.
Production application code does not import this module.

parameter_evidence distinguishes a structured field violation from a parameter
name merely mentioned in a provider message. A message mention is not proof of
the rejected field.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.security.gemini_explainer import _failure_for_status

_BAD_REQUEST = "type.googleapis.com/google.rpc.BadRequest"
_ERROR_INFO = "type.googleapis.com/google.rpc.ErrorInfo"
_FIELD_CHARACTERS = re.compile(r"^[A-Za-z0-9_.]+$")
_MESSAGE_TOKEN = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_]{0,40})(?![A-Za-z0-9_])")

# Provider field names, in either spelling, map to one fixed identifier.
_PARAMETERS = {
    "model": "model",
    "contents": "contents",
    "systeminstruction": "systemInstruction",
    "system_instruction": "systemInstruction",
    "generationconfig": "generationConfig",
    "generation_config": "generationConfig",
    "temperature": "temperature",
    "candidatecount": "candidateCount",
    "candidate_count": "candidateCount",
    "maxoutputtokens": "maxOutputTokens",
    "max_output_tokens": "maxOutputTokens",
    "responsemimetype": "responseMimeType",
    "response_mime_type": "responseMimeType",
    "responseschema": "responseSchema",
    "response_schema": "responseSchema",
    "responsejsonschema": "responseJsonSchema",
    "response_json_schema": "responseJsonSchema",
    "responseformat": "responseFormat",
    "response_format": "responseFormat",
    "thinkingconfig": "thinkingConfig",
    "thinking_config": "thinkingConfig",
    "thinkinglevel": "thinkingLevel",
    "thinking_level": "thinkingLevel",
    "thinkingbudget": "thinkingBudget",
    "thinking_budget": "thinkingBudget",
    "includethoughts": "includeThoughts",
    "include_thoughts": "includeThoughts",
    "additionalproperties": "additionalProperties",
    "additional_properties": "additionalProperties",
    "enum": "enum",
    "apiversion": "apiVersion",
    "api_version": "apiVersion",
}

# Exact ErrorInfo reason strings. The original reason is not returned.
_REASONS = {
    "API_KEY_INVALID": "authentication",
    "API_KEY_SERVICE_BLOCKED": "authentication",
    "PERMISSION_DENIED": "permission",
    "RESOURCE_EXHAUSTED": "rate_limited",
}


def inspect_provider_error(http_status: int, payload: object) -> dict[str, Any]:
    """Classify one REST error body without retaining its text."""
    encoded = json.dumps(payload).encode("utf-8") if isinstance(payload, (dict, list)) else b""
    failure = _failure_for_status(http_status, encoded) if type(http_status) is int else None
    parameters, violations_present, reason_category = _classify_details(payload)
    if violations_present:
        evidence = "field_violation"
    elif parameters != ["unknown"]:
        evidence = "message_mention"
    else:
        evidence = "none"
    return {
        "http_status": None if failure is None else failure.http_status,
        "provider_status": None if failure is None else failure.provider_status,
        "failure_category": None if failure is None else failure.code,
        "parameter_identifiers": parameters,
        "parameter_evidence": evidence,
        "reason_category": reason_category,
        "field_violations_present": violations_present,
    }


def _classify_details(details: Any) -> tuple[list[str], bool, str]:
    error = details.get("error") if isinstance(details, dict) and isinstance(details.get("error"), dict) else details
    entries = error.get("details") if isinstance(error, dict) else None
    if not isinstance(entries, list):
        return _parameters_from_message(error), False, "unknown"
    parameters: list[str] = []
    violations_present = False
    reason_category = "unknown"
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        kind = entry.get("@type")
        if kind == _BAD_REQUEST:
            found, present = _field_identifiers(entry.get("fieldViolations"))
            violations_present = violations_present or present
            parameters.extend(found)
        elif kind == _ERROR_INFO and reason_category == "unknown":
            mapped = _REASONS.get(entry.get("reason"))
            if mapped is not None:
                reason_category = mapped
    if violations_present:
        return _unique(parameters) or ["unknown"], True, "invalid_field"
    if parameters:
        return _unique(parameters), False, reason_category
    message_parameters = _parameters_from_message(error)
    return message_parameters, False, reason_category


def _field_identifiers(violations: Any) -> tuple[list[str], bool]:
    if not isinstance(violations, list):
        return [], False
    identifiers: list[str] = []
    present = False
    for violation in violations:
        if not isinstance(violation, dict):
            continue
        present = True
        identifiers.append(_parameter_name(violation.get("field")) or "unknown")
    return identifiers, present


def _parameter_name(field: Any) -> str | None:
    if not isinstance(field, str) or not field or len(field) > 120 or _FIELD_CHARACTERS.fullmatch(field) is None:
        return None
    segment = field.split(".")[-1].lower()
    return _PARAMETERS.get(segment)


def _parameters_from_message(error: Any) -> list[str]:
    message = error.get("message") if isinstance(error, dict) else None
    if not isinstance(message, str) or not message or len(message) > 500:
        return ["unknown"]
    found = [
        _PARAMETERS[match.group(1).lower()]
        for match in _MESSAGE_TOKEN.finditer(message)
        if match.group(1).lower() in _PARAMETERS
    ]
    return _unique(found) or ["unknown"]


def _unique(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        if value not in result:
            result.append(value)
    return result
