# AgentShield frontend API contract

This document describes the HTTP API implemented in the backend today. It is the contract for the human dashboard and for agent-side calls. It does not describe planned endpoints.

## Local development

- API base URL: `http://localhost:8000`
- Swagger UI: `http://localhost:8000/docs`
- Health check: `GET /health` returns `{"status": "ok", "service": "agentshield-api"}`. It does not check the database.

The default CORS origin is `http://localhost:3000`. Browser requests that send cookies must use `credentials: "include"`.

## Two kinds of caller

Human session cookies are for the dashboard and management APIs: agents, policies, approvals, audit logs, the dashboard, and human action reads.

Agent API keys are for agent-side calls: `POST /actions`, `GET /actions/{action_id}/status`, and `POST /actions/{action_id}/execute`. Send the key as `Authorization: Bearer <api_key>`. Do not use an agent API key as the browser dashboard login. Those human endpoints ignore the bearer key and return **401** when the session cookie is missing. A human session cookie alone cannot call the agent status route.

## Session cookies and CSRF

Registration and login set two cookies:

- `agentshield_session` is HttpOnly. The browser sends it back. JavaScript cannot read it.
- `agentshield_csrf` is readable. The response body also returns `csrf_token`. Send that value on later human changes as the `X-CSRF-Token` header.

Human mutations require a valid session and a matching CSRF token. Those routes are agent create and update, credential rotation and revocation, policy create, update, and delete, approval decisions, action explanations, and logout.

Human reads do not require the CSRF header. Those routes are agent and policy lists, approval reads, action reads, audit reads, and the dashboard.

If the browser sends an `Origin` header on registration or login, it must match `CORS_ORIGINS`. A missing `Origin` is allowed for non-browser clients. A disallowed origin returns **403** before a session is created.

Local development uses `SameSite=lax` and does not set the `Secure` flag. `SameSite=none` is accepted only when `ENVIRONMENT` is `production`, which also sets `Secure`. CORS is not the CSRF defense. The session cookie stays HttpOnly. Do not copy it into `localStorage`.

The deployed production layout is a same-origin Vite proxy: the browser talks only to the Vercel origin, and `frontend/api/index.js` calls Render. Use `COOKIE_SAMESITE=lax`, `Secure` cookies, and an empty CORS list because the browser never calls Render directly. Production acceptance exercised this layout in a browser.

The proxy forwards the browser `Cookie` header to Render and forwards `Authorization`, `Content-Type`, and `X-CSRF-Token`. Register and login return two `Set-Cookie` headers, one for `agentshield_session` and one for `agentshield_csrf`. The proxy must forward each `Set-Cookie` separately. Joining them into one header drops or corrupts a cookie. It also forwards later `Set-Cookie` headers from logout.

After a refresh, the login JSON is gone. JavaScript reads `agentshield_csrf` from `document.cookie` and sends that value as `X-CSRF-Token`. The session cookie stays HttpOnly, so JavaScript cannot read it and the browser attaches it on its own. Do not copy either cookie into `localStorage`. The readable cookie is the CSRF token, not the session secret. The server accepts a mutation only when the header, the cookie, and the stored session hash all match.

A missing, expired, or revoked session returns **401**. Logout is `POST /auth/logout` with the CSRF header and returns **204**, which clears both cookies. Human mutations are agent create and update, credential rotation and revocation, policy create, update, and delete, approval decisions, action explanations, and logout.

A direct browser call from Vercel to Render is a cross-site request. It needs `COOKIE_SAMESITE=none`, `Secure` cookies, and an explicit `https://` origin in `CORS_ORIGINS`. The CSRF cookie is set on the Render host, so JavaScript on the Vercel host cannot read it. The frontend must keep the `csrf_token` from the login JSON. Third-party cookie blocking can drop the session cookie on that cross-site call. Do not turn CSRF off to avoid that. This direct layout is not the recommended Milestone 19 deployment.

## Login

`POST /auth/register` with JSON `{"email", "name", "password"}` returns **201**. `POST /auth/login` with `{"email", "password"}` returns **200**. Both return:

```json
{
  "user": {
    "id": "8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60",
    "email": "owner@example.com",
    "name": "Owner",
    "status": "active"
  },
  "csrf_token": "csrf-token-from-the-response"
}
```

The password is never returned. Login **401** means the email or password did not match an active account. Register **409** means the email is already registered. `POST /auth/logout` requires CSRF and returns **204**.

