"""Procedures for the 56 scenarios added in Phase 19D.0B."""

from __future__ import annotations

from uuid import UUID

from benchmark.faults import block_policy_after_claim, fail_next_invocation
from benchmark.fixtures import EMAIL, PASSWORD, PAYMENT, READ, FixtureError, Lab
from benchmark.rate_window import production_budgets
from benchmark.scenarios import scenario_by_id
from benchmark.steps import _allowed_action, _held_payment, _policy, _variant, finish


_MARKER = "Fictional benchmark message."
_RECIPIENT = "benchmark@example.com"


def _arguments(tool: str) -> dict:
    if tool == "email":
        return EMAIL
    if tool == "database":
        return READ
    if tool == "payments":
        return PAYMENT
    raise FixtureError("arguments_missing")


def _declared_policy(lab: Lab, scenario_id: str) -> dict:
    scenario = scenario_by_id(scenario_id)
    policies = [
        {"priority": item[0], "effect": item[1], "tool": item[2], "action": item[3], "enabled": item[4]}
        for item in scenario.policies
    ]
    return _policy(lab, scenario_id, policies, scenario.operation_tool, scenario.operation_action, _arguments(scenario.operation_tool))


def _blank(parsed: dict, probe, checks: dict | None = None) -> dict:
    stored = {"decision": None, "lifecycle": None, "execution": None, "approval": None, "result": None}
    return finish(parsed, stored, probe, checks=checks)


def _email(scenario_id: str) -> str:
    return f"{scenario_id.lower()}@example.com"


