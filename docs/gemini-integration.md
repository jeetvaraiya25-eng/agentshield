# Optional Gemini explanations

AgentShield can add an optional explanation of one stored security record. Gemini's only job is to choose one predefined statement code. The backend checks that code against a sanitized snapshot and then shows a sentence that is already written in the server. Gemini does not write the explanation the person reads, and it does not decide whether an action is allowed.

This is not independent AI analysis of the action. Gemini cannot approve, reject, authorize, execute, or override a stored decision. The policy engine remains the only decision authority. The human approval workflow remains the only way to decide a pending request. The executor remains the only way to run a simulator.

The HTTP shape and the frontend steps are in [frontend-api-contract.md](frontend-api-contract.md).

## Architecture

`POST /actions/{action_id}/explain` does the following:

1. The caller is an authenticated human. The route requires the session cookie and a matching `X-CSRF-Token` header.
2. The backend loads the action only when the logged-in user owns it. A missing action and another user's action are the same not-found response.
3. It reads the stored decision, action lifecycle, approval, and execution state.
4. It copies those values into a seven-field snapshot. Unrecognized values become fixed words. They are not copied through.
5. It closes the read and returns the database connection before any provider call. The explanation does not commit a change.
6. It checks that the snapshot is a combination the application can store, and that Gemini is enabled with a usable configuration.
7. It applies process-local rate and concurrency limits for that user.
8. The production transport sends one HTTPS `generateContent` request. There is no retry.
9. The response must be one ordinary text part containing one statement object.
10. The statement code must be the single code required by the snapshot.
11. The response is the local summary, the fixed sentence for that code when Gemini selected it, and the local review guidance.
12. A disabled provider, an unusable configuration, an inconsistent snapshot, a limit, or a rejected provider response returns the local summary only. `explanation_source` is then `deterministic_fallback`.

The nine response fields are a snapshot taken before the provider call. They are not a promise that the action is still in that state, and they are not permission to approve or execute it.

## Configuration

Gemini is off unless `GEMINI_ENABLED` is `true`, `yes`, `on`, or `1`. Every other value, including an empty value, leaves it off. The API still starts.

Copy `backend/.env.example` and keep the key out of git. `backend/.env` is ignored. This example uses placeholders:

```text
GEMINI_ENABLED=false
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_TIMEOUT_SECONDS=8
GEMINI_MAX_OUTPUT_TOKENS=256
GEMINI_MAX_OUTPUT_CHARS=500
GEMINI_MAX_CONCURRENT_REQUESTS=2
GEMINI_USER_REQUESTS_PER_MINUTE=10
GEMINI_GLOBAL_REQUESTS_PER_MINUTE=30
GEMINI_RATE_LIMIT_MAX_USERS=1000
```

| Setting | Default | Accepted range | When the value cannot be used |
|---|---|---|---|
| `GEMINI_ENABLED` | `false` | Explicit true, as above | Gemini is not called |
| `GEMINI_API_KEY` | empty | A non-empty key after trimming | Gemini is not called |
| `GEMINI_MODEL` | empty | A non-empty model name | Gemini is not called. A name that is not a single safe path segment fails before a request |
| `GEMINI_TIMEOUT_SECONDS` | `8` | Integer 1 through 15 | Gemini is not called |
| `GEMINI_MAX_OUTPUT_TOKENS` | `256` | Integer 16 through 1024 | Gemini is not called |
| `GEMINI_MAX_OUTPUT_CHARS` | `500` | Integer 1 through 500 | Gemini is not called |
| `GEMINI_MAX_CONCURRENT_REQUESTS` | `2` | Integer 1 through 8 | Gemini is not called |
| `GEMINI_USER_REQUESTS_PER_MINUTE` | `10` | Integer 1 through 60 | Gemini is not called |
| `GEMINI_GLOBAL_REQUESTS_PER_MINUTE` | `30` | Integer 1 through 300 | Gemini is not called |
| `GEMINI_RATE_LIMIT_MAX_USERS` | `1000` | Integer 1 through 10000 | Gemini is not called |

An unusable configuration does not stop policy enforcement. The explanation route still returns the local sentences. `GEMINI_MAX_OUTPUT_CHARS` is part of that configuration check. The sentences returned today are the fixed server text. The setting does not trim them.

`gemini-3.5-flash-lite` is the model used for the successful production-service check below. That check does not mean the model name will remain available.

The backend sends the request with `urllib.request`. It does not depend on the `google-genai` package.

The eight-second default is the socket timeout passed to that one request. It limits a blocking connect or read. It is not a deadline around snapshot construction, JSON checks, or the whole explanation call.

## Data sent to Gemini

When Gemini is enabled and the request is eligible, the provider receives only these seven strings:

- `decision`
- `tool`
- `action`
- `action_status`
- `approval_status`
- `approval_effectively_expired`
- `execution_status`

