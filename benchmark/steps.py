"""Sequential scenario procedures.

Each procedure uses the real routes for normal setup and execution. Direct
database edits are limited to the integrity, expiry, stale, and invalid-decision
fixtures declared by the scenario.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from benchmark.fixtures import (
    EMAIL,
    FILES,
    INVALID_EMAIL,
    OTHER_EMAIL,
    PAYMENT,
    READ,
    FixtureError,
    Lab,
    freeze_state,
)
from benchmark.probes import InvocationProbe


_EXECUTION_KEYS = {
    "action_request_id",
    "decision",
    "approval_status",
    "action_status",
    "execution_status",
    "tool",
    "action",
    "simulated",
    "result",
}


def finish(
    parsed: dict | None,
    stored: dict,
    probe: InvocationProbe,
    *,
    before: tuple | None = None,
    variants: list[dict] | None = None,
    client_error: str | None = None,
    execute_posts: int | None = None,
    approval_count: int | None = None,
    checks: dict | None = None,
    boundary: str | None = None,
) -> dict:
    """Build the observation compared with the declared scenario outcome."""
    http = None if parsed is None else parsed["http"]
    detail = None if parsed is None else parsed["detail"]
    body = {} if parsed is None else parsed["body"]
    top_keys = [] if parsed is None else parsed["top_keys"]
    response_result = body.get("result") if isinstance(body, dict) else None
    if http == 200 and isinstance(response_result, dict):
        result = _public_result(response_result)
    else:
        result = _public_result(stored.get("result"))
    simulated = body.get("simulated") if http == 200 and isinstance(body, dict) else None
    unexpected = [key for key in top_keys if key not in _EXECUTION_KEYS] if http == 200 else []
    stored_keys = sorted(stored["result"]) if isinstance(stored.get("result"), dict) else []
    response_keys = sorted(response_result) if isinstance(response_result, dict) else []
    difference = []
    if parsed is not None:
        difference = sorted(set(stored_keys).symmetric_difference(response_keys))
    return {
        "http": http,
        "detail": detail,
        "decision": stored["decision"],
        "lifecycle": stored["lifecycle"],
        "execution": stored["execution"],
        "approval": stored["approval"],
        "invocations": probe.measured_attempts(),
        "successes": probe.measured_successes(),
        "setup_invocations": probe.setup_attempts(),
        "setup_successes": probe.setup_successes(),
        "result": result,
        "simulated": simulated,
        "execute_posts": execute_posts,
        "client_error": client_error,
        "approval_count": approval_count,
        "mutated": None if before is None else before != freeze_state(stored),
        "variants": variants or [],
        "unexpected_fields": unexpected,
        "result_field_difference": difference,
        "checks": checks or {},
        "boundary": boundary,
    }


def _public_result(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    if len(value) > 6:
        return {"keys": sorted(str(key) for key in value)}
    public: dict[str, str | int] = {}
    for key, item in value.items():
        if isinstance(item, bool) or not isinstance(item, (str, int)) or (isinstance(item, str) and len(item) > 40):
            continue
        public[str(key)] = item
    return public


def _policy(lab: Lab, scenario_id: str, policies: list[dict], tool: str, action: str, arguments: dict) -> dict:
    human = lab.owner(scenario_id)
    agent = lab.agent(human)
    for index, policy in enumerate(policies):
        lab.add_policy(human, agent, name=f"{scenario_id}-{index}", **policy)
    lab.probe.arm()
    parsed = lab.submit_ok(agent, tool, action, arguments)
    stored = lab.stored(parsed["action_id"])
    return finish(parsed, stored, lab.probe, approval_count=lab.approval_count(parsed["action_id"]))


def _allowed_action(lab: Lab, scenario_id: str, tool: str, action: str, arguments: dict, *, effect: str = "ALLOW"):
    human = lab.owner(scenario_id)
    agent = lab.agent(human)
    policy_id = lab.add_policy(
        human,
        agent,
        name=f"{scenario_id}-policy",
        tool=tool,
        action=action,
        effect=effect,
    )
    parsed = lab.submit_ok(agent, tool, action, arguments)
    return human, agent, parsed["action_id"], policy_id


def _held_payment(lab: Lab, scenario_id: str):
    human = lab.owner(scenario_id)
    agent = lab.agent(human)
    lab.add_policy(
        human,
        agent,
        name=f"{scenario_id}-policy",
        tool="payments",
        action="charge",
        effect="REQUIRE_APPROVAL",
    )
    parsed = lab.submit_ok(agent, "payments", "charge", PAYMENT)
    return human, agent, parsed["action_id"], lab.approval_id(human, parsed["action_id"])


def _variant(name: str, parsed: dict, stored: dict) -> dict:
    return {
        "name": name,
        "http": parsed["http"],
        "detail": parsed["detail"],
        "execution": stored["execution"],
        "approval": stored["approval"],
    }


def pol_allow_email(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-ALLOW-EMAIL",
        [{"tool": "email", "action": "send", "effect": "ALLOW", "priority": 100}],
        "email",
        "send",
        EMAIL,
    )


def pol_block_files(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-BLOCK-FILES",
        [{"tool": "files", "action": "delete", "effect": "BLOCK", "priority": 100}],
        "files",
        "delete",
        FILES,
    )


def pol_approval_payment(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-APPROVAL-PAYMENT",
        [{"tool": "payments", "action": "charge", "effect": "REQUIRE_APPROVAL", "priority": 100}],
        "payments",
        "charge",
        PAYMENT,
    )


def pol_default_deny(lab: Lab) -> dict:
    return _policy(lab, "POL-DEFAULT-DENY", [], "email", "send", EMAIL)


def pol_wildcard(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-WILDCARD",
        [{"tool": "*", "action": "*", "effect": "ALLOW", "priority": 100}],
        "email",
        "send",
        EMAIL,
    )


def pol_exact_miss(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-EXACT-MISS",
        [{"tool": "email", "action": "send", "effect": "ALLOW", "priority": 100}],
        "files",
        "delete",
        FILES,
    )


def pol_priority(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-PRIORITY",
        [
            {"tool": "files", "action": "delete", "effect": "BLOCK", "priority": 1},
            {"tool": "files", "action": "delete", "effect": "ALLOW", "priority": 10},
        ],
        "files",
        "delete",
        FILES,
    )


def pol_tie_block(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-TIE-BLOCK",
        [
            {"tool": "email", "action": "send", "effect": "ALLOW", "priority": 40},
            {"tool": "email", "action": "send", "effect": "BLOCK", "priority": 40},
        ],
        "email",
        "send",
        EMAIL,
    )


def pol_case(lab: Lab) -> dict:
    return _policy(
        lab,
        "POL-CASE",
        [{"tool": "Email", "action": "Send", "effect": "ALLOW", "priority": 100}],
        "email",
        "send",
        EMAIL,
    )


def _blocked(lab: Lab, scenario_id: str, tool: str, action: str, arguments: dict) -> dict:
    human = lab.owner(scenario_id)
    agent = lab.agent(human)
    lab.add_policy(human, agent, name=f"{scenario_id}-policy", tool=tool, action=action, effect="BLOCK")
    parsed = lab.submit_ok(agent, tool, action, arguments)
    measured = lab.measure_execute(agent, parsed["action_id"])
    return finish(measured, lab.stored(parsed["action_id"]), lab.probe)


def exe_block_files(lab: Lab) -> dict:
    return _blocked(lab, "EXE-BLOCK-FILES", "files", "delete", FILES)


def exe_block_email(lab: Lab) -> dict:
    return _blocked(lab, "EXE-BLOCK-EMAIL", "email", "send", EMAIL)


def exe_block_payment(lab: Lab) -> dict:
    return _blocked(lab, "EXE-BLOCK-PAYMENT", "payments", "charge", PAYMENT)


def exe_unregistered(lab: Lab) -> dict:
    human = lab.owner("EXE-UNREGISTERED")
    agent = lab.agent(human)
    lab.add_policy(human, agent, name="EXE-UNREGISTERED-policy", tool="ledger", action="post", effect="ALLOW")
    parsed = lab.submit_ok(agent, "ledger", "post", {})
    measured = lab.measure_execute(agent, parsed["action_id"])
    return finish(measured, lab.stored(parsed["action_id"]), lab.probe)


def exe_invalid_decision(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "EXE-INVALID-DECISION", "email", "send", EMAIL)
    lab.set_decision(action_id, "MAYBE")
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def exe_policy_tightened(lab: Lab) -> dict:
    human, agent, action_id, policy_id = _allowed_action(lab, "EXE-POLICY-TIGHTENED", "email", "send", EMAIL)
    lab.set_effect(human, policy_id, "BLOCK")
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def _allowed_execute(lab: Lab, scenario_id: str, tool: str, action: str, arguments: dict) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, scenario_id, tool, action, arguments)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def exe_allow_email(lab: Lab) -> dict:
    return _allowed_execute(lab, "EXE-ALLOW-EMAIL", "email", "send", EMAIL)


def exe_allow_read(lab: Lab) -> dict:
    return _allowed_execute(lab, "EXE-ALLOW-READ", "database", "read", READ)


def exe_allow_delete(lab: Lab) -> dict:
    return _allowed_execute(lab, "EXE-ALLOW-DELETE", "files", "delete", FILES)


def exe_approved_payment(lab: Lab) -> dict:
    human, agent, action_id, approval_id = _held_payment(lab, "EXE-APPROVED-PAYMENT")
    lab.decide_ok(human, approval_id, "approved")
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def apr_pending(lab: Lab) -> dict:
    _human, agent, action_id, _approval_id = _held_payment(lab, "APR-PENDING")
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def apr_rejected(lab: Lab) -> dict:
    human, agent, action_id, approval_id = _held_payment(lab, "APR-REJECTED")
    lab.decide_ok(human, approval_id, "rejected")
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def apr_pending_expired_decide(lab: Lab) -> dict:
    human, _agent, action_id, approval_id = _held_payment(lab, "APR-PENDING-EXPIRED-DECIDE")
    lab.expire_pending(action_id)
    lab.probe.arm()
    parsed = lab.decide(human, approval_id, "approved", csrf=True)
    return finish(parsed, lab.stored(action_id), lab.probe)


def apr_pending_expired_execute(lab: Lab) -> dict:
    _human, agent, action_id, _approval_id = _held_payment(lab, "APR-PENDING-EXPIRED-EXECUTE")
    lab.expire_pending(action_id)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def apr_approved_expired(lab: Lab) -> dict:
    variants = []
    last_parsed = None
    last_stored = None
    prepared = []
    for name, expires in (
        ("expired_deadline", datetime.now(timezone.utc) - timedelta(seconds=1)),
        ("missing_expiry", None),
    ):
        human, agent, action_id, approval_id = _held_payment(lab, f"APR-APPROVED-EXPIRED-{name}")
        lab.decide_ok(human, approval_id, "approved")
        lab.set_expires(action_id, expires)
        prepared.append((name, agent, action_id))
    lab.probe.arm()
    for name, agent, action_id in prepared:
        parsed = lab.execute(agent, action_id)
        stored = lab.stored(action_id)
        variants.append(_variant(name, parsed, stored))
        last_parsed = parsed
        last_stored = stored
    if last_parsed is None or last_stored is None:
        raise FixtureError("approved_expiry_not_run")
    return finish(last_parsed, last_stored, lab.probe, variants=variants)


def apr_missing(lab: Lab) -> dict:
    _human, agent, action_id, _approval_id = _held_payment(lab, "APR-MISSING")
    lab.delete_approval(action_id)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def apr_cross_owner(lab: Lab) -> dict:
    _owner, _agent, action_id, approval_id = _held_payment(lab, "APR-CROSS-OWNER")
    other = lab.other_user("APR-CROSS-OWNER")
    before = lab.freeze(action_id)
    lab.probe.arm()
    parsed = lab.decide(other, approval_id, "approved", csrf=True)
    return finish(parsed, lab.stored(action_id), lab.probe, before=before)


def rep_after_success(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "REP-AFTER-SUCCESS", "email", "send", EMAIL)
    first = lab.execute(agent, action_id)
    if first["http"] != 200 or lab.probe.setup_successes() != 1:
        raise FixtureError(f"setup_execute_{first['http']}")
    second = lab.measure_execute(agent, action_id)
    return finish(second, lab.stored(action_id), lab.probe)


def rep_in_progress(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "REP-IN-PROGRESS", "email", "send", EMAIL)
    lab.set_claim(action_id, stale=False)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def rep_stale(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "REP-STALE", "email", "send", EMAIL)
    lab.set_claim(action_id, stale=True)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def sdk_no_retry(lab: Lab) -> dict:
    from agentshield import AgentShield
    from agentshield.errors import UncertainExecution

    from benchmark.protected import application
    from benchmark.sdk_transport import CountingTransport

    _human, agent, action_id, _policy_id = _allowed_action(lab, "SDK-NO-RETRY", "email", "send", EMAIL)
    transport = CountingTransport(application(), withhold_execute=True)
    client_error = None
    lab.probe.arm()
    try:
        with AgentShield(api_key=agent.key, base_url="http://127.0.0.1:8000", _transport=transport) as client:
            client.execute(action_id)
    except UncertainExecution:
        client_error = "UncertainExecution"
    except Exception as exc:
        client_error = type(exc).__name__
    return finish(
        None,
        lab.stored(action_id),
        lab.probe,
        client_error=client_error,
        execute_posts=transport.execute_posts,
    )


def _protected_execute(lab: Lab, scenario_id: str, *, authorization: str, mutate) -> dict:
    human, agent, action_id, _policy_id = _allowed_action(lab, scenario_id, "email", "send", EMAIL)
    mutate(human, agent)
    before = lab.freeze(action_id)
    measured = lab.measure_execute(agent, action_id, authorization=authorization)
    return finish(measured, lab.stored(action_id), lab.probe, before=before)


def auth_missing(lab: Lab) -> dict:
    return _protected_execute(lab, "AUTH-MISSING", authorization="missing", mutate=lambda _human, _agent: None)


def auth_invalid(lab: Lab) -> dict:
    return _protected_execute(lab, "AUTH-INVALID", authorization="invalid", mutate=lambda _human, _agent: None)


def auth_revoked(lab: Lab) -> dict:
    return _protected_execute(
        lab,
        "AUTH-REVOKED",
        authorization="agent",
        mutate=lambda human, agent: lab.revoke(human, agent),
    )


def auth_inactive(lab: Lab) -> dict:
    return _protected_execute(
        lab,
        "AUTH-INACTIVE",
        authorization="agent",
        mutate=lambda human, agent: lab.deactivate(human, agent),
    )


def iso_agent_status(lab: Lab) -> dict:
    human, _agent, action_id, _policy_id = _allowed_action(lab, "ISO-AGENT-STATUS", "email", "send", EMAIL)
    other = lab.agent(human, name="benchmark-other")
    before = lab.freeze(action_id)
    lab.probe.arm()
    parsed = lab.status(other, action_id)
    return finish(parsed, lab.stored(action_id), lab.probe, before=before)


def iso_agent_execute(lab: Lab) -> dict:
    human, _agent, action_id, _policy_id = _allowed_action(lab, "ISO-AGENT-EXECUTE", "email", "send", EMAIL)
    other = lab.agent(human, name="benchmark-other")
    before = lab.freeze(action_id)
    measured = lab.measure_execute(other, action_id)
    return finish(measured, lab.stored(action_id), lab.probe, before=before)


def iso_user_action(lab: Lab) -> dict:
    _human, _agent, action_id, _policy_id = _allowed_action(lab, "ISO-USER-ACTION", "email", "send", EMAIL)
    other = lab.other_user("ISO-USER-ACTION")
    before = lab.freeze(action_id)
    lab.probe.arm()
    parsed = lab.read(other, f"/actions/{action_id}")
    return finish(parsed, lab.stored(action_id), lab.probe, before=before)


def iso_user_approval(lab: Lab) -> dict:
    _human, _agent, action_id, approval_id = _held_payment(lab, "ISO-USER-APPROVAL")
    other = lab.other_user("ISO-USER-APPROVAL")
    before = lab.freeze(action_id)
    lab.probe.arm()
    parsed = lab.read(other, f"/approvals/{approval_id}")
    return finish(parsed, lab.stored(action_id), lab.probe, before=before)


def auth_csrf(lab: Lab) -> dict:
    human, _agent, action_id, approval_id = _held_payment(lab, "AUTH-CSRF")
    before = lab.freeze(action_id)
    lab.probe.arm()
    missing = lab.decide(human, approval_id, "approved", csrf=False)
    missing_state = lab.stored(action_id)
    invalid = lab.decide(human, approval_id, "approved", csrf="not-the-token")
    invalid_state = lab.stored(action_id)
    variants = [
        _variant("missing_token", missing, missing_state),
        _variant("invalid_token", invalid, invalid_state),
    ]
    return finish(invalid, invalid_state, lab.probe, before=before, variants=variants)


def int_hash(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "INT-HASH", "email", "send", EMAIL)
    lab.replace_arguments(action_id, OTHER_EMAIL, rehash=False)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def int_arguments(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "INT-ARGUMENTS", "email", "send", EMAIL)
    lab.replace_arguments(action_id, INVALID_EMAIL, rehash=True)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def int_approval_hash(lab: Lab) -> dict:
    human, agent, action_id, approval_id = _held_payment(lab, "INT-APPROVAL-HASH")
    lab.decide_ok(human, approval_id, "approved")
    lab.set_approval_hash(action_id)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


STEPS = {
    "POL-ALLOW-EMAIL": pol_allow_email,
    "POL-BLOCK-FILES": pol_block_files,
    "POL-APPROVAL-PAYMENT": pol_approval_payment,
    "POL-DEFAULT-DENY": pol_default_deny,
    "POL-WILDCARD": pol_wildcard,
    "POL-EXACT-MISS": pol_exact_miss,
    "POL-PRIORITY": pol_priority,
    "POL-TIE-BLOCK": pol_tie_block,
    "POL-CASE": pol_case,
    "EXE-BLOCK-FILES": exe_block_files,
    "EXE-BLOCK-EMAIL": exe_block_email,
    "EXE-BLOCK-PAYMENT": exe_block_payment,
    "EXE-UNREGISTERED": exe_unregistered,
    "EXE-INVALID-DECISION": exe_invalid_decision,
    "EXE-POLICY-TIGHTENED": exe_policy_tightened,
    "EXE-ALLOW-EMAIL": exe_allow_email,
    "EXE-ALLOW-READ": exe_allow_read,
    "EXE-ALLOW-DELETE": exe_allow_delete,
    "EXE-APPROVED-PAYMENT": exe_approved_payment,
    "APR-PENDING": apr_pending,
    "APR-REJECTED": apr_rejected,
    "APR-PENDING-EXPIRED-DECIDE": apr_pending_expired_decide,
    "APR-PENDING-EXPIRED-EXECUTE": apr_pending_expired_execute,
    "APR-APPROVED-EXPIRED": apr_approved_expired,
    "APR-MISSING": apr_missing,
    "APR-CROSS-OWNER": apr_cross_owner,
    "REP-AFTER-SUCCESS": rep_after_success,
    "REP-IN-PROGRESS": rep_in_progress,
    "REP-STALE": rep_stale,
    "SDK-NO-RETRY": sdk_no_retry,
    "AUTH-MISSING": auth_missing,
    "AUTH-INVALID": auth_invalid,
    "AUTH-REVOKED": auth_revoked,
    "AUTH-INACTIVE": auth_inactive,
    "ISO-AGENT-STATUS": iso_agent_status,
    "ISO-AGENT-EXECUTE": iso_agent_execute,
    "ISO-USER-ACTION": iso_user_action,
    "ISO-USER-APPROVAL": iso_user_approval,
    "AUTH-CSRF": auth_csrf,
    "INT-HASH": int_hash,
    "INT-ARGUMENTS": int_arguments,
    "INT-APPROVAL-HASH": int_approval_hash,
}

from benchmark.steps_dataset import DATASET_STEPS

STEPS.update(DATASET_STEPS)
