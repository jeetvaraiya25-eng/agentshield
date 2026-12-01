"""Canonical hash of a stored action request.

The hash is not a secret. It binds execution to the payload that was stored.
"""

import hashlib
import hmac
import json
from uuid import UUID


def canonical_request_hash(
    agent_id: UUID | str,
    tool: str,
    action: str,
    resource: str | None,
    arguments: dict | None,
) -> str:
    """Return the SHA-256 hex digest of the stored action identity and payload."""
    document = {
        "action": action,
        "agent_id": str(agent_id),
        "arguments": arguments or {},
        "resource": resource,
        "tool": tool,
    }
    encoded = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def matching_request_hash(
    agent_id: UUID | str,
    tool: str,
    action: str,
    resource: str | None,
    arguments: dict | None,
    stored: str | None,
) -> str | None:
    """Return the stored hash when it matches the canonical payload, otherwise None."""
    if not stored:
        return None
    expected = canonical_request_hash(agent_id, tool, action, resource, arguments)
    if len(stored) != len(expected):
        return None
    if not hmac.compare_digest(stored, expected):
        return None
    return stored


def hashes_match(left: str | None, right: str | None) -> bool:
    """Compare two hashes without treating a missing value as a match."""
    if not left or not right or len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)
