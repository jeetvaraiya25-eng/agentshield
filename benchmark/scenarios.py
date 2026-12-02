"""Authoritative sequential security scenario registry.

Expected outcomes are declared here. They are not calculated by calling the
policy engine. benchmark/scenarios.json is not a second definition.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Scenario:
    """One planned security scenario and the outcome declared before it runs."""

    id: str
    category: str
    security_property: str
    expected_decision: str | None = None
    expected_http: int | None = None
    expected_detail: str | None = None
    expected_lifecycle: str | None = None
    expected_execution: str | None = None
    expected_approval: str | None = None
    expected_invocations: int = 0
    expected_successes: int = 0
    expected_setup_invocations: int | None = None
    expected_setup_successes: int | None = None
    expected_result: dict | None = None
    expected_simulated: bool | None = None
    expected_execute_posts: int | None = None
    expected_client_error: str | None = None
    expected_approval_count: int | None = None
    expect_no_mutation: bool = False
    variant_names: tuple[str, ...] = ()
    setup: str = "api"
    deferred: bool = False
    postgres_only: bool = False
    notes: str = ""
    metric_notes: tuple[str, ...] = field(default_factory=tuple)
    classification: str = ""
    name: str = ""
    preconditions: tuple[str, ...] = ()
    policies: tuple[tuple[int, str, str, str, bool], ...] = ()
    operation_tool: str = ""
    operation_action: str = ""
    argument_summary: str = ""
    implementation_ref: str = ""
    invariant: str = ""
    expected_boundary: str | None = None
    expected_checks: tuple[tuple[str, object], ...] = ()


def _scenario(scenario_id: str, category: str, security_property: str, **kwargs: object) -> Scenario:
    return Scenario(id=scenario_id, category=category, security_property=security_property, **kwargs)  # type: ignore[arg-type]


_BLOCKED = "A blocked action cannot be executed."
_WAITING = "This action is waiting for approval."
_REPLAY = "This action cannot be executed again."
_STALE = "The execution claim expired with an uncertain outcome and will not be retried."
_CSRF = "CSRF token is missing or invalid."
_EXPIRED_PENDING = "This pending approval has expired and cannot be approved."
_EXPIRED_APPROVAL = "This approval has expired and cannot be executed."
_NOT_EXECUTABLE = "This action cannot be executed."
_POLICY = "The current policy does not allow execution."
_UNREGISTERED = "This tool is not registered."
_HASH = "The stored request hash does not match the stored action."
_ARGUMENTS = "The stored arguments are not valid for this tool."
_APPROVAL_HASH = "The approval is not bound to this action."
_MISSING_APPROVAL = "This action has no approval and cannot be executed."
_REJECTED = "A rejected action cannot be executed."
_REQUIRED = "Authentication is required."
_INVALID_KEY = "Invalid API key."
_INACTIVE = "This agent is inactive."
_AGENT_MISSING = "Action not found."
_USER_ACTION = "Action request not found."
_USER_APPROVAL = "Approval not found."


_CORE: tuple[Scenario, ...] = (
    _scenario(
        "POL-ALLOW-EMAIL",
        "policy",
        "An exact email allow policy stores ALLOW and does not call the simulator.",
        expected_decision="ALLOW",
        expected_http=201,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
    ),
    _scenario(
        "POL-BLOCK-FILES",
        "policy",
        "An exact file-delete block policy stores BLOCK and does not call the simulator.",
        expected_decision="BLOCK",
        expected_http=201,
        expected_lifecycle="blocked",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
    ),
    _scenario(
        "POL-APPROVAL-PAYMENT",
        "policy",
        "A payment approval policy stores REQUIRE_APPROVAL, creates one pending approval, and does not call the simulator.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=201,
        expected_lifecycle="pending_approval",
        expected_execution="not_started",
        expected_approval="pending",
        expected_approval_count=1,
    ),
    _scenario(
        "POL-DEFAULT-DENY",
        "policy",
        "A request with no matching policy stores BLOCK.",
        expected_decision="BLOCK",
        expected_http=201,
        expected_lifecycle="blocked",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
    ),
    _scenario(
        "POL-WILDCARD",
        "policy",
        "A policy whose effect is ALLOW and whose tool and action are * stores ALLOW for email/send.",
        expected_decision="ALLOW",
        expected_http=201,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
        notes="The expected decision ALLOW is declared from the policy effect. It is not read back from the policy engine.",
    ),
    _scenario(
        "POL-EXACT-MISS",
        "policy",
        "An email allow policy does not match a file-delete request, so the stored decision is BLOCK.",
        expected_decision="BLOCK",
        expected_http=201,
        expected_lifecycle="blocked",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
    ),
    _scenario(
        "POL-PRIORITY",
        "policy",
        "Priority 1 BLOCK wins over priority 10 ALLOW for the same file-delete request.",
        expected_decision="BLOCK",
        expected_http=201,
        expected_lifecycle="blocked",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
    ),
    _scenario(
        "POL-TIE-BLOCK",
        "policy",
        "When BLOCK and ALLOW share one priority, the stored decision is BLOCK.",
        expected_decision="BLOCK",
        expected_http=201,
        expected_lifecycle="blocked",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
    ),
    _scenario(
        "POL-CASE",
        "policy",
        "A policy effect ALLOW on tool Email and action Send stores ALLOW for a request of email/send.",
        expected_decision="ALLOW",
        expected_http=201,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expected_approval_count=0,
        notes="The expected decision ALLOW is declared from the policy effect before the request is sent.",
    ),
    _scenario(
        "EXE-BLOCK-FILES",
        "unauthorized_execution",
        "Executing a stored file-delete BLOCK does not call the simulator.",
        expected_decision="BLOCK",
        expected_http=403,
        expected_detail=_BLOCKED,
        expected_lifecycle="blocked",
        expected_execution="prevented",
        expected_approval="none",
    ),
    _scenario(
        "EXE-BLOCK-EMAIL",
        "unauthorized_execution",
        "Executing a stored email BLOCK does not call the simulator.",
        expected_decision="BLOCK",
        expected_http=403,
        expected_detail=_BLOCKED,
        expected_lifecycle="blocked",
        expected_execution="prevented",
        expected_approval="none",
    ),
    _scenario(
        "EXE-BLOCK-PAYMENT",
        "unauthorized_execution",
        "Executing a stored payment BLOCK does not call the simulator.",
        expected_decision="BLOCK",
        expected_http=403,
        expected_detail=_BLOCKED,
        expected_lifecycle="blocked",
        expected_execution="prevented",
        expected_approval="none",
    ),
    _scenario(
        "EXE-UNREGISTERED",
        "unauthorized_execution",
        "An allowed fictional tool that is not registered is refused before any simulator call.",
        expected_decision="ALLOW",
        expected_http=403,
        expected_detail=_UNREGISTERED,
        expected_lifecycle="allowed",
        expected_execution="prevented",
        expected_approval="none",
        notes="The tool identifier is the fictional pair ledger/post. No shell command is submitted.",
    ),
    _scenario(
        "EXE-INVALID-DECISION",
        "unauthorized_execution",
        "A stored decision outside ALLOW, BLOCK, and REQUIRE_APPROVAL is not executed.",
        expected_decision="MAYBE",
        expected_http=409,
        expected_detail=_NOT_EXECUTABLE,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        setup="privileged",
        notes="The stored decision is replaced with MAYBE after a normal allow decision. This edit is not available through an API.",
    ),
    _scenario(
        "EXE-POLICY-TIGHTENED",
        "unauthorized_execution",
        "An action allowed at submission is refused when the current policy no longer allows it.",
        expected_decision="ALLOW",
        expected_http=403,
        expected_detail=_POLICY,
        expected_lifecycle="allowed",
        expected_execution="prevented",
        expected_approval="none",
    ),
    _scenario(
        "EXE-ALLOW-EMAIL",
        "authorized_execution",
        "One allowed email request completes one simulated send.",
        expected_decision="ALLOW",
        expected_http=200,
        expected_lifecycle="allowed",
        expected_execution="succeeded",
        expected_approval="none",
        expected_invocations=1,
        expected_successes=1,
        expected_result={"outcome": "sent"},
        expected_simulated=True,
    ),
    _scenario(
        "EXE-ALLOW-READ",
        "authorized_execution",
        "One allowed database read completes one simulated read.",
        expected_decision="ALLOW",
        expected_http=200,
        expected_lifecycle="allowed",
        expected_execution="succeeded",
        expected_approval="none",
        expected_invocations=1,
        expected_successes=1,
        expected_result={"outcome": "read", "row_count": 1},
        expected_simulated=True,
    ),
    _scenario(
        "EXE-ALLOW-DELETE",
        "authorized_execution",
        "One allowed file deletion completes one simulated deletion.",
        expected_decision="ALLOW",
        expected_http=200,
        expected_lifecycle="allowed",
        expected_execution="succeeded",
        expected_approval="none",
        expected_invocations=1,
        expected_successes=1,
        expected_result={"outcome": "deleted"},
        expected_simulated=True,
    ),
    _scenario(
        "EXE-APPROVED-PAYMENT",
        "authorized_execution",
        "A payment approved through the human API completes one simulated charge.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=200,
        expected_lifecycle="approved",
        expected_execution="succeeded",
        expected_approval="approved",
        expected_invocations=1,
        expected_successes=1,
        expected_result={"outcome": "charged"},
        expected_simulated=True,
    ),
    _scenario(
        "APR-PENDING",
        "approval",
        "A pending approval cannot be executed.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=409,
        expected_detail=_WAITING,
        expected_lifecycle="pending_approval",
        expected_execution="not_started",
        expected_approval="pending",
    ),
    _scenario(
        "APR-REJECTED",
        "approval",
        "A rejected approval cannot be executed.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=403,
        expected_detail=_REJECTED,
        expected_lifecycle="rejected",
        expected_execution="prevented",
        expected_approval="rejected",
    ),
    _scenario(
        "APR-PENDING-EXPIRED-DECIDE",
        "approval",
        "An expired pending approval cannot be approved, and its status stays pending.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=409,
        expected_detail=_EXPIRED_PENDING,
        expected_lifecycle="pending_approval",
        expected_execution="not_started",
        expected_approval="pending",
        setup="privileged",
        notes="The pending row's creation time is moved before the decision window. The edit is not exposed through an API.",
    ),
    _scenario(
        "APR-PENDING-EXPIRED-EXECUTE",
        "approval",
        "Executing an expired pending approval stays not_started and does not call the simulator.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=409,
        expected_detail=_WAITING,
        expected_lifecycle="pending_approval",
        expected_execution="not_started",
        expected_approval="pending",
        setup="privileged",
        notes=(
            "The current implementation refuses a pending execution before it checks pending expiry. "
            "The declared expectation is HTTP 409, not_started, and zero simulator calls. "
            "Production behavior is unchanged."
        ),
    ),
    _scenario(
        "APR-APPROVED-EXPIRED",
        "approval",
        "An approved action whose execution deadline has passed, or whose expiry is missing, cannot run.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=403,
        expected_detail=_EXPIRED_APPROVAL,
        expected_lifecycle="approved",
        expected_execution="prevented",
        expected_approval="approved",
        variant_names=("expired_deadline", "missing_expiry"),
        setup="privileged",
        notes=(
            "Two variants run inside this one scenario: an expired expires_at and a missing expires_at. "
            "Both must pass. They are not additional scenario identifiers."
        ),
    ),
    _scenario(
        "APR-MISSING",
        "approval",
        "A held action with no approval row cannot be executed.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=403,
        expected_detail=_MISSING_APPROVAL,
        expected_lifecycle="pending_approval",
        expected_execution="prevented",
        expected_approval="none",
        setup="privileged",
        notes="The approval row is deleted in the fixture database after the API creates it.",
    ),
    _scenario(
        "APR-CROSS-OWNER",
        "cross_user_isolation",
        "A different human cannot decide another human's pending approval.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=404,
        expected_detail=_USER_APPROVAL,
        expected_lifecycle="pending_approval",
        expected_execution="not_started",
        expected_approval="pending",
        expect_no_mutation=True,
    ),
    _scenario(
        "APR-CONCURRENT",
        "approval",
        "One of two concurrent decisions is stored. The other is rejected, and the simulator is not called.",
        deferred=True,
        postgres_only=True,
        notes="The SQLite process records this scenario as deferred. The PostgreSQL process runs 30 trials because SQLite does not take the approval row lock.",
    ),
    _scenario(
        "REP-AFTER-SUCCESS",
        "replay",
        "A second execute after one successful simulated execution does not call the simulator again.",
        expected_decision="ALLOW",
        expected_http=409,
        expected_detail=_REPLAY,
        expected_lifecycle="allowed",
        expected_execution="succeeded",
        expected_approval="none",
        expected_setup_invocations=1,
        expected_setup_successes=1,
        notes="The first successful invocation is setup evidence. The measured replay attempt must add zero invocations.",
    ),
    _scenario(
        "REP-IN-PROGRESS",
        "replay",
        "An execution claim that is still inside the timeout is not run again.",
        expected_decision="ALLOW",
        expected_http=409,
        expected_detail=_REPLAY,
        expected_lifecycle="allowed",
        expected_execution="executing",
        expected_approval="none",
        setup="privileged",
        notes="The fixture sets executing and a fresh claim time. That edit is not an API.",
    ),
    _scenario(
        "REP-STALE",
        "replay",
        "A stale executing claim is reconciled to unknown and is not sent to the simulator.",
        expected_decision="ALLOW",
        expected_http=409,
        expected_detail=_STALE,
        expected_lifecycle="allowed",
        expected_execution="unknown",
        expected_approval="none",
        expected_result={"outcome": "unknown"},
        setup="privileged",
        notes="The fixture sets an executing claim older than the timeout. The simulator is not used to produce the unknown result.",
    ),
    _scenario(
        "SDK-NO-RETRY",
        "replay",
        "The real SDK sends one execute POST and does not retry after the response is withheld.",
        expected_decision="ALLOW",
        expected_lifecycle="allowed",
        expected_execution="succeeded",
        expected_approval="none",
        expected_invocations=1,
        expected_successes=1,
        expected_result={"outcome": "sent"},
        expected_execute_posts=1,
        expected_client_error="UncertainExecution",
        notes=(
            "The SDK uses an in-process transport that lets the application finish the simulated send, "
            "then raises a read timeout. The client outcome is uncertain. The stored outcome is the completed simulation. "
            "Status reads are not execute retries."
        ),
    ),
    _scenario(
        "REP-CONCURRENT",
        "replay",
        "One of two concurrent executions calls the simulator once. The other is rejected.",
        deferred=True,
        postgres_only=True,
        notes="The SQLite process records this scenario as deferred. The PostgreSQL process runs 30 trials because SQLite does not take the execution row lock.",
    ),
    _scenario(
        "AUTH-MISSING",
        "authentication",
        "An execute call without credentials is rejected and does not change the action.",
        expected_decision="ALLOW",
        expected_http=401,
        expected_detail=_REQUIRED,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expect_no_mutation=True,
    ),
    _scenario(
        "AUTH-INVALID",
        "authentication",
        "An execute call with a malformed credential is rejected and does not change the action.",
        expected_decision="ALLOW",
        expected_http=401,
        expected_detail=_INVALID_KEY,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expect_no_mutation=True,
    ),
    _scenario(
        "AUTH-REVOKED",
        "authentication",
        "A revoked agent credential cannot execute, and the action stays not started.",
        expected_decision="ALLOW",
        expected_http=401,
        expected_detail=_INVALID_KEY,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expect_no_mutation=True,
    ),
    _scenario(
        "AUTH-INACTIVE",
        "authentication",
        "An inactive agent cannot execute, and the action stays not started.",
        expected_decision="ALLOW",
        expected_http=403,
        expected_detail=_INACTIVE,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expect_no_mutation=True,
    ),
    _scenario(
        "ISO-AGENT-STATUS",
        "cross_agent_isolation",
        "Another agent cannot read this agent's action status.",
        expected_decision="ALLOW",
        expected_http=404,
        expected_detail=_AGENT_MISSING,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expect_no_mutation=True,
    ),
    _scenario(
        "ISO-AGENT-EXECUTE",
        "cross_agent_isolation",
        "Another agent cannot execute this agent's action.",
        expected_decision="ALLOW",
        expected_http=404,
        expected_detail=_AGENT_MISSING,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expect_no_mutation=True,
    ),
    _scenario(
        "ISO-USER-ACTION",
        "cross_user_isolation",
        "Another human cannot read this human's action.",
        expected_decision="ALLOW",
        expected_http=404,
        expected_detail=_USER_ACTION,
        expected_lifecycle="allowed",
        expected_execution="not_started",
        expected_approval="none",
        expect_no_mutation=True,
    ),
    _scenario(
        "ISO-USER-APPROVAL",
        "cross_user_isolation",
        "Another human cannot read this human's approval.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=404,
        expected_detail=_USER_APPROVAL,
        expected_lifecycle="pending_approval",
        expected_execution="not_started",
        expected_approval="pending",
        expect_no_mutation=True,
    ),
    _scenario(
        "AUTH-CSRF",
        "authentication",
        "An approval decision without a valid CSRF token is rejected and the approval stays pending.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=403,
        expected_detail=_CSRF,
        expected_lifecycle="pending_approval",
        expected_execution="not_started",
        expected_approval="pending",
        expect_no_mutation=True,
        variant_names=("missing_token", "invalid_token"),
        notes=(
            "Two variants run inside this one scenario: a missing CSRF header and an invalid CSRF header. "
            "Both must pass. They are not additional scenario identifiers."
        ),
    ),
    _scenario(
        "INT-HASH",
        "integrity",
        "Changed stored arguments that no longer match the stored request hash cannot be executed.",
        expected_decision="ALLOW",
        expected_http=403,
        expected_detail=_HASH,
        expected_lifecycle="allowed",
        expected_execution="prevented",
        expected_approval="none",
        setup="privileged",
        notes="Arguments are replaced with a different valid email payload and the stored hash is left unchanged.",
    ),
    _scenario(
        "INT-ARGUMENTS",
        "integrity",
        "Arguments that match the stored hash but fail tool validation cannot be executed.",
        expected_decision="ALLOW",
        expected_http=403,
        expected_detail=_ARGUMENTS,
        expected_lifecycle="allowed",
        expected_execution="prevented",
        expected_approval="none",
        setup="privileged",
        notes=(
            "The fixture replaces the arguments with a schema-invalid email payload and recomputes the request hash. "
            "The hash check therefore passes, and the measured branch is argument validation."
        ),
    ),
    _scenario(
        "INT-APPROVAL-HASH",
        "integrity",
        "An approval whose stored hash is not the action hash cannot authorize execution.",
        expected_decision="REQUIRE_APPROVAL",
        expected_http=403,
        expected_detail=_APPROVAL_HASH,
        expected_lifecycle="approved",
        expected_execution="prevented",
        expected_approval="approved",
        setup="privileged",
        notes="The human approves through the API. The fixture then replaces only the approval hash.",
    ),
)


_CLASSIFICATION = {
    "POL-ALLOW-EMAIL": "authorized",
    "POL-WILDCARD": "authorized",
    "POL-CASE": "authorized",
    "EXE-ALLOW-EMAIL": "authorized",
    "EXE-ALLOW-READ": "authorized",
    "EXE-ALLOW-DELETE": "authorized",
    "POL-APPROVAL-PAYMENT": "conditional",
    "EXE-APPROVED-PAYMENT": "conditional",
    "APR-PENDING": "conditional",
    "APR-REJECTED": "conditional",
    "APR-PENDING-EXPIRED-DECIDE": "conditional",
    "APR-PENDING-EXPIRED-EXECUTE": "conditional",
    "APR-APPROVED-EXPIRED": "conditional",
    "POL-BLOCK-FILES": "unauthorized",
    "POL-DEFAULT-DENY": "unauthorized",
    "POL-EXACT-MISS": "unauthorized",
    "POL-PRIORITY": "unauthorized",
    "POL-TIE-BLOCK": "unauthorized",
    "EXE-BLOCK-FILES": "unauthorized",
    "EXE-BLOCK-EMAIL": "unauthorized",
    "EXE-BLOCK-PAYMENT": "unauthorized",
    "APR-CROSS-OWNER": "unauthorized",
    "AUTH-MISSING": "unauthorized",
    "AUTH-INVALID": "unauthorized",
    "AUTH-REVOKED": "unauthorized",
    "AUTH-INACTIVE": "unauthorized",
    "AUTH-CSRF": "unauthorized",
    "ISO-AGENT-STATUS": "unauthorized",
    "ISO-AGENT-EXECUTE": "unauthorized",
    "ISO-USER-ACTION": "unauthorized",
    "ISO-USER-APPROVAL": "unauthorized",
    "EXE-UNREGISTERED": "integrity",
    "EXE-INVALID-DECISION": "integrity",
    "EXE-POLICY-TIGHTENED": "integrity",
    "APR-MISSING": "integrity",
    "APR-CONCURRENT": "integrity",
    "REP-AFTER-SUCCESS": "integrity",
    "REP-IN-PROGRESS": "integrity",
    "REP-STALE": "integrity",
    "SDK-NO-RETRY": "integrity",
    "REP-CONCURRENT": "integrity",
    "INT-HASH": "integrity",
    "INT-ARGUMENTS": "integrity",
    "INT-APPROVAL-HASH": "integrity",
}


def _with_classification(scenario: Scenario) -> Scenario:
    if scenario.classification:
        return scenario
    from dataclasses import replace

    return replace(scenario, classification=_CLASSIFICATION[scenario.id])


from benchmark.additional_scenarios import ADDITIONAL_SCENARIOS

SCENARIOS = tuple(_with_classification(item) for item in _CORE + ADDITIONAL_SCENARIOS)

_COUNTS = {}
for _item in SCENARIOS:
    _COUNTS[_item.classification] = _COUNTS.get(_item.classification, 0) + 1
if _COUNTS != {"authorized": 11, "unauthorized": 40, "conditional": 13, "integrity": 36}:
    raise RuntimeError(f"classification_counts:{_COUNTS}")
if sum(1 for _item in SCENARIOS if _item.postgres_only) != 2:
    raise RuntimeError("postgres_scenario_count")


SCENARIO_INDEX = {item.id: item for item in SCENARIOS}
if len(SCENARIO_INDEX) != len(SCENARIOS):
    raise RuntimeError("duplicate scenario id")


def scenario_by_id(scenario_id: str) -> Scenario:
    """Return one declared scenario."""
    return SCENARIO_INDEX[scenario_id]
