# Phase 6 frontend handoff

The backend now stores argument conditions on a policy. The dashboard still edits only the legacy fields. Phase 7 owns the policy screen. Do not infer a condition from a free-text description.

## Read this before drawing a policy

A version 2 `ALLOW` is not a restriction. If its conditions do not match, that policy does not apply. It does not narrow a legacy `ALLOW`, and the screen must not describe it as a cap, a limit, or a tighter allow. A cap is a version 2 `BLOCK` or `REQUIRE_APPROVAL` whose conditions match, or the absence of a broader allow.

An explicit legacy `BLOCK` names that policy. A block because nothing matched does not. Show those as different outcomes. `legacy_match` cites a version 1 policy. `no_match` cites none. A conditional-only agent can allow a legitimate request when a version 2 `ALLOW` matches. That is not a default allow.

Malformed stored conditions, an unsupported semantics version, and a version 1 row that somehow contains conditions block the request with `invalid_policy`. They must never be shown as an unconditional allow. Missing or unreadable arguments block with `argument_rejected` when a version 2 policy applies to that tool. Disabled conditions do not apply.

When a matching version 2 `BLOCK` or `REQUIRE_APPROVAL` is stricter than a legacy allow, the reason code is `restrictive_precedence`. Two version 2 policies keep `conditional_match` on the stricter matching policy. Priority cannot display the broader allow as the winner in either case.

`resource` is stored and hashed. The engine and the simulators do not read it. Do not offer it as a target the policy can allow or deny.

## Response fields

`POST /policies`, `GET /policies/{agent_id}`, and `PATCH /policies/{policy_id}` include:

```json
{
  "semantics_version": 1,
  "conditions": []
}
```

Existing screens can ignore both fields. A policy created without them remains a legacy policy: priority still decides among legacy matches. `revision` is not in the response.

## Safe editing

Leave `semantics_version` and `conditions` out of a `PATCH` to keep them. A form that only changes effect, priority, or enabled must not send empty conditions. `null` for either field is HTTP 422. Sending version 1 while conditions are still stored is HTTP 422 and does not downgrade the row. The only clear is an explicit `semantics_version: 1` together with `conditions: []`. Treat that as a separate confirmation, because it removes the restrictions.

Changing tool or action revalidates the stored conditions. An incompatible pair is HTTP 422 and the saved policy stays as it was. A stale save is HTTP 409 with `The policy changed before this update was saved.` Reload and ask the person to review the current conditions before saving again. Ownership and CSRF are unchanged: another user receives 404, and a missing CSRF token receives 403.

## Create and update

Send `semantics_version: 2` and a `conditions` array only for an exact tool and action. At most 8 conditions, and a membership list has at most 16 values.

| Tool | Action | Fields |
| --- | --- | --- |
| `payments` | `charge` | `amount` integer, `currency` three uppercase letters |
| `email` | `send` | `to` address |
| `files` | `delete` | `path` canonical relative path |
| `database` | `read` | `table` `customers` or `orders`, `limit` integer |

Each condition is `{"field", "operator", "value"}`. All conditions in one policy must match. There is one semantics version for the whole policy. Operators:

- `eq`, `ne` for one value
- `in`, `not_in` for a list of 1 to 16 values
- `lt`, `lte`, `gt`, `gte` for integers only
- `email_domain` with `{"domain": "example.com", "include_subdomains": false}`
- `path_prefix` with a canonical path such as `reports` or `secrets/keys`

`amount` is the simulator integer from 1 to 1000000. It is not a major-unit or minor-unit currency amount. `recipient` is an optional simulated application label of 1 to 64 ASCII letters, digits, periods, underscores, or hyphens. Comparison is case-sensitive and does not trim. It is not a bank account and the simulator does not verify a beneficiary. A request that omits it stays valid when no recipient condition applies. A recipient condition that cannot see the field fails closed. An invalid recipient is rejected.

An email local part is compared exactly, including case. The domain operator lowercases ASCII labels and matches whole labels. `example.com` does not match `example.com.evil` or `notexample.com`. Subdomains match only when `include_subdomains` is true. A non-ASCII address is rejected for comparison. Do not convert it to punycode in the form.

A path prefix matches that path and a child after a slash. `reports` does not match `reports-secret`. `..`, backslashes, absolute paths, percent-encoding, and null bytes do not satisfy an allow. Repeated separators and `.` are collapsed lexically before the comparison. This is not filesystem sandboxing. The file simulator does not delete a file.

Invalid definitions return HTTP 422. The detail is a fixed sentence and does not echo the submitted value. Unsupported version, a condition on a wildcard tool, a boolean number, a regex, or an unknown operator is rejected.

A version 2 `BLOCK` or `REQUIRE_APPROVAL` that matches is not overridden by a broader `ALLOW`, including a legacy allow with a lower priority number. A legacy-only agent keeps today's priority behavior.

## Decisions the screen should show

The action response is unchanged: `decision` is `ALLOW`, `BLOCK`, or `REQUIRE_APPROVAL`. The public audit projection copies `policy_reason_code` only when it is one of the six codes below. A historical row without the field stays null. Do not invent a reason for that row. Reason codes:

| Code | Meaning |
| --- | --- |
| `legacy_match` | A version 1 policy won under the priority rule |
| `no_match` | Nothing applicable matched, so the result is block |
| `conditional_match` | A version 2 conjunction matched |
| `restrictive_precedence` | A matching restriction overrode a broader allow |
| `argument_rejected` | The arguments were missing, malformed, or not comparable |
| `invalid_policy` | A stored condition could not be read, so the request was blocked |

Approving a request returns HTTP 409 with `The current policy blocks this request.` when the current evaluation is `BLOCK`. The original stored decision is left as it was. Reject is still allowed. Execution also re-evaluates the stored arguments. A tightened policy can prevent a previously approved request. The simulator is not called. The recheck and the simulator call are not one atomic step. Do not describe execution as atomic with the policy decision, and do not retry an uncertain execution.

## Migration and rollback

The screen does not migrate the database. Operators follow the Phase 10 runbook: stop every build from before conditional policies, confirm old runtime sessions have closed, take the final frozen-state backup, replace the runtime credential, apply `0005_policy_conditions.sql` with `psql -1` and `ON_ERROR_STOP`, apply `0006_policy_limit.sql`, then start only the new build. The old build ignores conditions. A version 2 allow would become an unconditional tool allow. Do not offer a rollback button that starts that build or drops the columns. The downgrade script already refuses while any conditional policy exists. Column removal is not enough to make the old build safe. `0006` rejects a 101st policy for an agent. Dropping that trigger and starting a build that inserts without the same check is not a safe rollback.

## What Phase 7 should not do

Do not send Python, SQL, regular expressions, or a model prompt as a condition. Do not treat a legacy allow or a nonmatching conditional allow as an argument cap. Do not display argument values from the audit log; the decision log stores names and reason codes, not a copy of the message body. A recipient condition authorizes a simulated label only. It does not authorize a bank beneficiary. `PolicyRead.revision` is returned. Send it as `expected_revision` on every policy update and as the `expected_revision` query parameter on delete. A missing revision is HTTP 422. A mismatch is HTTP 409. Do not retry that request.
