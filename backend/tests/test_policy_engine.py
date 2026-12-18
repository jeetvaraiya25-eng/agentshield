"""Unit tests for the deterministic policy engine."""

from dataclasses import dataclass, field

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
    semantics_version: int = 1
    conditions: list = field(default_factory=list)


def decide(policies, tool="email", action="send", agent_id="agent-1", arguments=None):
    return evaluate(agent_id, tool, action, policies, arguments)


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


def _conditional(name, effect, tool, action, conditions, priority=100):
    return Rule(name, effect, tool, action, priority=priority, semantics_version=2, conditions=conditions)


def test_legacy_priority_is_unchanged_when_no_condition_matches():
    result = decide(
        [
            Rule("broad-allow", "ALLOW", "payments", "charge", priority=1),
            _conditional("cap", "BLOCK", "payments", "charge", [{"field": "amount", "operator": "gt", "value": 100}]),
        ],
        tool="payments",
        action="charge",
        arguments={"amount": 40, "currency": "USD"},
    )
    assert result.decision is Decision.ALLOW
    assert result.reason_code == "legacy_match"


def test_matching_block_overrides_a_broader_allow():
    result = decide(
        [
            Rule("broad-allow", "ALLOW", "payments", "charge", priority=1),
            _conditional("cap", "BLOCK", "payments", "charge", [{"field": "amount", "operator": "gt", "value": 100}]),
        ],
        tool="payments",
        action="charge",
        arguments={"amount": 101, "currency": "USD"},
    )
    assert result.decision is Decision.BLOCK
    assert result.matched_policy_id == "cap"
    assert result.reason_code == "restrictive_precedence"


def test_amount_boundary_and_bad_numbers():
    cap = _conditional("cap", "BLOCK", "payments", "charge", [{"field": "amount", "operator": "gt", "value": 100}])
    allow = _conditional("small", "ALLOW", "payments", "charge", [{"field": "amount", "operator": "lte", "value": 100}])
    assert decide([allow], tool="payments", action="charge", arguments={"amount": 100, "currency": "USD"}).decision is Decision.ALLOW
    assert decide([cap], tool="payments", action="charge", arguments={"amount": 100, "currency": "USD"}).decision is Decision.BLOCK
    assert decide([cap], tool="payments", action="charge", arguments={"amount": 101, "currency": "USD"}).decision is Decision.BLOCK
    for amount in (True, 1.5, "100", None):
        result = decide([allow], tool="payments", action="charge", arguments={"amount": amount, "currency": "USD"})
        assert result.decision is Decision.BLOCK
        assert result.reason_code == "argument_rejected"


def test_email_domain_boundaries():
    rule = _conditional(
        "domain",
        "ALLOW",
        "email",
        "send",
        [{"field": "to", "operator": "email_domain", "value": {"domain": "example.com", "include_subdomains": False}}],
    )
    mail = {"subject": "Hello", "body": "Note"}
    assert decide([rule], arguments={**mail, "to": "Person@example.com"}).decision is Decision.ALLOW
    assert decide([rule], arguments={**mail, "to": "person@evil-example.com"}).decision is Decision.BLOCK
    assert decide([rule], arguments={**mail, "to": "person@example.com.evil"}).decision is Decision.BLOCK
    assert decide([rule], arguments={**mail, "to": "person@sub.example.com"}).decision is Decision.BLOCK
    nested = _conditional(
        "sub",
        "ALLOW",
        "email",
        "send",
        [{"field": "to", "operator": "email_domain", "value": {"domain": "example.com", "include_subdomains": True}}],
    )
    assert decide([nested], arguments={**mail, "to": "person@sub.example.com"}).decision is Decision.ALLOW
    exact = _conditional("one", "ALLOW", "email", "send", [{"field": "to", "operator": "eq", "value": "Person@example.com"}])
    assert decide([exact], arguments={**mail, "to": "person@example.com"}).decision is Decision.BLOCK
    assert decide([exact], arguments={**mail, "to": "Person@example.com"}).decision is Decision.ALLOW