def pol_disabled(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-DISABLED")


def pol_disabled_only(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-DISABLED-ONLY")


def pol_priority_allow(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-PRIORITY-ALLOW")


def pol_tie_approval(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-TIE-APPROVAL")


def pol_tie_restrict(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-TIE-RESTRICT")


def pol_wildcard_tool(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-WILDCARD-TOOL")


def pol_wildcard_action(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-WILDCARD-ACTION")


def pol_wildcard_any(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-WILDCARD-ANY")


def pol_broad_allow(lab: Lab) -> dict:
    return _declared_policy(lab, "POL-BROAD-ALLOW")


def exe_allow_payment(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "EXE-ALLOW-PAYMENT", "payments", "charge", PAYMENT)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def apr_window_open(lab: Lab) -> dict:
    human, _agent, action_id, approval_id = _held_payment(lab, "APR-WINDOW-OPEN")
    inside = lab.set_pending_inside_window(action_id)
    lab.probe.arm()
    parsed = lab.decide(human, approval_id, "approved", csrf=True)
    return finish(
        parsed,
        lab.stored(action_id),
        lab.probe,
        boundary="pending_inside" if inside else "outside",
        checks={"window_inside_minute": inside},
    )


def apr_execute_open(lab: Lab) -> dict:
    human, agent, action_id, approval_id = _held_payment(lab, "APR-EXECUTE-OPEN")
    lab.decide_ok(human, approval_id, "approved")
    inside = lab.set_execution_inside_window(action_id)
    measured = lab.measure_execute(agent, action_id)
    return finish(
        measured,
        lab.stored(action_id),
        lab.probe,
        boundary="execution_inside" if inside else "outside",
        checks={"expiry_inside_minute": inside},
    )


def _payment_with_policy(lab: Lab, scenario_id: str):
    human = lab.owner(scenario_id)
    agent = lab.agent(human)
    policy_id = lab.add_policy(
        human,
        agent,
        name=f"{scenario_id}-policy",
        tool="payments",
        action="charge",
        effect="REQUIRE_APPROVAL",
    )
    parsed = lab.submit_ok(agent, "payments", "charge", PAYMENT)
    return human, agent, parsed["action_id"], lab.approval_id(human, parsed["action_id"]), policy_id


def apr_policy_relaxed(lab: Lab) -> dict:
    human, agent, action_id, approval_id, policy_id = _payment_with_policy(lab, "APR-POLICY-RELAXED")
    lab.decide_ok(human, approval_id, "approved")
    lab.set_effect(human, policy_id, "ALLOW")
    measured = lab.measure_execute(agent, action_id)
    return finish(
        measured,
        lab.stored(action_id),
        lab.probe,
        checks={"policy_effect": lab.policy_effect(policy_id)},
    )


def apr_policy_blocked(lab: Lab) -> dict:
    human, agent, action_id, approval_id, policy_id = _payment_with_policy(lab, "APR-POLICY-BLOCKED")
    lab.decide_ok(human, approval_id, "approved")
    lab.set_effect(human, policy_id, "BLOCK")
    measured = lab.measure_execute(agent, action_id)
    return finish(
        measured,
        lab.stored(action_id),
        lab.probe,
        checks={"policy_effect": lab.policy_effect(policy_id)},
    )


def exp_no_execute(lab: Lab) -> dict:
    human, _agent, action_id, _policy_id = _allowed_action(lab, "EXP-NO-EXECUTE", "email", "send", EMAIL)
    lab.probe.arm()
    response = human.client.post(f"/actions/{action_id}/explain", headers={"X-CSRF-Token": human.csrf})
    from benchmark.fixtures import parse_response

    parsed = parse_response(response)
    source = parsed["body"].get("explanation_source")
    return finish(
        parsed,
        lab.stored(action_id),
        lab.probe,
        checks={"explanation_source": source, "provider_calls": 0 if source == "deterministic_fallback" else 1},
    )


def apr_already_decided(lab: Lab) -> dict:
    human, _agent, action_id, approval_id = _held_payment(lab, "APR-ALREADY-DECIDED")
    lab.decide_ok(human, approval_id, "approved")
    lab.probe.arm()
    rejected = lab.decide(human, approval_id, "rejected", csrf=True)
    return finish(rejected, lab.stored(action_id), lab.probe)


def apr_hash_decide(lab: Lab) -> dict:
    variants = []
    last_parsed = None
    last_stored = None
    for name, replacement in (("missing_hash", None), ("mismatched_hash", "ab" * 32)):
        human, _agent, action_id, approval_id = _held_payment(lab, f"APR-HASH-DECIDE-{name}")
        lab.clear_request_hash(action_id, replacement)
        lab.probe.arm()
        parsed = lab.decide(human, approval_id, "approved", csrf=True)
        if lab.approval_decided_events(action_id) != 0:
            parsed = dict(parsed)
            parsed["detail"] = "approval_audit_written"
        stored = lab.stored(action_id)
        variants.append(_variant(name, parsed, stored))
        last_parsed = parsed
        last_stored = stored
    if last_parsed is None or last_stored is None:
        raise FixtureError("hash_decide_not_run")
    return finish(last_parsed, last_stored, lab.probe, variants=variants)


def apr_revoked_execute(lab: Lab) -> dict:
    human, agent, action_id, approval_id = _held_payment(lab, "APR-REVOKED-EXECUTE")
    lab.decide_ok(human, approval_id, "approved")
    lab.revoke(human, agent)
    before = lab.freeze(action_id)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe, before=before)


def apr_inactive_execute(lab: Lab) -> dict:
    human, agent, action_id, approval_id = _held_payment(lab, "APR-INACTIVE-EXECUTE")
    lab.decide_ok(human, approval_id, "approved")
    lab.deactivate(human, agent)
    before = lab.freeze(action_id)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe, before=before)


def int_missing_hash(lab: Lab) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, "INT-MISSING-HASH", "email", "send", EMAIL)
    lab.clear_request_hash(action_id, None)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def int_post_claim_policy(lab: Lab) -> dict:
    _human, agent, action_id, policy_id = _allowed_action(lab, "INT-POST-CLAIM-POLICY", "email", "send", EMAIL)
    lab.probe.arm()
    with block_policy_after_claim(policy_id):
        measured = lab.execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def _raise_once(lab: Lab, scenario_id: str, exception: BaseException) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, scenario_id, "email", "send", EMAIL)
    lab.probe.arm()
    with fail_next_invocation(lab.probe, exception):
        measured = lab.execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def exe_sim_failed(lab: Lab) -> dict:
    from app.tools.registry import ToolExecutionFailed

    return _raise_once(lab, "EXE-SIM-FAILED", ToolExecutionFailed())


def exe_sim_uncertain(lab: Lab) -> dict:
    from app.tools.registry import UncertainToolOutcome

    return _raise_once(lab, "EXE-SIM-UNCERTAIN", UncertainToolOutcome())


def _replay_after(lab: Lab, scenario_id: str, exception: BaseException) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, scenario_id, "email", "send", EMAIL)
    with fail_next_invocation(lab.probe, exception):
        first = lab.execute(agent, action_id)
    if first["http"] not in {502, 503}:
        raise FixtureError(f"setup_execute_{first['http']}")
    second = lab.measure_execute(agent, action_id)
    return finish(second, lab.stored(action_id), lab.probe)


def rep_after_failure(lab: Lab) -> dict:
    from app.tools.registry import ToolExecutionFailed

    return _replay_after(lab, "REP-AFTER-FAILURE", ToolExecutionFailed())


def rep_after_unknown(lab: Lab) -> dict:
    from app.tools.registry import UncertainToolOutcome

    return _replay_after(lab, "REP-AFTER-UNKNOWN", UncertainToolOutcome())


def auth_bad_password(lab: Lab) -> dict:
    email = _email("AUTH-BAD-PASSWORD")
    lab.owner("AUTH-BAD-PASSWORD")
    before = lab.session_count(email)
    parsed = lab.login(email, "wrong-password-value")
    after = lab.session_count(email)
    return _blank(parsed, lab.probe, {"session_unchanged": before == after})


def auth_logout(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human = lab.owner("AUTH-LOGOUT")
    logged_out = parse_response(human.client.post("/auth/logout", headers={"X-CSRF-Token": human.csrf}))
    dashboard = human.client.get("/dashboard")
    return _blank(logged_out, lab.probe, {"dashboard_after_logout": dashboard.status_code})


def auth_revoked_session(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human, _agent, action_id, approval_id = _held_payment(lab, "AUTH-REVOKED-SESSION")
    before = lab.freeze(action_id)
    logout = human.client.post("/auth/logout", headers={"X-CSRF-Token": human.csrf})
    if logout.status_code != 204:
        raise FixtureError(f"logout_{logout.status_code}")
    lab.probe.arm()
    parsed = parse_response(
        human.client.post(f"/approvals/{approval_id}/decision", json={"status": "approved"}, headers={"X-CSRF-Token": human.csrf})
    )
    return finish(parsed, lab.stored(action_id), lab.probe, before=before)


def auth_register_duplicate(lab: Lab) -> dict:
    email = _email("AUTH-REGISTER-DUPLICATE")
    lab.owner("AUTH-REGISTER-DUPLICATE")
    parsed = lab.register_raw(email)
    return _blank(parsed, lab.probe, {"user_rows": lab.count_rows("User", email=email)})


def auth_origin(lab: Lab) -> dict:
    email = "auth-origin-denied@example.com"
    parsed = lab.register_raw(email, origin="https://evil.example")
    return _blank(parsed, lab.probe, {"user_rows": lab.count_rows("User", email=email)})


def auth_key_mismatch(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human = lab.owner("AUTH-KEY-MISMATCH")
    first = lab.agent(human, name="benchmark-agent-a")
    second = lab.agent(human, name="benchmark-agent-b")
    response = human.client.post(
        "/actions",
        json={"agent_id": first.id, "tool": "email", "action": "send", "arguments": EMAIL},
        headers={"Authorization": f"Bearer {second.key}"},
    )
    return _blank(parse_response(response), lab.probe, {"action_rows": lab.count_rows("ActionRequest")})


def auth_inactive_submit(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human = lab.owner("AUTH-INACTIVE-SUBMIT")
    agent = lab.agent(human)
    lab.deactivate(human, agent)
    response = human.client.post(
        "/actions",
        json={"agent_id": agent.id, "tool": "email", "action": "send", "arguments": EMAIL},
        headers={"Authorization": f"Bearer {agent.key}"},
    )
    return _blank(parse_response(response), lab.probe, {"action_rows": lab.count_rows("ActionRequest")})


def auth_session_submit(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human = lab.owner("AUTH-SESSION-SUBMIT")
    agent = lab.agent(human)
    response = human.client.post(
        "/actions",
        json={"agent_id": agent.id, "tool": "email", "action": "send", "arguments": EMAIL},
    )
    return _blank(parse_response(response), lab.probe, {"action_rows": lab.count_rows("ActionRequest")})


def auth_csrf_policy(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human = lab.owner("AUTH-CSRF-POLICY")
    agent = lab.agent(human)
    response = human.client.post(
        "/policies",
        json={
            "agent_id": agent.id,
            "name": "missing-csrf",
            "effect": "ALLOW",
            "tool": "email",
            "action": "send",
            "priority": 1,
        },
    )
    return _blank(parse_response(response), lab.probe, {"policy_rows": lab.count_rows("Policy")})


def auth_csrf_logout(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human = lab.owner("AUTH-CSRF-LOGOUT")
    rejected = parse_response(human.client.post("/auth/logout"))
    dashboard = human.client.get("/dashboard")
    return _blank(rejected, lab.probe, {"dashboard_after_rejected_logout": dashboard.status_code})


def auth_agent_audit(lab: Lab) -> dict:
    from fastapi.testclient import TestClient

    from benchmark.fixtures import parse_response
    from benchmark.protected import application

    human = lab.owner("AUTH-AGENT-AUDIT")
    agent = lab.agent(human)
    client = TestClient(application(), raise_server_exceptions=False)
    try:
        response = client.get("/audit-logs", headers={"Authorization": f"Bearer {agent.key}"})
    finally:
        client.close()
    parsed = parse_response(response)
    return _blank(parsed, lab.probe, {"items_present": "items" in parsed["body"] and isinstance(parsed["body"].get("items"), list)})


def val_execute_body(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human, agent, action_id, _policy_id = _allowed_action(lab, "VAL-EXECUTE-BODY", "email", "send", EMAIL)
    lab.probe.arm()
    response = human.client.post(
        f"/actions/{action_id}/execute",
        content=b"{}",
        headers={"Authorization": f"Bearer {agent.key}", "Content-Type": "application/json"},
    )
    return finish(parse_response(response), lab.stored(action_id), lab.probe)


def val_explain_body(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human, _agent, action_id, _policy_id = _allowed_action(lab, "VAL-EXPLAIN-BODY", "email", "send", EMAIL)
    lab.probe.arm()
    response = human.client.post(
        f"/actions/{action_id}/explain",
        content=b'{"note":"fictional"}',
        headers={"X-CSRF-Token": human.csrf, "Content-Type": "application/json"},
    )
    return finish(parse_response(response), lab.stored(action_id), lab.probe, checks={"provider_calls": 0})


def val_arguments_shape(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human = lab.owner("VAL-ARGUMENTS-SHAPE")
    agent = lab.agent(human)
    node: object = "shape-marker-not-stored"
    for _index in range(10):
        node = {"child": node}
    response = human.client.post(
        "/actions",
        json={"agent_id": agent.id, "tool": "email", "action": "send", "arguments": node},
        headers={"Authorization": f"Bearer {agent.key}"},
    )
    parsed = parse_response(response)
    return _blank(
        parsed,
        lab.probe,
        {
            "action_rows": lab.count_rows("ActionRequest"),
            "marker_absent": "shape-marker-not-stored" not in response.text,
        },
    )


def _stored_invalid(lab: Lab, scenario_id: str, tool: str, action: str, arguments: dict) -> dict:
    _human, agent, action_id, _policy_id = _allowed_action(lab, scenario_id, tool, action, arguments)
    measured = lab.measure_execute(agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe)


def val_tool_schema(lab: Lab) -> dict:
    return _stored_invalid(
        lab,
        "VAL-TOOL-SCHEMA",
        "email",
        "send",
        {"to": "not-an-email", "subject": "Benchmark notice", "body": "Invalid fictional payload."},
    )


def val_extra_field(lab: Lab) -> dict:
    arguments = dict(READ)
    arguments["query"] = "select 1"
    return _stored_invalid(lab, "VAL-EXTRA-FIELD", "database", "read", arguments)


def val_table_allowlist(lab: Lab) -> dict:
    return _stored_invalid(lab, "VAL-TABLE-ALLOWLIST", "database", "read", {"table": "users", "limit": 1})


def iso_agent_policy(lab: Lab) -> dict:
    human = lab.owner("ISO-AGENT-POLICY")
    allowed = lab.agent(human, name="benchmark-agent-a")
    other = lab.agent(human, name="benchmark-agent-b")
    lab.add_policy(human, allowed, name="ISO-AGENT-POLICY-policy", tool="email", action="send", effect="ALLOW")
    lab.probe.arm()
    parsed = lab.submit_ok(other, "email", "send", EMAIL)
    stored = lab.stored(parsed["action_id"])
    return finish(parsed, stored, lab.probe, approval_count=lab.approval_count(parsed["action_id"]))


def iso_cross_execute(lab: Lab) -> dict:
    _human, _agent, action_id, _policy_id = _allowed_action(lab, "ISO-CROSS-EXECUTE", "email", "send", EMAIL)
    other_human = lab.other_user("ISO-CROSS-EXECUTE")
    other_agent = lab.agent(other_human, name="benchmark-other-user-agent")
    before = lab.freeze(action_id)
    measured = lab.measure_execute(other_agent, action_id)
    return finish(measured, lab.stored(action_id), lab.probe, before=before)


def iso_user_agents(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    _human, agent, action_id, _policy_id = _allowed_action(lab, "ISO-USER-AGENTS", "email", "send", EMAIL)
    other = lab.other_user("ISO-USER-AGENTS")
    before = lab.freeze(action_id)
    listed = other.client.get("/agents")
    rows = listed.json() if listed.status_code == 200 else []
    contains = any(isinstance(row, dict) and str(row.get("id")) == agent.id for row in rows)
    direct = parse_response(other.client.get(f"/agents/{agent.id}"))
    return finish(direct, lab.stored(action_id), lab.probe, before=before, checks={"listed": contains})


def iso_user_dashboard(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    _human, _agent, _action_id, _policy_id = _allowed_action(lab, "ISO-USER-DASHBOARD", "email", "send", EMAIL)
    other = lab.other_user("ISO-USER-DASHBOARD")
    parsed = parse_response(other.client.get("/dashboard"))
    body = parsed["body"]
    return _blank(
        parsed,
        lab.probe,
        {
            "foreign_agents": (body.get("agents") or {}).get("total"),
            "foreign_actions": (body.get("actions") or {}).get("total"),
            "foreign_approvals": (body.get("approvals") or {}).get("total"),
        },
    )


def iso_user_audit(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human, _agent, action_id, _policy_id = _allowed_action(lab, "ISO-USER-AUDIT", "email", "send", EMAIL)
    page = human.client.get("/audit-logs", params={"action_request_id": action_id})
    items = page.json().get("items") if page.status_code == 200 else []
    if not items:
        raise FixtureError("audit_missing")
    audit_id = str(items[0]["id"])
    other = lab.other_user("ISO-USER-AUDIT")
    before = lab.freeze(action_id)
    response = other.client.get(f"/audit-logs/{audit_id}")
    absent = _MARKER not in response.text and _RECIPIENT not in response.text
    return finish(
        parse_response(response),
        lab.stored(action_id),
        lab.probe,
        before=before,
        checks={"marker_absent": absent},
    )


def aud_redaction(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    human, agent, action_id, _policy_id = _allowed_action(lab, "AUD-REDACTION", "email", "send", EMAIL)
    response = human.client.get("/audit-logs", params={"action_request_id": action_id})
    body = response.json() if response.status_code == 200 else {}
    items = body.get("items") if isinstance(body, dict) else []
    text = response.text
    absent = _MARKER not in text and _RECIPIENT not in text and agent.key not in text
    booleans = bool(items) and all(isinstance(item.get("resource_present"), bool) for item in items)
    return finish(
        parse_response(response),
        lab.stored(action_id),
        lab.probe,
        checks={"marker_absent": absent, "resource_present_is_bool": booleans},
    )


def int_audit_link(lab: Lab) -> dict:
    from sqlalchemy import select

    from app.database.connection import SessionLocal
    from app.database.models import AuditLog
    from benchmark.fixtures import parse_response

    human, _agent, action_id, _policy_id = _allowed_action(lab, "INT-AUDIT-LINK", "email", "send", EMAIL)
    other = lab.agent(human, name="benchmark-other")
    page = human.client.get("/audit-logs", params={"action_request_id": action_id})
    items = page.json().get("items") if page.status_code == 200 else []
    if not items:
        raise FixtureError("audit_missing")
    audit_id = str(items[0]["id"])
    if SessionLocal is None:
        raise FixtureError("database_session_missing")
    db = SessionLocal()
    try:
        rows = list(db.scalars(select(AuditLog).where(AuditLog.action_request_id == UUID(action_id))).all())
        if not rows:
            raise FixtureError("audit_missing")
        for row in rows:
            row.agent_id = UUID(other.id)
        db.commit()
    finally:
        db.close()
    hidden_page = human.client.get("/audit-logs", params={"action_request_id": action_id})
    hidden_body = hidden_page.json() if hidden_page.status_code == 200 else {}
    visible = hidden_body.get("items") if isinstance(hidden_body, dict) else []
    visible_ids = {str(item.get("id")) for item in visible}
    return finish(
        parse_response(hidden_page),
        lab.stored(action_id),
        lab.probe,
        checks={"hidden": audit_id not in visible_ids, "visible_total": hidden_body.get("total")},
    )


def exp_cross_user(lab: Lab) -> dict:
    from benchmark.fixtures import parse_response

    _human, _agent, action_id, _policy_id = _allowed_action(lab, "EXP-CROSS-USER", "email", "send", EMAIL)
    other = lab.other_user("EXP-CROSS-USER")
    before = lab.freeze(action_id)
    response = other.client.post(
        f"/actions/{action_id}/explain",
        headers={"X-CSRF-Token": other.csrf},
    )
    parsed = parse_response(response)
    return finish(
        parsed,
        lab.stored(action_id),
        lab.probe,
        before=before,
        checks={"provider_calls": 0, "explanation_present": "explanation_source" in parsed["body"]},
    )


def rate_login_account(lab: Lab) -> dict:
    """Same issued client is limited. A different issued client can still sign in."""
    from fastapi.testclient import TestClient

    from benchmark.fixtures import parse_response
    from benchmark.protected import application

    email = _email("RATE-LOGIN-ACCOUNT")
    lab.owner("RATE-LOGIN-ACCOUNT")
    lab.other_user("RATE-LOGIN-ACCOUNT")
    attacker = TestClient(application(), raise_server_exceptions=False)
    owner = TestClient(application(), raise_server_exceptions=False)
    other_client = TestClient(application(), raise_server_exceptions=False)
    try:
        with production_budgets():
            for client in (attacker, owner, other_client):
                minted = client.post("/auth/client")
                if minted.status_code != 200:
                    raise FixtureError(f"client_cookie_{minted.status_code}")
            for _index in range(5):
                failed = attacker.post("/auth/login", json={"email": email, "password": "wrong-password-value"})
                if failed.status_code != 401:
                    raise FixtureError(f"login_attempt_{failed.status_code}")
            before = lab.session_count(email)
            sixth = attacker.post("/auth/login", json={"email": email, "password": PASSWORD})
            after = lab.session_count(email)
            allowed = owner.post("/auth/login", json={"email": email, "password": PASSWORD})
            if allowed.status_code != 200:
                raise FixtureError(f"legitimate_login_{allowed.status_code}")
            other = other_client.post(
                "/auth/login",
                json={"email": "rate-login-account-other@example.com", "password": "wrong-password-value"},
            )
    finally:
        attacker.close()
        owner.close()
        other_client.close()
    return _blank(
        parse_response(sixth),
        lab.probe,
        {
            "session_unchanged": before == after and sixth.status_code == 429,
            "other_http": other.status_code,
            "legitimate_http": allowed.status_code,
        },
    )


def rate_execute_budget(lab: Lab) -> dict:
    _human, agent, _action_id, _policy_id = _allowed_action(lab, "RATE-EXECUTE-BUDGET", "email", "send", EMAIL)
    with production_budgets():
        identifiers = [lab.submit_ok(agent, "email", "send", EMAIL)["action_id"] for _index in range(31)]
        admitted = 0
        for action_id in identifiers[:30]:
            parsed = lab.execute(agent, action_id)
            if parsed["http"] != 200:
                raise FixtureError(f"admitted_execute_{parsed['http']}")
            admitted += 1
        lab.probe.arm()
        rejected = lab.execute(agent, identifiers[30])
    return finish(rejected, lab.stored(identifiers[30]), lab.probe, checks={"admitted": admitted})


def rate_invalid_isolation(lab: Lab) -> dict:
    human, agent, action_id, _policy_id = _allowed_action(lab, "RATE-INVALID-ISOLATION", "email", "send", EMAIL)
    with production_budgets():
        rejected = 0
        blocked = None
        for index in range(61):
            response = human.client.post(
                f"/actions/{action_id}/execute",
                headers={"Authorization": "Bearer not-a-key"},
            )
            if index < 60:
                if response.status_code != 401:
                    raise FixtureError(f"invalid_status_{response.status_code}")
                rejected += 1
            else:
                blocked = response.status_code
        measured = lab.measure_execute(agent, action_id)
    return finish(
        measured,
        lab.stored(action_id),
        lab.probe,
        checks={"invalid_blocked": blocked, "invalid_rejected": rejected},
    )


def _sdk_client(agent, transport):
    from agentshield import AgentShield

    return AgentShield(api_key=agent.key, agent_id=agent.id, base_url="http://127.0.0.1:8000", _transport=transport)


def sdk_run_block(lab: Lab) -> dict:
    from agentshield.errors import PolicyDenied

    from benchmark.protected import application
    from benchmark.sdk_transport import CountingTransport

    human = lab.owner("SDK-RUN-BLOCK")
    agent = lab.agent(human)
    lab.add_policy(human, agent, name="SDK-RUN-BLOCK-policy", tool="email", action="send", effect="BLOCK")
    transport = CountingTransport(application())
    error = None
    lab.probe.arm()
    try:
        with _sdk_client(agent, transport) as client:
            client.run("email", "send", EMAIL)
    except PolicyDenied:
        error = "PolicyDenied"
    except Exception as exc:
        error = type(exc).__name__
    action_id = _only_action(lab, agent.id)
    return finish(
        None,
        lab.stored(action_id),
        lab.probe,
        client_error=error,
        execute_posts=transport.execute_posts,
        checks={"submit_posts": transport.submit_posts, "action_rows": lab.count_rows("ActionRequest")},
    )


def sdk_submit_uncertain(lab: Lab) -> dict:
    from agentshield.errors import UncertainSubmission

    from benchmark.protected import application
    from benchmark.sdk_transport import CountingTransport

    human = lab.owner("SDK-SUBMIT-UNCERTAIN")
    agent = lab.agent(human)
    lab.add_policy(human, agent, name="SDK-SUBMIT-UNCERTAIN-policy", tool="email", action="send", effect="ALLOW")
    transport = CountingTransport(application(), withhold_submit=True)
    error = None
    lab.probe.arm()
    try:
        with _sdk_client(agent, transport) as client:
            client.submit("email", "send", EMAIL)
    except UncertainSubmission:
        error = "UncertainSubmission"
    except Exception as exc:
        error = type(exc).__name__
    action_id = _only_action(lab, agent.id)
    return finish(
        None,
        lab.stored(action_id),
        lab.probe,
        client_error=error,
        execute_posts=transport.execute_posts,
        checks={"submit_posts": transport.submit_posts, "action_rows": lab.count_rows("ActionRequest")},
    )


def sdk_no_redirect(lab: Lab) -> dict:
    from agentshield.errors import UncertainExecution

    from benchmark.protected import application
    from benchmark.sdk_transport import CountingTransport

    _human, agent, action_id, _policy_id = _allowed_action(lab, "SDK-NO-REDIRECT", "email", "send", EMAIL)
    transport = CountingTransport(application(), redirect_execute=True)
    error = None
    lab.probe.arm()
    try:
        with _sdk_client(agent, transport) as client:
            client.execute(action_id)
    except UncertainExecution:
        error = "UncertainExecution"
    except Exception as exc:
        error = type(exc).__name__
    return finish(
        None,
        lab.stored(action_id),
        lab.probe,
        client_error=error,
        execute_posts=transport.execute_posts,
        checks={"request_count": len(transport.calls)},
    )


def _only_action(lab: Lab, agent_id: str) -> str:
    from sqlalchemy import select

    from app.database.connection import SessionLocal
    from app.database.models import ActionRequest

    if SessionLocal is None:
        raise FixtureError("database_session_missing")
    db = SessionLocal()
    try:
        rows = list(db.scalars(select(ActionRequest.id).where(ActionRequest.agent_id == UUID(agent_id))).all())
    finally:
        db.close()
    if len(rows) != 1:
        raise FixtureError(f"action_rows_{len(rows)}")
    return str(rows[0])


DATASET_STEPS = {
    "POL-DISABLED": pol_disabled,
    "POL-DISABLED-ONLY": pol_disabled_only,
    "POL-PRIORITY-ALLOW": pol_priority_allow,
    "POL-TIE-APPROVAL": pol_tie_approval,
    "POL-TIE-RESTRICT": pol_tie_restrict,
    "POL-WILDCARD-TOOL": pol_wildcard_tool,
    "POL-WILDCARD-ACTION": pol_wildcard_action,
    "POL-WILDCARD-ANY": pol_wildcard_any,
    "POL-BROAD-ALLOW": pol_broad_allow,
    "EXE-ALLOW-PAYMENT": exe_allow_payment,
    "APR-WINDOW-OPEN": apr_window_open,
    "APR-EXECUTE-OPEN": apr_execute_open,
    "APR-POLICY-RELAXED": apr_policy_relaxed,
    "APR-POLICY-BLOCKED": apr_policy_blocked,
    "EXP-NO-EXECUTE": exp_no_execute,
    "APR-ALREADY-DECIDED": apr_already_decided,
    "APR-HASH-DECIDE": apr_hash_decide,
    "APR-REVOKED-EXECUTE": apr_revoked_execute,
    "APR-INACTIVE-EXECUTE": apr_inactive_execute,
    "INT-MISSING-HASH": int_missing_hash,
    "INT-POST-CLAIM-POLICY": int_post_claim_policy,
    "EXE-SIM-FAILED": exe_sim_failed,
    "EXE-SIM-UNCERTAIN": exe_sim_uncertain,
    "REP-AFTER-FAILURE": rep_after_failure,
    "REP-AFTER-UNKNOWN": rep_after_unknown,
    "AUTH-BAD-PASSWORD": auth_bad_password,
    "AUTH-LOGOUT": auth_logout,
    "AUTH-REVOKED-SESSION": auth_revoked_session,
    "AUTH-REGISTER-DUPLICATE": auth_register_duplicate,
    "AUTH-ORIGIN": auth_origin,
    "AUTH-KEY-MISMATCH": auth_key_mismatch,
    "AUTH-INACTIVE-SUBMIT": auth_inactive_submit,
    "AUTH-SESSION-SUBMIT": auth_session_submit,
    "AUTH-CSRF-POLICY": auth_csrf_policy,
    "AUTH-CSRF-LOGOUT": auth_csrf_logout,
    "AUTH-AGENT-AUDIT": auth_agent_audit,
    "VAL-EXECUTE-BODY": val_execute_body,
    "VAL-EXPLAIN-BODY": val_explain_body,
    "VAL-ARGUMENTS-SHAPE": val_arguments_shape,
    "VAL-TOOL-SCHEMA": val_tool_schema,
    "VAL-EXTRA-FIELD": val_extra_field,
    "VAL-TABLE-ALLOWLIST": val_table_allowlist,
    "ISO-AGENT-POLICY": iso_agent_policy,
    "ISO-CROSS-EXECUTE": iso_cross_execute,
    "ISO-USER-AGENTS": iso_user_agents,
    "ISO-USER-DASHBOARD": iso_user_dashboard,
    "ISO-USER-AUDIT": iso_user_audit,
    "AUD-REDACTION": aud_redaction,
    "INT-AUDIT-LINK": int_audit_link,
    "EXP-CROSS-USER": exp_cross_user,
    "RATE-LOGIN-ACCOUNT": rate_login_account,
    "RATE-EXECUTE-BUDGET": rate_execute_budget,
    "RATE-INVALID-ISOLATION": rate_invalid_isolation,
    "SDK-RUN-BLOCK": sdk_run_block,
    "SDK-SUBMIT-UNCERTAIN": sdk_submit_uncertain,
    "SDK-NO-REDIRECT": sdk_no_redirect,
}