```javascript
const response = await fetch("http://localhost:8000/auth/login", {
  method: "POST",
  credentials: "include",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    email: "owner@example.com",
    password: "replace-with-the-account-password",
  }),
});
const session = await response.json();
const csrfToken = session.csrf_token;
```

Use `csrfToken` for mutations in the current page. After a refresh, read `agentshield_csrf` from `document.cookie` instead. Do not put the session cookie into JavaScript or `localStorage`.

## Limits, size, and safe errors

The API limits requests inside one backend process. The limit resets when that process restarts and is not shared across workers or instances. A limited request returns **429** with `Retry-After` set to a whole number of seconds and `Cache-Control: no-store`. The body is `{"detail":"Too many requests. Try again later."}`. Show that as a limit, not as a wrong password or a failed execution. Do not sleep for a `Retry-After` value that was not produced by this API, and do not retry `POST /actions` or `POST /actions/{id}/execute` automatically.

A body larger than 64 KiB returns **413** before the route runs. `POST /actions/{id}/execute` and `POST /actions/{id}/explain` reject a body larger than 1,024 bytes. A non-empty execute or explain body that is under that cap still returns **422**, because those routes do not accept a body. Unsupported `Content-Encoding` returns **415**. Validation errors return **422** and do not include the rejected value.

`resource` is at most 2,048 characters. A policy or agent `description` and an approval `comment` are at most 2,048 characters. `arguments` must be JSON, at most 32 KiB when serialized, at most 8 levels deep, and at most 64 fields or items in one object or array. An oversize value is rejected. It is not shortened before the policy decision or the request hash.

List routes keep a JSON array. They accept `limit` (default 50, maximum 100), `offset` (default 0, maximum 10000), and `cursor`. `offset` above 10000 is rejected so a request cannot scan an unbounded prefix. When a page is full, `X-Next-Cursor` continues from the last row and reaches records past that offset cap. Send `cursor` without `offset`. The headers `X-Total-Count`, `X-Limit`, and `X-Offset` still describe the match. This applies to agent actions, agents, credentials, policies, approvals, and the audit list. Ordering is stable, with the record id as the tie-breaker. Audit responses stay an object with `items`, `total`, `limit`, and `offset`.

Validation errors return field location, a safe message, and an error type. They do not include the rejected password, token, or argument text. A malformed, unknown, or revoked API key returns the same **401** `Invalid API key.` A bad or revoked session returns **401** `Invalid session.` Those failures use separate process budgets and do not spend an authenticated user's or agent's quota. Logout and credential revocation stay available to a valid session.