def test_path_boundaries():
    protected = _conditional(
        "secrets",
        "BLOCK",
        "files",
        "delete",
        [{"field": "path", "operator": "path_prefix", "value": "secrets"}],
    )
    allowed = _conditional(
        "reports",
        "ALLOW",
        "files",
        "delete",
        [{"field": "path", "operator": "path_prefix", "value": "reports"}],
    )
    assert decide([allowed], tool="files", action="delete", arguments={"path": "reports/q1.csv"}).decision is Decision.ALLOW
    assert decide([allowed], tool="files", action="delete", arguments={"path": "reports-secret"}).decision is Decision.BLOCK
    assert decide([protected], tool="files", action="delete", arguments={"path": "reports/../secrets/keys.txt"}).decision is Decision.BLOCK
    for path in ("../secrets/keys.txt", "/etc/passwd", "reports\\keys.txt", "reports/%2e%2e/secrets", "a\x00b"):
        result = decide([allowed], tool="files", action="delete", arguments={"path": path})
        assert result.decision is Decision.BLOCK, path


def test_database_limits_and_invalid_policy_fails_closed():
    table = _conditional("customers", "ALLOW", "database", "read", [{"field": "table", "operator": "eq", "value": "customers"}])
    limit = _conditional("two", "BLOCK", "database", "read", [{"field": "limit", "operator": "gt", "value": 2}])
    assert decide([table], tool="database", action="read", arguments={"table": "customers", "limit": 1}).decision is Decision.ALLOW
    assert decide([table], tool="database", action="read", arguments={"table": "orders", "limit": 1}).decision is Decision.BLOCK
    assert decide([limit], tool="database", action="read", arguments={"table": "customers", "limit": 2}).decision is Decision.BLOCK
    assert decide([limit], tool="database", action="read", arguments={"table": "customers", "limit": 3}).decision is Decision.BLOCK
    broken = Rule("broken", "ALLOW", "database", "read", semantics_version=2, conditions=[{"field": "nope"}])
    result = decide([broken, Rule("wide", "ALLOW", "database", "read", priority=1)], tool="database", action="read", arguments={"table": "customers", "limit": 1})
    assert result.decision is Decision.BLOCK
    assert result.reason_code == "invalid_policy"