`decision` is `ALLOW`, `BLOCK`, `REQUIRE_APPROVAL`, or `unrecognized`. `tool` and `action` are one of `email/send`, `files/delete`, `payments/charge`, and `database/read`, or `unrecognized_tool` and `unrecognized_action`. Lifecycle and execution values outside the stored sets become `unrecognized`. A missing approval is `approval_status` `none` and `approval_effectively_expired` `unknown`. Expiry is the string `true` or `false` when the server can calculate it.

The provider does not receive user ids, agent ids, action ids, approval ids, raw arguments, resource paths, credentials, reviewer comments, raw execution results, audit contents, or policy descriptions. The rate limiter keeps the user's id in the backend process and does not send it.

Those seven fields do leave the backend when a call is made. Enabling Gemini sends the sanitized snapshot to Google.

A `thoughtSignature` on the response is ignored. It is not decoded, stored, reused, logged, or returned. Thought text is not the answer.

## Transport and validation

The request is one `POST` to `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`. The API key is the `x-goog-api-key` header. It is not placed in the URL. The client uses the default TLS context, so certificate and hostname checks stay on. Redirects are refused. The opener does not use proxy environment variables. The model must match `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`, must not contain `..`, and must already be safe to place in the path.

The body asks for one candidate, temperature 0, the configured output-token limit, minimal thinking, and thoughts excluded. `responseFormat.text` asks for one JSON object whose `statement` is one of these codes:

- `allow_not_started`
- `block_not_started`
- `approval_pending_open`
- `approval_pending_closed`
- `approval_open_not_started`
- `approval_closed_not_started`
- `approval_rejected`
- `execution_in_progress`
- `execution_unknown`
- `execution_failed`
- `execution_prevented`
- `simulator_succeeded`
- `simulator_succeeded_window_closed`

The schema is guidance to the provider. The backend still validates the response. It accepts the body only when all of the following are true:

- HTTP 200.
- Valid UTF-8 and a JSON object no larger than 65536 bytes.
- No blocking prompt feedback.
- Exactly one candidate whose `finishReason` is `STOP`.
- Exactly one ordinary text part. `thought` may be false. A string `thoughtSignature` may be present and is ignored.
- Any other extra part field is rejected. Non-text parts are rejected. More than one ordinary text part is rejected. Thought text is not used.
- The text is one object with only `statement`, and that code is one of the 13 codes. Extra statement fields are rejected.
- The code is the one code required by the snapshot.

Anything else, including a blocked or incomplete generation, becomes `deterministic_fallback`. The public response does not include the provider body or a provider error message.

## Rate limits and fallback

The limits belong to one backend process. They are not shared across workers, and they are not Google quotas. There is no explanation cache.

Each eligible call takes one concurrency slot and one place in two rolling 60-second windows: one for the user and one for the process. The defaults are 2 concurrent calls, 10 attempts per user per minute, 30 attempts per process per minute, and 1000 tracked users. A full concurrency limit does not wait and does not record an attempt. A full window does not record the refused attempt. A user who cannot be tracked receives the local explanation. Tracked users are not removed to make room.

Gemini is not called when it is disabled, the configuration is unusable, or the snapshot is inconsistent. Those cases do not use an attempt. An eligible call that reaches the provider uses one attempt even when the response is rejected. The slot is released after success and after an expected provider failure.

`deterministic_fallback` is a supported **200** response. The screen should show the local explanation. It should not treat that source as a failure or as a block.

## One successful live check

One synthetic production-service call was made with Gemini enabled only in memory. The facts were a fictional pending `payments` / `charge` record, not a stored action and not a payment. The call returned HTTP 200 in 0.869 seconds. The response reported 139 prompt tokens, 15 candidate tokens, and 154 total tokens. The parser accepted `approval_pending_open`, including a thought signature that was ignored. `explanation_source` was `gemini`. The same facts were then requested with Gemini disabled. The result was `deterministic_fallback`, and no second provider request was made.

Those numbers are observations from that one call. They are not an average latency, a reliability target, a cost limit, or proof that the other 12 statement codes have been checked live. The authenticated HTTP route has not been exercised live against Gemini and the configured database together.

## Limitations still open

- Limits are per process. They are not a distributed limit.
- The timeout is a socket timeout, not a strict deadline for the whole request.
- A production deployment still needs its own reverse-proxy body size and connection limits. The route rejects an explanation body, and that check is not a denial-of-service control.
- Enabling Gemini sends the seven sanitized fields to an external provider. Retention of that request is the provider's policy. This document does not claim the provider discards it.
- More than one ordinary text part is still rejected, even if the pieces would form one JSON object.
- Only the one synthetic pending-payment call above has passed through the production service against the live API.
- Gemini selects a statement code. It does not produce an independent security analysis.
- A combined test collection once resolved the configured database hostname because application modules were imported before the test process had isolated `DATABASE_URL`. Test runs need the safe database URL, blank Supabase settings, and Gemini disabled in the process environment before collection. That isolation is a production-hardening item. It is not a runtime change in this document.
