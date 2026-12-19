# Phase 10 smoke tests

Do not run these tests against production until the Phase 10 runbook reaches live verification and the owner approves that step. Use dedicated fictional accounts and agents. Stay within normal admission limits. Do not run the full regression suite, a saturation test, or a concurrency stress benchmark against production.

These fixtures match the committed API, policy contract, and simulators.

## Distinguishing outcomes

- A malformed management request is HTTP 422 and does not store a policy.
- A submitted action with arguments the simulator rejects is HTTP 201 with `decision` `BLOCK` when a version 2 policy exists for that tool and action. That is an authorization block, not a stored allow.
- A well-formed request that matches no allowing policy is HTTP 201 with `decision` `BLOCK`.
- Execution of a blocked action is HTTP 403 and does not call the simulator.
- A missing policy revision is HTTP 422. A stale revision is HTTP 409.

A version 2 `ALLOW` that does not match does not narrow a broader legacy `ALLOW`. Use a separate agent for each negative test. Do not place a legacy tool `ALLOW` on the same agent as a conditional `ALLOW` that is supposed to deny a nonmatching request.

Payment `amount` is an integer from 1 through 1000000. `currency` is three uppercase letters. `recipient` is an optional label of 1 to 64 characters from letters, digits, period, underscore, and hyphen. Database `table` is `customers` or `orders`. Database `limit` is an integer from 1 through 5. A policy condition may use `limit` `lte` 5. A submitted `limit` of 10 is rejected by the simulator and is not a valid matching read.

An email-domain condition value is `{"domain":"example.com","include_subdomains":false}`. A path prefix must already be a canonical relative path such as `reports`. File checks are lexical.

Human mutations need the session cookie and `X-CSRF-Token`. Agent calls need `Authorization: Bearer`.

## Infrastructure

- Direct backend `GET /health` returns HTTP 200 and `{"status":"ok","service":"agentshield-api"}`.
- Direct backend `GET /ready` returns HTTP 200 and `{"status":"ready"}`.
- Proxied `GET /api/health` and `GET /api/ready` return those same bodies.
- The frontend loads from the Vercel origin.
- `agentshield_session` is HttpOnly, Secure, and SameSite=Lax. `agentshield_csrf` is present after sign-in.

## Authentication

Register or sign in one fictional account. An incorrect password returns HTTP 401 with `Invalid email or password.` Sign-out is `POST /auth/logout` with CSRF and returns HTTP 204. A policy create without `X-CSRF-Token` returns HTTP 403 with `CSRF token is missing or invalid.`

## Authorization agents

Create one agent per group.

Default deny, no policies. Replace `AGENT_ID` with that agent's id:

```json
{"agent_id":"AGENT_ID","tool":"payments","action":"charge","arguments":{"amount":50,"currency":"USD","recipient":"allowed-recipient"}}
```

Expect HTTP 201 and `decision` `BLOCK`.

Payment amount agent. Create:

```json
{
  "agent_id": "AGENT_ID",
  "name": "amount-allow",
  "tool": "payments",
  "action": "charge",
  "effect": "ALLOW",
  "semantics_version": 2,
  "conditions": [
    {"field": "amount", "operator": "lte", "value": 100},
    {"field": "currency", "operator": "eq", "value": "USD"}
  ]
}
```

- `{"amount":50,"currency":"USD"}` expects `ALLOW`
- `{"amount":500,"currency":"USD"}` expects `BLOCK`
- `{"amount":0,"currency":"USD"}` expects `BLOCK` because the simulator rejects the amount

Recipient agent. Create a version 2 `BLOCK` when `recipient` `eq` `blocked-recipient`, and a version 2 `ALLOW` when `recipient` `eq` `allowed-recipient`. Do not add a legacy payments allow.

- recipient `allowed-recipient` expects `ALLOW`
- recipient `blocked-recipient` expects `BLOCK`
- a missing recipient expects `BLOCK`

Email agent. Create:

```json
{
  "agent_id": "AGENT_ID",
  "name": "email-domain",
  "tool": "email",
  "action": "send",
  "effect": "ALLOW",
  "semantics_version": 2,
  "conditions": [
    {"field": "to", "operator": "email_domain", "value": {"domain": "example.com", "include_subdomains": false}}
  ]
}
```

- `person@example.com` expects `ALLOW`
- `person@other.example` expects `BLOCK`
- `person@mail.example.com` expects `BLOCK`

File agent. Create a version 2 `ALLOW` when `path` `path_prefix` is `reports`.

- `reports/q1.csv` expects `ALLOW`
- `secrets/keys.txt` expects `BLOCK`
- `reports-archive/q1.csv` expects `BLOCK`

Database agent. Create:

```json
{
  "agent_id": "AGENT_ID",
  "name": "orders-read",
  "tool": "database",
  "action": "read",
  "effect": "ALLOW",
  "semantics_version": 2,
  "conditions": [
    {"field": "table", "operator": "eq", "value": "orders"},
    {"field": "limit", "operator": "lte", "value": 5}
  ]
}
```

- `{"table":"orders","limit":5}` expects `ALLOW`
- `{"table":"customers","limit":1}` expects `BLOCK`
- `{"table":"orders","limit":10}` expects `BLOCK` because the simulator accepts only 1 through 5

## Approval and execution

On a separate agent, create a version 2 `REQUIRE_APPROVAL` policy for `payments` `charge` with amount `lte` 100. Submit a matching payment. Expect `REQUIRE_APPROVAL` and `pending_approval`. Execution before approval returns HTTP 409 with `This action is waiting for approval.` and does not call the simulator. Approve as the owner with `{"status":"approved"}`. Execute once and expect HTTP 200 with `simulated` true. Execute again and expect HTTP 409 with `This action cannot be executed again.`

Submit a blocked action on the default-deny agent and attempt execution. Expect HTTP 403 and no simulator result.

For policy tightening, create a matching approval request, then change the policy to `BLOCK` with the loaded revision before execution. Execution must be refused.

Expected audit events include `action_requested`, `action_decided`, `approval_decided`, `execution_claimed`, `execution_succeeded`, `execution_prevented`, and `execution_replayed`.

## Policy management

A newly created policy starts at revision 1. Update it with that revision and expect a higher revision. Repeat the update with the old revision and expect HTTP 409 with `The policy changed before this update was saved.` Omit `expected_revision` and expect HTTP 422 with `Send the policy revision with this update.`

The collection-limit check requires explicit approval, a dedicated disposable agent, and paced creates. Create 100 policies. The 101st create must return HTTP 422 with `This agent already has 100 policies.` Do not create those records without that approval.

## Evidence

Download the original evidence files and confirm the published checksums. Download the argument, recipient, and adversarial benchmark files. Confirm the Security Evaluation page keeps those sets separate and does not present one combined security percentage.