def test_decision_matrix_keeps_legacy_results_and_fails_closed():
    """Each row is an authorization case. A nonmatching conditional ALLOW is not a restriction."""
    payment = {"amount": 40, "currency": "USD"}
    over = {"amount": 150, "currency": "USD"}
    cap = _conditional("cap", "ALLOW", "payments", "charge", [{"field": "amount", "operator": "lte", "value": 100}])
    ceiling = _conditional("ceiling", "BLOCK", "payments", "charge", [{"field": "amount", "operator": "gt", "value": 100}])
    hold = _conditional("hold", "REQUIRE_APPROVAL", "payments", "charge", [{"field": "amount", "operator": "gt", "value": 100}])
    legacy_allow = Rule("legacy-allow", "ALLOW", "payments", "charge", priority=1)
    legacy_block = Rule("legacy-block", "BLOCK", "payments", "charge", priority=1)
    legacy_hold = Rule("legacy-hold", "REQUIRE_APPROVAL", "payments", "charge", priority=1)
    mail = {"subject": "Hello", "body": "Note", "to": "Person@example.com"}

    matching_allow = decide([cap], tool="payments", action="charge", arguments=payment)
    assert matching_allow.decision is Decision.ALLOW
    assert matching_allow.reason_code == "conditional_match"
    assert matching_allow.matched_policy_id == "cap"

    unmatched_allow = decide([cap], tool="payments", action="charge", arguments=over)
    assert unmatched_allow.decision is Decision.BLOCK
    assert unmatched_allow.reason_code == "no_match"
    assert unmatched_allow.matched_policy_id is None

    restricted = decide([legacy_allow, ceiling], tool="payments", action="charge", arguments=over)
    assert restricted.decision is Decision.BLOCK
    assert restricted.reason_code == "restrictive_precedence"
    assert restricted.matched_policy_id == "ceiling"

    not_a_restriction = decide([legacy_allow, cap], tool="payments", action="charge", arguments=over)
    assert not_a_restriction.decision is Decision.ALLOW
    assert not_a_restriction.reason_code == "legacy_match"
    assert not_a_restriction.matched_policy_id == "legacy-allow"

    explicit_block = decide([legacy_block, cap], tool="payments", action="charge", arguments=payment)
    assert explicit_block.decision is Decision.BLOCK
    assert explicit_block.reason_code == "legacy_match"
    assert explicit_block.matched_policy_id == "legacy-block"

    approval_holds = decide([legacy_hold, cap], tool="payments", action="charge", arguments=payment)
    assert approval_holds.decision is Decision.REQUIRE_APPROVAL
    assert approval_holds.reason_code == "legacy_match"

    stricter_condition = decide([hold, ceiling], tool="payments", action="charge", arguments=over)
    assert stricter_condition.decision is Decision.BLOCK
    assert stricter_condition.reason_code == "conditional_match"
    assert stricter_condition.matched_policy_id == "ceiling"

    overlap = decide(
        [
            _conditional("wide", "ALLOW", "payments", "charge", [{"field": "amount", "operator": "lte", "value": 1000}], priority=1),
            ceiling,
        ],
        tool="payments",
        action="charge",
        arguments=over,
    )
    assert overlap.decision is Decision.BLOCK
    assert overlap.matched_policy_id == "ceiling"
    assert overlap.reason_code == "conditional_match"

    disabled = decide(
        [legacy_allow, Rule("off", "BLOCK", "payments", "charge", priority=1, enabled=False, semantics_version=2, conditions=[{"field": "amount", "operator": "gt", "value": 1}])],
        tool="payments",
        action="charge",
        arguments=over,
    )
    assert disabled.decision is Decision.ALLOW
    assert disabled.reason_code == "legacy_match"

    unsupported = decide(
        [Rule("future", "ALLOW", "payments", "charge", semantics_version=3, conditions=[])],
        tool="payments",
        action="charge",
        arguments=payment,
    )
    assert unsupported.decision is Decision.BLOCK
    assert unsupported.reason_code == "invalid_policy"

    malformed = decide(
        [legacy_allow, Rule("bad", "ALLOW", "payments", "charge", semantics_version=2, conditions={"field": "amount"})],
        tool="payments",
        action="charge",
        arguments=payment,
    )
    assert malformed.decision is Decision.BLOCK
    assert malformed.reason_code == "invalid_policy"

    legacy_with_conditions = decide(
        [Rule("disguised", "ALLOW", "payments", "charge", semantics_version=1, conditions=[{"field": "amount", "operator": "lte", "value": 100}])],
        tool="payments",
        action="charge",
        arguments=payment,
    )
    assert legacy_with_conditions.decision is Decision.BLOCK
    assert legacy_with_conditions.reason_code == "invalid_policy"

    missing = decide([cap], tool="payments", action="charge", arguments={"currency": "USD"})
    assert missing.decision is Decision.BLOCK
    assert missing.reason_code == "argument_rejected"

    boolean_amount = decide([cap], tool="payments", action="charge", arguments={"amount": True, "currency": "USD"})
    assert boolean_amount.decision is Decision.BLOCK
    assert boolean_amount.reason_code == "argument_rejected"

    unicode_domain = decide(
        [_conditional("domain", "ALLOW", "email", "send", [{"field": "to", "operator": "email_domain", "value": {"domain": "example.com", "include_subdomains": False}}])],
        arguments={**mail, "to": "person@exämple.com"},
    )
    assert unicode_domain.decision is Decision.BLOCK
    assert unicode_domain.reason_code == "argument_rejected"

    supplied = dict(payment)
    decide([cap], tool="payments", action="charge", arguments=supplied)
    assert supplied == payment


def test_predecessor_engine_ignores_conditions_so_application_rollback_is_forbidden():
    """The committed pre-change engine allows a conditional cap it does not understand."""
    import subprocess
    import types

    source = subprocess.check_output(
        [
            "git",
            "show",
            "14c2c1d7b03d5aa2f95f89bf324ffb4728f6c813:backend/app/security/policy_engine.py",
        ],
        cwd="/Users/jeet/Documents/AgentShield",
        text=True,
    )
    module = types.ModuleType("predecessor_policy_engine")
    exec(compile(source, "predecessor_policy_engine.py", "exec"), module.__dict__)
    policy = _conditional(
        "cap",
        "ALLOW",
        "payments",
        "charge",
        [{"field": "amount", "operator": "lte", "value": 100}],
    )
    predecessor = module.evaluate("agent-1", "payments", "charge", [policy])
    assert predecessor.decision is Decision.ALLOW
    current = decide([policy], tool="payments", action="charge", arguments={"amount": 150, "currency": "USD"})
    assert current.decision is Decision.BLOCK
    assert current.reason_code == "no_match"
