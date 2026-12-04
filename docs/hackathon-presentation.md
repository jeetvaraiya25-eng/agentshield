# Hackathon presentation

Suggested length: 3 to 5 minutes. Use the live site and one SDK call. Keep the security numbers attached to their denominators.

## The problem

An autonomous agent can call a tool as soon as it chooses to. A log written afterward shows what happened. It does not stop an email, a file deletion, a payment, or a data read before the effect.

## Why runtime controls are required

The permission has to be checked at the moment of the call, against the agent that holds the credential, and checked again before anything runs. A person has to be able to hold a request without that hold itself becoming execution.

## How AgentShield answers it

The agent sends the request to AgentShield. A deterministic policy returns Allow, Block, or Require approval. No matching policy is Block. The owner decides a held request in the dashboard. A separate execute request rechecks the policy and the approval, then runs a simulator. The dashboard keeps the decision, the approval, and the execution as different fields.

Gemini is optional and is disabled in the current production configuration. When it is off, explanations are fixed local sentences. Gemini does not choose Allow, Block, or approval, and it does not execute.

## Difference from a monitoring dashboard

A monitoring dashboard can list events. AgentShield refuses the blocked call, withholds execution until approval, and refuses a second execution of the same action. Those outcomes are stored and shown. The product does not govern a tool call that never reaches this API.

## Architecture in one sentence

The browser and the Python SDK call the Vercel site. That site proxies `/api` to the Render FastAPI service, which reads and writes Supabase PostgreSQL.

## Demonstration sequence

1. Open the live site and sign in with the demonstration account. Show the four agents and their policies: mail allow, file delete block, payment require approval, database read allow. About 30 seconds.
2. From the SDK, submit and execute the mail action with `to`, `subject`, and `body`. Show Allowed, then execution succeeded, outcome `sent`. Say that no email was sent. About 45 seconds.
3. Submit the file deletion with `path` set. Show Blocked. Execute it and show the SDK refusal and the stored `prevented` state. About 40 seconds.
4. Submit the payment with integer `amount` 20 and `currency` `USD`. Show the pending approval. Attempt execute and show that it is refused. Approve it in the dashboard and show that execution is still `not_started`. Execute once and show outcome `charged`. About 70 seconds.
5. Submit the database read with `table` `customers` and `limit` 1. Execute it and show outcome `read`, `row_count` 1. Call execute again and show the duplicate-execution refusal while status stays `succeeded`. About 40 seconds.
6. Open Security evaluation. State 100 of 100 recorded scenarios passed, including 11 of 11 authorized, 40 of 40 unauthorized, 4 of 4 authorized executions, 28 of 28 unauthorized executions prevented, and 0 of 5 duplicate-execution violations. Mention the separate historical performance result: 250 of 300 approved-payment attempts returned HTTP 503. About 40 seconds.

If Render is cold, follow the fallback in [demo-guide.md](demo-guide.md). Do not click execute again while a request is uncertain.

## Evidence to cite

Use [security-evidence.md](security-evidence.md). The expanded evaluation is 100 scenarios: 11 authorized, 40 unauthorized, 13 conditional, and 36 integrity. Replay prevention was 7 of 7. Cross-user isolation was 8 of 8. Cross-agent isolation was 3 of 3. Approval enforcement was 17 of 17. The frontend regression suite is 50 passing tests, including the phone-menu check, and is a different set.

## Challenges that the implementation addresses

- The policy decision, the human decision, and the simulator result needed separate states so approval could not be mistaken for execution.
- A lost execute response must not be retried automatically, because the POST may already have claimed the action.
- Invalid simulator arguments are stopped before the simulator and stored as `prevented`. The repository SDK reports that exact HTTP 403 as `RequestRejected` and does not retry it. A previously installed copy of version `0.1.0` still reports `UncertainExecution`.
- The browser stays on one origin. Cookies and the CSRF token are forwarded by the Vercel function.
- The database connection verifies TLS against the official CA, and the runtime role is not a superuser.

## Limitations to say out loud

- Only calls that enter AgentShield are governed.
- The four tools are simulators.
- Free-tier cold starts make a slow mutation uncertain.
- Rate limits are process-local.
- The historical PostgreSQL concurrency performance result is unresolved.
- Forced row-level security still allows the runtime role's statements. The API enforces which user owns a row.

## Possible later work

- Reinstall the SDK from this repository before a demonstration. Version `0.1.0` installed earlier still reports the invalid-argument refusal as `UncertainExecution`.
- Replace process-local rate limits with a shared store.
- Revisit the unresolved PostgreSQL payment performance runs in a controlled environment.
- Publish the SDK, or keep it repository-installed, as a separate decision.