Production responses include `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, and `Cache-Control: no-store` when the route did not set a cache header. Production also sends `Strict-Transport-Security`. That assumes the Render or Vercel edge terminates HTTPS. The API does not trust `X-Forwarded-Proto`. `/docs` and `/openapi.json` are off in production unless `API_DOCS_ENABLED=true`. `/health` remains unauthenticated and does not check the database or Gemini. Credentialed CORS allows `GET`, `POST`, `PATCH`, `DELETE`, and `OPTIONS`, and the headers `Authorization`, `Content-Type`, and `X-CSRF-Token`. Exposed headers include `Retry-After`, `X-Total-Count`, `X-Limit`, `X-Offset`, and `X-Next-Cursor`. An origin that is not listed is not reflected.

`execution_result` on a successful execute response, a replay or recovery **409**, a human action read, and an agent status read contains only an allowlisted `outcome` and, for a successful database read, an integer `row_count`. Unexpected stored fields are omitted. Invalid stored data becomes `{"outcome":"unrecognized"}` and is not reported as success.

Registration still returns **409** when the email exists. The login and registration limits reduce how fast that can be probed. They do not remove the ability to tell whether an email is registered.

The process-local budgets are: login 5 attempts per issued client and 30 password verifications for the process each minute; 5 recent failures lock that client for 10 minutes; 12 password verifications per normalized email in 10 minutes, released when the password is correct; after that budget is spent, only a browser that already authenticated as that email can use 3 further attempts; client-cookie issuance is 30 per process each minute; registration 5 per normalized email and 30 for the process each minute; credential creation 10 per user each hour; agent creation 20 per user each hour; action submission 60 per agent and 300 for the process each minute; execution 30 per agent and 150 for the process each minute; status reads 120 per agent each minute; approval decisions 60 per user each minute; policy and agent-status changes 60 per user each minute; human reads 60 per user and 600 for the process each minute; explanations 30 per user each minute, in addition to the Gemini limiter; invalid API keys 60 for the process each minute. At most 4 password hashes run at once. A request that cannot start a hash does not keep its login reservation. Logout and credential revocation are not limited. Invalid API keys do not consume an agent's execution budget. Login attempts are reserved before the password hash is checked. `POST /auth/client` sets an HttpOnly `agentshield_client` cookie. A missing or forged cookie shares one anonymous bucket. `X-Forwarded-For` and `X-Real-IP` are not client identities. A **429** body is `Too many requests. Try again later.` and includes `Retry-After`. It does not name the account or the limiter key. Invalid credentials stay `Invalid email or password.`

## Agents and credentials

All of these routes use the human session. Changes also require `X-CSRF-Token`.

| Method and path | Success | Notes |
|---|---|---|
| `POST /agents` | 201 | Body: `name`, optional `description`, optional `status` |
| `GET /agents` | 200 | This user's agents |
| `GET /agents/{agent_id}` | 200 | 404 when missing or owned by someone else |
| `PATCH /agents/{agent_id}` | 200 | Body: `{"status": "active"}` or `{"status": "inactive"}` |
| `GET /agents/{agent_id}/credentials` | 200 | Key id and hint only |
| `POST /agents/{agent_id}/credentials` | 201 | Returns a new `api_key` once |
| `POST /agents/{agent_id}/credentials/{credential_id}/revoke` | 200 | That key then returns 401 |

`AgentRead` is `id`, `name`, `description`, `status`, `created_at`, `updated_at`. Creation also returns `api_key`, `credential_id`, and `key_hint` once. Store the API key in the agent runtime, not in the browser dashboard.

## Policies

Human session. Create, update, and delete require CSRF.

| Method and path | Success |
|---|---|
| `POST /policies` | 201 |
| `GET /policies/{agent_id}` | 200 |
| `PATCH /policies/{policy_id}` | 200 |
| `DELETE /policies/{policy_id}` | 204 |

Create body: `agent_id`, `name`, optional `description`, optional `tool`, optional `action`, `effect` (`ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL`), optional `priority` (default 100), optional `enabled` (default true).

`PolicyRead` is `id`, `agent_id`, `name`, `description`, `tool`, `action`, `effect`, `priority`, `enabled`, `semantics_version`, `conditions`, `revision`, `created_at`. `revision` starts at 0 and increases on each saved update. A patch that includes `conditions` or `semantics_version` must send `expected_revision`. Omitting it is HTTP 422 with `Send the policy revision when changing conditions.` A mismatch is HTTP 409 with `The policy changed before this update was saved.` A patch of only `effect`, `priority`, `enabled`, `tool`, or `action` still works without `expected_revision`. When `expected_revision` is sent with any of those fields and it does not match, the response is HTTP 409 and the row is unchanged. An older client that omits it can still replace the current effect, priority, enabled flag, tool, or action. The dashboard sends the revision it loaded for those fields, for conditions, for the semantics version, and for delete. Delete without the query parameter remains available for an older client. A supplied `expected_revision` that does not match is HTTP 409 and the policy stays. An agent can hold at most 100 policies, counting enabled and disabled rows. A further create is HTTP 422 with `This agent already has 100 policies.` Existing rows are not deleted or skipped during evaluation. The list total is `X-Total-Count`.

The policy engine chooses from enabled policies for the same agent. A legacy policy is semantics version 1 with `conditions: []`. A lower priority number wins among legacy matches. Equal priorities choose `BLOCK`, then `REQUIRE_APPROVAL`, then `ALLOW`. No match means `BLOCK`.

Semantics version 2 stores a conjunction in `conditions`. Each item is `{"field", "operator", "value"}`. Conditions require an exact supported tool and action: `payments/charge`, `email/send`, `files/delete`, or `database/read`. A matching restrictive version 2 policy is not overridden by a broader allow. A version 2 `ALLOW` that does not match does not restrict anything, including a legacy allow. Do not present it as a cap. The dashboard edits these conditions and sends `expected_revision` with that patch. Omit `semantics_version` and `conditions` to keep the stored values. A partial update that sends only `effect`, `priority`, or `enabled` does not remove conditions. `null` for either field is HTTP 422. Sending version 1 while conditions are still stored is HTTP 422. Version 1 with `conditions: []` is an explicit clear. Changing `tool` or `action` to a pair that cannot hold the stored conditions is HTTP 422 and leaves the saved row unchanged. A stale update is HTTP 409. Existing screens can ignore the two response fields.

Supported operators are `eq`, `ne`, `in`, `not_in`, `lt`, `lte`, `gt`, `gte`, `email_domain`, and `path_prefix`. Integer comparisons reject booleans, strings, and non-integers. `email_domain` uses `{"domain", "include_subdomains"}`. Domain labels are matched exactly after ASCII lowercasing; `example.com` does not match `example.com.evil` or `notexample.com`. Subdomains match only when `include_subdomains` is true. A non-ASCII address is not guessed as an internationalized domain and does not match. Exact email comparison keeps the local part's case. `path_prefix` is a canonical relative path such as `reports` or `secrets/keys`. It matches that path and its slash-separated children, not `reports-secret`. `..`, backslashes, null bytes, absolute paths, percent-encoding, and repeated separators that change the lexical path do not match an allow. The check is not filesystem containment. Payment `amount` is the simulator integer from 1 to 1000000, not a major or minor currency unit. `recipient` is optional. When present it is a case-sensitive simulated label matching `^[A-Za-z0-9._-]{1,64}$`. It is not a verified bank beneficiary. Equality and membership operators apply. A missing recipient fails closed when a recipient condition applies. A broader allow does not bypass that restriction. Omitting the field leaves older payment requests compatible when no recipient restriction applies, and the value is part of the existing request hash when it is sent. Database `table` is `customers` or `orders`. `resource` is hashed with the request and is not an authorization or execution input.

A current `BLOCK` cannot be approved. Execution re-evaluates the stored arguments. Gemini does not choose the decision.

## Action creation

`POST /actions` uses the agent API key, not the human session.

```json
{
  "agent_id": "8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60",
  "tool": "email",
  "action": "send",
  "resource": "inbox",
  "arguments": {"to": "person@example.com", "subject": "Hello", "body": "A short note"}
}
```

**201** returns `ActionRequestRead`: `id`, `agent_id`, `tool`, `action`, `resource`, `arguments`, `decision`, `status`, `created_at`. It does not include execution fields, and it does not run a tool.

`decision` is the stored policy result: `ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL`. `status` is the lifecycle: `allowed`, `blocked`, or `pending_approval`. A later human decision changes `status` to `approved` or `rejected`. `ALLOW` does not mean the tool ran. `approved` does not mean the tool ran.

A mismatched agent id returns **403**. An inactive agent returns **403**. A missing or invalid key returns **401**.

## Human action reads

These use the human session. They do not require CSRF.

- `GET /actions/{action_id}`
- `GET /actions/agent/{agent_id}`

Both return `HumanActionRead`. It keeps every `ActionRequestRead` field and adds:

- `execution_status`
- `execution_claimed_at`
- `executed_at`
- `execution_result`
- `approval_status`
- `approval_effectively_expired`
- `pending_expires_at`
- `expires_at`

```json
{
  "id": "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314",
  "agent_id": "8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60",
  "tool": "email",
  "action": "send",
  "resource": "inbox",
  "arguments": {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
  "decision": "ALLOW",
  "status": "allowed",
  "created_at": "2026-12-01T12:00:00Z",
  "execution_status": "succeeded",
  "execution_claimed_at": "2026-12-01T12:00:01Z",
  "executed_at": "2026-12-01T12:00:01Z",
  "execution_result": {"outcome": "sent"},
  "approval_status": null,
  "approval_effectively_expired": null,
  "pending_expires_at": null,
  "expires_at": null
}
```

When no approval exists, the four approval fields are null. A missing action and another user's action both return **404** `Action request not found.` The list is newest first. An empty agent returns `[]`.

`resource` and `arguments` are still returned to the owning human so existing screens keep working. Treat them as private to that user. Do not place them in a shared or public view. Audit and dashboard responses do not include them.

`execution_result` is rebuilt from an allowlist. A missing result is null. The recognized success pairs are `email/send` to `sent`, `files/delete` to `deleted`, `payments/charge` to `charged`, and `database/read` to `read`. `row_count` appears only on a successful `database/read` when it is an integer of zero or more. Booleans, negative numbers, decimals, numeric strings, and objects are not accepted as `row_count`. `failed` and `unknown` are returned only when the stored execution status matches that outcome. Anything else becomes `{"outcome": "unrecognized"}`.

`execution_status` is separate from `decision` and from `status`. Its values are `not_started`, `executing`, `succeeded`, `failed`, `prevented`, and `unknown`. Only `succeeded` means the simulated tool finished successfully.

## Action explanations

`POST /actions/{action_id}/explain` uses the human session cookie and the `X-CSRF-Token` header. It takes no request body. An agent API key does not authenticate this route.

The route reads one owned action and its approval, builds a sanitized snapshot, closes that read, and then may ask Gemini for one statement code. The response describes the snapshot. It does not approve, reject, execute, or update the action, the approval, or the audit log. Ask for an explanation only when a person presses Explain on that action. Do not request one for every dashboard row, and do not retry it automatically.

Success is **200** with `Cache-Control: no-store`. The JSON object has exactly these nine fields:

| Field | Type | Meaning |
|---|---|---|
| `action_request_id` | string, UUID | The action that was read |
| `decision` | string | Stored policy decision, or `unrecognized` |
| `action_status` | string | Stored lifecycle, or `unrecognized` |
| `approval_status` | string or null | `pending`, `approved`, `rejected`, or null when no approval exists |
| `approval_effectively_expired` | boolean or null | Server calculation for that snapshot. Null when expiry does not apply |
| `execution_status` | string | Stored execution state, or `unrecognized` |
| `explanation` | string | Server-controlled prose. Preserve its line breaks |
| `review_guidance` | string | Always the server's local guidance for the same snapshot |
| `explanation_source` | string | `gemini` or `deterministic_fallback` |

`explanation_source` is not a policy decision. `gemini` means Gemini selected the one statement code that matched the snapshot, and the server displayed its fixed sentence under the local summary. `deterministic_fallback` means the server used only the local summary. Fallback is a normal **200**. It does not mean the action is blocked, and it does not mean the request should be retried. Do not enable or disable Approve or Execute from either field. Read `GET /actions/{action_id}` again when the screen needs the current approval or execution state.

`explanation` and `review_guidance` are plain text. Render them as text, not as HTML.

A pending payment that Gemini classified as `approval_pending_open`:

```json
{
  "action_request_id": "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314",
  "decision": "REQUIRE_APPROVAL",
  "action_status": "pending_approval",
  "approval_status": "pending",
  "approval_effectively_expired": false,
  "execution_status": "not_started",
  "explanation": "The stored policy decision is REQUIRE_APPROVAL. The human approval is still pending and its decision window is open. This is not an approval and not an execution.\n\nSupplementary note: the human approval is still pending. Pending is not authorization to execute.",
  "review_guidance": "A person can decide the request through the existing approval workflow. This text does not approve, reject, or execute the action.",
  "explanation_source": "gemini"
}
```

The same snapshot when Gemini is disabled, limited, or does not return that code:

```json
{
  "action_request_id": "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314",
  "decision": "REQUIRE_APPROVAL",
  "action_status": "pending_approval",
  "approval_status": "pending",
  "approval_effectively_expired": false,
  "execution_status": "not_started",
  "explanation": "The stored policy decision is REQUIRE_APPROVAL. The human approval is still pending and its decision window is open. This is not an approval and not an execution.",
  "review_guidance": "A person can decide the request through the existing approval workflow. This text does not approve, reject, or execute the action.",
  "explanation_source": "deterministic_fallback"
}
```

An `ALLOW` action with no approval record. There is no Gemini sentence in this example:

```json
{
  "action_request_id": "4c0b1e77-2a18-4d55-9f30-6ab8c1d24e90",
  "decision": "ALLOW",
  "action_status": "allowed",
  "approval_status": null,
  "approval_effectively_expired": null,
  "execution_status": "not_started",
  "explanation": "The stored policy decision is ALLOW, and execution has not started. ALLOW records permission only. It is not a completed tool call and it is not a human approval.",
  "review_guidance": "This text does not approve, reject, or execute the action.",
  "explanation_source": "deterministic_fallback"
}
```

| Result | HTTP | `detail` |
|---|---|---|
| Success, including fallback | 200 | The nine fields above |
| No session, or only an agent API key | 401 | `Authentication is required.` |
| Invalid, expired, or revoked session | 401 | `Invalid session.` |
| Missing or wrong CSRF token | 403 | `CSRF token is missing or invalid.` |
| Missing action, or another user's action | 404 | `Action request not found.` |
| Any request body | 422 | `Explanation does not accept a request body.` |
| Database error during the read | 503 | `The database could not complete the request.` |
| Authentication storage is not configured | 503 | `Authentication is not configured.` |

Show a loading state and ignore further Explain clicks until the response returns. Label `gemini` as AI-assisted. Label `deterministic_fallback` as a standard explanation. Keep an explanation error separate from the approval and execution controls. The browser never receives a Gemini API key.

The provider settings, the seven fields sent to Gemini, and the validation limits are in [gemini-integration.md](gemini-integration.md).

## Approvals

Human session. The decision route requires CSRF.

`GET /approvals?status=pending` returns this user's approvals. `status` may be `pending`, `approved`, or `rejected`. The default is `pending`. `GET /approvals/{approval_id}` returns one row. Another user's id returns **404**.

`ApprovalRead` contains `id`, `action_request_id`, `status`, `reviewer`, `reviewer_user_id`, `comment`, `created_at`, `decided_at`, `expires_at`, `pending_expires_at`, and `effectively_expired`.

`status` is the stored human decision. It stays `pending` or `approved` after the window closes. `effectively_expired` is the server's current calculation. A pending row with `effectively_expired` true is not actionable. An approved row with `effectively_expired` true remains historically approved and can no longer be executed.

`pending_expires_at` is `created_at` plus `APPROVAL_TTL_HOURS` (default 24). `expires_at` is empty until the server approves the row. It is then the decision time plus the same duration. The exact deadline is already expired. A missing `expires_at` on an approved row is treated as expired.

`POST /approvals/{approval_id}/decision` body:

```json
{"status": "approved", "comment": "Reviewed"}
```

`status` must be `approved` or `rejected`. The reviewer name comes from the logged-in user. The client cannot set the reviewer, the request hash, or the expiry. **200** returns the updated `ApprovalRead`. **409** means the approval was already decided, does not belong to a held action, has no valid request hash, or the pending window has closed. The stored status is not rewritten into a new expired status.

```javascript
await fetch(`http://localhost:8000/approvals/${approvalId}/decision`, {
  method: "POST",
  credentials: "include",
  headers: {
    "Content-Type": "application/json",
    "X-CSRF-Token": csrfToken,
  },
  body: JSON.stringify({ status: "approved", comment: "Reviewed" }),
});
```

## Secure execution

`POST /actions/{action_id}/execute` uses the agent API key and an empty body. Any body returns **422**. This is not a browser dashboard call.

A success **200** is `ExecutionRead`: `action_request_id`, `decision`, `approval_status`, `action_status`, `execution_status`, `tool`, `action`, `simulated`, and `result`. `simulated` is true. The current tools do not send email, delete files, move money, or query a customer database. They return a fixed simulated result.

| Result | HTTP | What it means |
|---|---|---|
| Success | 200 | `execution_status` is `succeeded` |
| Missing or invalid key | 401 | No execution |
| Revoked key | 401 | No execution |
| Missing action, or another agent's action | 404 | No disclosure of the other action |
| Inactive agent, block, bad hash, rejected or expired approval, policy no longer permits it | 403 | Usually `prevented`; a missing hash and an inactive agent stay `not_started` |
| Waiting for approval | 409 | Stays `not_started` |
| Replay, active claim, or reconciled unknown claim | 409 | Existing status, tool is not called again |
| Simulator failure | 502 | `failed` |
| Uncertain outcome or database error | 503 | `unknown` or `executing` |

Do not poll this route to wait for approval. Each pending call writes an audit row, and a later call runs the simulator once the approval is usable. Poll `GET /actions/{action_id}/status` instead.

## Agent action status

`GET /actions/{action_id}/status` uses the agent API key. It is not a human dashboard call. A session cookie without that key returns **401** `Authentication is required.` An invalid or revoked key returns **401** `Invalid API key.`

The route loads the action only when both the action id and the agent id match the authenticated credential. A missing id and another agent's id return the same **404** `Action not found.` An inactive agent receives **403** `This agent is inactive.` for its own action. That check happens after the lookup, so an inactive agent also receives the same **404** for a missing id and another agent's id.

```json
{
  "action_request_id": "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314",
  "decision": "REQUIRE_APPROVAL",
  "action_status": "pending_approval",
  "approval_status": "pending",
  "approval_effectively_expired": false,
  "pending_expires_at": "2026-12-02T12:00:00Z",
  "expires_at": null,
  "execution_status": "not_started",
  "execution_claimed_at": null,
  "executed_at": null,
  "execution_result": null
}
```

`decision` is `ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL`. Any other stored decision, including null, is returned as null. `action_status` is `allowed`, `blocked`, `pending_approval`, `approved`, or `rejected`. `approval_status` is `pending`, `approved`, or `rejected`, or null when no approval exists. `execution_status` is `not_started`, `executing`, `succeeded`, `failed`, `prevented`, or `unknown`. Any other stored lifecycle, approval, or execution value is returned as `unrecognized`. The stored row is not rewritten.

Approval windows match the human action read. No approval leaves all four approval fields null. A pending approval is expired at its exact deadline. An approved approval is expired at `expires_at`, and a missing `expires_at` is expired. A rejected approval is not expired. An unrecognized approval is not a usable approval: `approval_effectively_expired` is true.

`execution_result` uses the same allowlist as the human action read. The raw stored object is not returned. A status response does not include the tool name, action name, resource, arguments, reviewer, comment, user id, request hash, credential, or exception text.

This route only reports stored state. It does not execute a tool, claim execution, recover a stale `executing` row, change an action or approval, or write an audit event. A successful status response does not authorize execution. `POST /actions/{action_id}/execute` checks the credential, agent, policy, request hash, and approval again before calling a simulator.

A null decision, an `unrecognized` status, or a combination that does not describe a usable approval must be treated as not executable by a future SDK. Do not use `POST /actions/{action_id}/execute` to poll for approval.

## Audit logs

Human session. No CSRF.

`GET /audit-logs` returns one page. `GET /audit-logs/{audit_id}` returns one event. A missing id and another user's id both return **404** `Audit event not found.`

Query parameters:

| Parameter | Rule |
|---|---|
| `agent_id` | Optional UUID. Another user's agent and an unknown agent both return **404** `Agent not found.` |
| `action_request_id` | Optional UUID. Another user's action and an unknown action both return **404** `Action request not found.` If both filters are set and the action belongs to a different agent, the response is that same action **404**. |
| `event_type` | Optional. Unknown values return **422** `The event type is not recognized.` |
| `decision` | Optional `ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL` |
| `created_from` | Optional timezone-aware timestamp, inclusive |
| `created_to` | Optional timezone-aware timestamp, exclusive |
| `limit` | Default 50. Minimum 1. Maximum 100 |
| `offset` | Default 0. Minimum 0. Maximum 10000 |

A timestamp without a timezone returns **422** `Timestamps must include a timezone.` A reversed range returns **422** `The date range is invalid.` Ordering is `created_at` descending, then `id` descending. `total` uses the same owner and filters as `items`. A page past the end returns an empty `items` list and that total.

Recognized event types are `action_requested`, `action_decided`, `approval_decided`, `execution_claimed`, `execution_succeeded`, `execution_failed`, `execution_prevented`, `execution_replayed`, `execution_deferred`, `execution_uncertain`, and `execution_recovered`. Any other stored type is returned as `unrecognized_event`.

```json
{
  "items": [
    {
      "id": "2d6c1c2e-6e1a-4d0a-9c1e-1c0a9d8e7b11",
      "agent_id": "8a1d5f0a-1c2b-4e90-9a11-0b2c3d4e5f60",
      "action_request_id": "91b0e2aa-4c55-4a1d-8e20-77a1c0d9b314",
      "event_type": "execution_succeeded",
      "decision": "ALLOW",
      "created_at": "2026-12-01T12:00:00Z",
      "tool": "email",
      "action": "send",
      "resource_present": true,
      "execution_status": "succeeded",
      "reason_code": "simulator_completed",
      "policy_reason_code": null,
      "human_decision": null,
      "request_hash_bound": null
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

`policy_reason_code` is present only when the stored value is `legacy_match`, `no_match`, `conditional_match`, `restrictive_precedence`, `argument_rejected`, or `invalid_policy`. Otherwise it is null, including historical `action_decided` rows that were stored before the field existed. It is not a new decision. `tool` and `action` are only `email/send`, `files/delete`, `payments/charge`, or `database/read`. Every other pair becomes `unrecognized_tool` and `unrecognized_action`. `resource_present` is a boolean. The resource string, argument names, argument values, approval comments, reviewer text, hashes, credentials, and policy sentences are not returned. `action_request_id` is null when the stored action does not belong to the same agent.

```javascript
const page = await fetch(
  "http://localhost:8000/audit-logs?limit=50&offset=0",
  { credentials: "include" },
);
const body = await page.json();
```

## Dashboard

`GET /dashboard` uses the human session and does not require CSRF. An empty account returns **200** with zero counts and `recent_activity: []`.

```javascript
const dashboard = await fetch("http://localhost:8000/dashboard", {
  credentials: "include",
});
const counts = await dashboard.json();
```

The response has `agents`, `actions`, `approvals`, `recent_actions`, and `recent_activity`.

`agents` is `total`, `active`, `inactive`, and `other`. Those three status counts add up to `total`.

`actions.total` is the number of action requests. It is also the sum of `actions.decisions`, the sum of `actions.action_status`, and the sum of `actions.executions`.

- `decisions`: `allow`, `block`, `require_approval`, `undecided`, `other`. A null decision is `undecided`.
- `action_status`: `allowed`, `blocked`, `pending_approval`, `approved`, `rejected`, `other`.
- `executions`: `not_started`, `executing`, `succeeded`, `failed`, `prevented`, `unknown`, `other`.

`decisions.allow` is not `executions.succeeded`. Show them as different numbers.

`approvals.total` equals `pending + approved + rejected + other`. `pending` equals `actionable_pending + pending_expired`. `approved` equals `approved_unexpired + approved_expired`. `effectively_expired` equals `pending_expired + approved_expired`.

Use `actionable_pending` for approvals a person can still decide. Use `pending_expired` for pending rows whose decision window has closed. An expired approval remains in `pending` or `approved` because those fields are the stored decision. `approved_expired` includes an approved row with no `expires_at`.

`recent_actions` is the newest 8 owned action requests. Each row is one action and its current decision, lifecycle, and execution status. It does not include arguments or resources. `recent_activity` remains the newest 10 audit events for this user, using the same sanitizer as `GET /audit-logs`. Do not treat the audit events as the current action list.

Counts inside one group come from one database query. The agent, action, approval, recent-action, and recent-activity reads are separate. A change that commits while the dashboard request is running can appear in one group and not another. Do not treat the whole response as one frozen transaction.

## Empty states and errors

| Situation | What to show |
|---|---|
| **200** with zeros or an empty list | The account or filter has no rows. This is not an error. |
| **401** | Ask the person to log in, or show that the agent key is missing or revoked. |
| **403** | The caller is authenticated but the operation is refused. Read `detail`. |
| **404** | The row is missing or belongs to someone else. Use the same empty or not-found state for both. |
| **409** | The approval or execution was already settled, or the action is still waiting. |
| **422** | The query or body is invalid. Show a validation message. |
| **502** | The simulated tool reported failure. |
| **503** | The database or authentication setup could not complete the request. `detail` does not include SQL or credentials. Retry later. |

Do not display raw error text that you did not receive in `detail`. A database failure's `detail` is `The database could not complete the request.`

## Status words

Keep these four ideas separate in the interface:

- Policy decision (`decision`): `ALLOW`, `BLOCK`, `REQUIRE_APPROVAL`.
- Human approval (`approval status`): `pending`, `approved`, `rejected`, plus `effectively_expired`.
- Action lifecycle (`status`): `allowed`, `blocked`, `pending_approval`, `approved`, `rejected`.
- Execution (`execution_status`): `not_started`, `executing`, `succeeded`, `failed`, `prevented`, `unknown`.

`ALLOW` does not mean executed. `approved` does not mean executed. An expired pending approval is not actionable. Every current tool execution is simulated.

## Benchmark page

The benchmark page uses a static JSON snapshot. There is no benchmark HTTP route, and the page must not write `BenchmarkResult`. The field definitions, display rules, and example snapshot are in [the benchmark frontend contract](benchmark-frontend-contract.md). Keep SQLite and PostgreSQL measurements separate. A zero duplicate-execution violation count is a desirable result. A missing measurement is unavailable, not zero. Show historical PostgreSQL performance failures apart from the security metrics. Quote overhead in milliseconds.
