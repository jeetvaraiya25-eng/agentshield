"""Unit tests for the deterministic policy engine."""

from dataclasses import dataclass

from app.schemas.actions import Decision
from app.security.policy_engine import evaluate


@dataclass
class Rule:
    id: str
    effect: str
    tool: str | None = None
    action: str | None = None
    priority: int = 100
    enabled: bool = True
    agent_id: str = "agent-1"


def decide(policies, tool="email", action="send", agent_id="agent-1"):
    return evaluate(agent_id, tool, action, policies)


def test_exact_allow_match():
    result = decide([Rule("allow-send", "ALLOW", "email", "send")])
    assert result.decision is Decision.ALLOW
    assert result.matched_policy_id == "allow-send"


def test_exact_block_match():
    result = decide([Rule("block-send", "BLOCK", "email", "send")])
    assert result.decision is Decision.BLOCK
    assert result.matched_policy_id == "block-send"


def test_require_approval_match():
    result = decide([Rule("hold-send", "REQUIRE_APPROVAL", "email", "send")])
    assert result.decision is Decision.REQUIRE_APPROVAL
    assert result.matched_policy_id == "hold-send"


def test_disabled_policy_is_ignored():
    result = decide(
        [
            Rule("disabled-block", "BLOCK", "email", "send", priority=1, enabled=False),
            Rule("enabled-allow", "ALLOW", "email", "send", priority=5, enabled=True),
        ]
    )
    assert result.decision is Decision.ALLOW
    assert result.matched_policy_id == "enabled-allow"


def test_wildcard_tool_matches_any_tool():
    result = decide(
        [Rule("any-read", "ALLOW", "*", "read")],
        tool="filesystem",
        action="read",
    )
    assert result.decision is Decision.ALLOW
    assert result.matched_policy_id == "any-read"


def test_missing_tool_matches_any_tool():
    result = decide(
        [Rule("missing-tool", "ALLOW", None, "read")],
        tool="database",
        action="read",
    )
    assert result.decision is Decision.ALLOW


def test_wildcard_action_matches_any_action():
    result = decide(
        [Rule("any-email", "REQUIRE_APPROVAL", "email", None)],
        tool="email",
        action="forward",
    )
    assert result.decision is Decision.REQUIRE_APPROVAL
    assert result.matched_policy_id == "any-email"


def test_case_insensitive_matching():
    result = decide(
        [Rule("mixed-case", "BLOCK", "Email", "Send")],
        tool="EMAIL",
        action="send",
    )
    assert result.decision is Decision.BLOCK
    assert result.matched_policy_id == "mixed-case"


def test_lower_priority_number_wins():
    result = decide(
        [
            Rule("later-block", "BLOCK", "email", "send", priority=20),
            Rule("earlier-allow", "ALLOW", "email", "send", priority=5),
        ]
    )
    assert result.decision is Decision.ALLOW
    assert result.matched_policy_id == "earlier-allow"


def test_same_priority_uses_most_restrictive_effect():
    result = decide(
        [
            Rule("allow-same", "ALLOW", "email", "send", priority=10),
            Rule("approval-same", "REQUIRE_APPROVAL", "email", "send", priority=10),
            Rule("block-same", "BLOCK", "email", "send", priority=10),
        ]
    )
    assert result.decision is Decision.BLOCK
    assert result.matched_policy_id == "block-same"


def test_no_matching_policy_blocks():
    result = decide([Rule("files-only", "ALLOW", "filesystem", "read")])
    assert result.decision is Decision.BLOCK
    assert result.matched_policy_id is None
    assert "blocked" in result.reason


def test_multiple_policies_have_one_stable_winner():
    policies = [
        Rule("wide-allow", "ALLOW", "*", "*", priority=3),
        Rule("email-hold", "REQUIRE_APPROVAL", "email", "*", priority=2),
        Rule("send-block", "BLOCK", "email", "send", priority=2),
        Rule("other-block", "BLOCK", "payments", "transfer", priority=1),
    ]
    first = decide(policies)
    second = decide(policies)
    assert first == second
    assert first.decision is Decision.BLOCK
    assert first.matched_policy_id == "send-block"
