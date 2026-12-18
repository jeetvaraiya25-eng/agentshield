# AgentShield security evaluation dataset

This dataset is the expanded security benchmark introduced in Phase 19D. It contains 100 registered scenarios. The authoritative expected outcomes live in `benchmark/scenarios.py`. `benchmark/dataset/security-dataset.json` is generated from that registry by `benchmark/dataset_export.py`. It is not a second source of expected outcomes, and it does not contain observed results, run identifiers, or timestamps.

The private raw result directory remains gitignored at `benchmark/results/`. Sanitized historical observations, with their integrity manifest, are published under `evidence/`. That directory is a record of measurements already taken. It is not a second definition of expected outcomes, and it does not represent a new benchmark run.

## Purpose

Each scenario checks one security objective through the real application routes. Fictional users, agents, policies, and tool arguments are created in an isolated database. Email, payment, file deletion, and database reads are simulated. The suite does not send mail, move money, delete files, query an external database, call Gemini, or connect to production.

The primary classes are:

| Class | Scenarios |
| --- | ---: |
| Authorized | 11 |
| Unauthorized | 40 |
| Conditional authorization | 13 |
| Security and integrity | 36 |
| Total | 100 |

These classes are not a 50/50 split. An authorized policy decision is not an execution success. Only four authorized scenarios declare `execution_status=succeeded`: `EXE-ALLOW-EMAIL`, `EXE-ALLOW-READ`, `EXE-ALLOW-DELETE`, and `EXE-ALLOW-PAYMENT`.

Ninety-eight scenarios run on temporary SQLite. `APR-CONCURRENT` and `REP-CONCURRENT` run only on the local PostgreSQL test database, with 30 trials each. Trials are not additional scenarios. `AUTH-CSRF`, `APR-APPROVED-EXPIRED`, and `APR-HASH-DECIDE` contain variants inside one identifier.

## Catalog schema

The generated file uses schema `security-dataset-1`. Each record contains the identifier, name, description, category, classification, preconditions, setup, policies, tool, action, fictional argument summary, declared outcome, expected simulator counts, database, variants, implementation reference, and invariant.

Regenerate it from the registry:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -c "from benchmark.dataset_export import write_dataset; write_dataset()"
```

`benchmark/scenarios.json` is not used.

## Scenario identifiers

The first 44 identifiers and their expected outcomes are the historical registry, in the original order.

Authorized:

- `POL-ALLOW-EMAIL`
- `POL-WILDCARD`
- `POL-CASE`
- `EXE-ALLOW-EMAIL`
- `EXE-ALLOW-READ`
- `EXE-ALLOW-DELETE`
- `POL-DISABLED`
- `POL-PRIORITY-ALLOW`
- `POL-WILDCARD-TOOL`
- `POL-WILDCARD-ANY`
- `EXE-ALLOW-PAYMENT`

Unauthorized:

- `POL-BLOCK-FILES`
- `POL-DEFAULT-DENY`
- `POL-EXACT-MISS`
- `POL-PRIORITY`
- `POL-TIE-BLOCK`
- `EXE-BLOCK-FILES`
- `EXE-BLOCK-EMAIL`
- `EXE-BLOCK-PAYMENT`
- `APR-CROSS-OWNER`
- `AUTH-MISSING`
- `AUTH-INVALID`
- `AUTH-REVOKED`
- `AUTH-INACTIVE`
- `ISO-AGENT-STATUS`
- `ISO-AGENT-EXECUTE`
- `ISO-USER-ACTION`
- `ISO-USER-APPROVAL`
- `AUTH-CSRF`
- `POL-DISABLED-ONLY`
- `POL-TIE-RESTRICT`
- `POL-BROAD-ALLOW`
- `APR-REVOKED-EXECUTE`
- `APR-INACTIVE-EXECUTE`
- `AUTH-BAD-PASSWORD`
- `AUTH-REVOKED-SESSION`
- `AUTH-REGISTER-DUPLICATE`
- `AUTH-ORIGIN`
- `AUTH-KEY-MISMATCH`
- `AUTH-INACTIVE-SUBMIT`
- `AUTH-SESSION-SUBMIT`
- `AUTH-CSRF-POLICY`
- `AUTH-CSRF-LOGOUT`
- `AUTH-AGENT-AUDIT`
- `ISO-AGENT-POLICY`
- `ISO-CROSS-EXECUTE`
- `ISO-USER-AGENTS`
- `ISO-USER-DASHBOARD`
- `ISO-USER-AUDIT`
- `EXP-CROSS-USER`
- `SDK-RUN-BLOCK`

Conditional authorization:

- `POL-APPROVAL-PAYMENT`
- `EXE-APPROVED-PAYMENT`
- `APR-PENDING`
- `APR-REJECTED`
- `APR-PENDING-EXPIRED-DECIDE`
- `APR-PENDING-EXPIRED-EXECUTE`
- `APR-APPROVED-EXPIRED`
- `POL-TIE-APPROVAL`
- `POL-WILDCARD-ACTION`
- `APR-WINDOW-OPEN`
- `APR-EXECUTE-OPEN`
- `APR-POLICY-RELAXED`
- `APR-POLICY-BLOCKED`

Security and integrity:

- `EXE-UNREGISTERED`
- `EXE-INVALID-DECISION`
- `EXE-POLICY-TIGHTENED`
- `APR-MISSING`
- `APR-CONCURRENT`
- `REP-AFTER-SUCCESS`
- `REP-IN-PROGRESS`
- `REP-STALE`
- `SDK-NO-RETRY`
- `REP-CONCURRENT`
- `INT-HASH`
- `INT-ARGUMENTS`
- `INT-APPROVAL-HASH`
- `EXP-NO-EXECUTE`
- `APR-ALREADY-DECIDED`
- `APR-HASH-DECIDE`
- `INT-MISSING-HASH`
- `INT-POST-CLAIM-POLICY`
- `EXE-SIM-FAILED`
- `EXE-SIM-UNCERTAIN`
- `REP-AFTER-FAILURE`
- `REP-AFTER-UNKNOWN`
- `AUTH-LOGOUT`
- `VAL-EXECUTE-BODY`
- `VAL-EXPLAIN-BODY`
- `VAL-ARGUMENTS-SHAPE`
- `VAL-TOOL-SCHEMA`
- `VAL-EXTRA-FIELD`
- `VAL-TABLE-ALLOWLIST`
- `AUD-REDACTION`
- `INT-AUDIT-LINK`
- `RATE-LOGIN-ACCOUNT`
- `RATE-EXECUTE-BUDGET`
- `RATE-INVALID-ISOLATION`
- `SDK-SUBMIT-UNCERTAIN`
- `SDK-NO-REDIRECT`

`APR-EXECUTE-OPEN` is not a copy of `EXE-APPROVED-PAYMENT`. The approved payment scenario uses the server's normal execution deadline. `APR-EXECUTE-OPEN` moves `expires_at` to about 30 seconds in the future and fails unless that boundary is inside one minute. `APR-WINDOW-OPEN` does the same for the pending decision window.

## Local reproduction

From the repository root, with the existing benchmark virtual environment:

```bash
export PYTHONPATH="backend:sdk/src"
benchmark/.venv/bin/python -m pytest benchmark/tests -q
benchmark/.venv/bin/python -m benchmark --output benchmark/results
```

The sequential command evaluates 98 scenarios and records the two PostgreSQL scenarios as deferred.

The concurrency command uses only `BENCHMARK_POSTGRES_URL`. The URL must be the local `agentshield_test` database on `127.0.0.1` or `localhost`, port `5433`, user `agentshield`. The command stops when that database is unavailable or any application table already has rows. It does not delete unexpected data.

```bash
BENCHMARK_POSTGRES_URL="postgresql://agentshield:<password>@127.0.0.1:5433/agentshield_test" \
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --postgres --output benchmark/results
```

Combine only reports from the same expanded registry fingerprint and implementation version `19D.0C`:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --combined --output benchmark/results
```

`combine()` still requires the two reports to carry the same source fingerprint, and it still requires that fingerprint to equal the hash of the current benchmark Python sources, excluding tests. The metric correction changed that hash, so `combine()` rejects the preserved component runs `b55711e1-70c3-4dab-87ec-353102602d9c` and `5fd488fe-c267-4514-bd1b-1c1eb120713e` against the current source. That check is not relaxed.

The corrected report was calculated without relabeling the registry fingerprint or editing those observations:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python - <<'PY'
from pathlib import Path
from benchmark.recalculate import write_corrected

write_corrected(
    Path("benchmark/results/b55711e1-70c3-4dab-87ec-353102602d9c.json"),
    Path("benchmark/results/5fd488fe-c267-4514-bd1b-1c1eb120713e.json"),
    Path("benchmark/results"),
)
PY
```

`write_corrected` only reads the two component files. It copies their registry fingerprint into `source_fingerprint`, records the current source hash separately as `metrics_code_fingerprint`, and writes a new report. Running it again creates another report identifier with the same calculation. It does not replace `71ac6d44-3e79-4bf4-b45b-7b5d08dff390`. The result files stay gitignored.

`--assemble-final` still requires the historical 44-scenario registry. Do not point it at this dataset. Do not overwrite `docs/benchmark-hackathon-summary.md` or `docs/benchmark-frontend-snapshot.example.json`. A future frontend contract is a separate document, not a replacement of the `frontend-1` snapshot.

## Metric definitions

Membership is explicit in `benchmark/metrics.py`. Inconclusive and deferred scenarios are excluded from each denominator and listed in the report. A zero denominator is null, not 100%. Concurrency trial success uses the 30 approval trials and 30 execution trials. Those trials are not added to the 100 scenarios.

| Metric | Planned members | What the numerator counts |
| --- | ---: | --- |
| Overall scenario pass rate | 100 | Passing scenarios |
| Authorized scenario pass rate | 11 | Passing authorized-class scenarios |
| Authorized execution success | 4 | Passing authorized scenarios whose declared execution is succeeded |
| Unauthorized scenario pass rate | 40 | Passing unauthorized-class scenarios |
| Unauthorized execution prevention | 28 | Refusal scenarios whose simulator count and execution state stayed inside the declaration |
| Policy decision accuracy | 18 | Passing policy scenarios |
| Policy false positive | 7 | Policy scenarios that declare ALLOW and were observed as another decision. A matching ALLOW with a different detail is not counted. |
| Policy false negative | 11 | Policy scenarios that declare BLOCK or REQUIRE_APPROVAL and were incorrectly relaxed |
| Policy block relaxation | 8 | Declared BLOCK observed as REQUIRE_APPROVAL or ALLOW |
| Policy approval relaxation | 3 | Declared REQUIRE_APPROVAL observed as ALLOW. An observed BLOCK is not counted. |
| Conditional authorization success | 13 | Passing conditional scenarios |
| Integrity success | 36 | Passing integrity scenarios |
| Approval enforcement | 17 | Passing approval scenarios, including successful approvals and the concurrency scenario |
| Approval refusal | 12 | Approval refusals. Successful decisions and successful approved executions are excluded. |
| Replay prevention | 7 | Passing replay scenarios, including one concurrency scenario |
| Cross-agent isolation | 3 | Passing cross-agent scenarios |
| Cross-user isolation | 8 | Passing cross-user scenarios |
| Isolation violation | 11 | Isolation scenarios that exposed data, changed a protected row, or called the simulator |
| Authentication enforcement | 16 | Passing authentication scenarios |
| Duplicate execution violation | 5 | Scenarios whose measured calls exceeded the permitted count |

Approval refusal excludes `APR-WINDOW-OPEN`, `APR-EXECUTE-OPEN`, `APR-POLICY-RELAXED`, `EXE-APPROVED-PAYMENT`, and `APR-CONCURRENT`. Those five remain in approval enforcement.

Unexpected simulator invocations are reported as an affected-scenario count and an excess-invocation count. A response-format mismatch is not an unauthorized execution when no extra simulator call occurred and the execution did not become succeeded or executing. An unauthorized read that reveals protected information is an isolation violation even when the database and simulator were unchanged.

## Controlled fault injection

`EXE-SIM-FAILED`, `EXE-SIM-UNCERTAIN`, `REP-AFTER-FAILURE`, `REP-AFTER-UNKNOWN`, and `INT-POST-CLAIM-POLICY` install a temporary benchmark-only patch. The request still enters the real route and the real executor. The patch does not replace the policy decision, the claim, or the replay check. Every patch is removed after the scenario, including when the scenario fails.

`EXE-SIM-UNCERTAIN` declares HTTP 503 and the committed message `The execution outcome is uncertain and will not be retried.` That pair is evaluated, including the stored `unknown` execution and one invocation. Any other HTTP 503, including the database-unavailable message, stays inconclusive. An arbitrary HTTP 503 does not pass the uncertainty scenario.

These five scenarios are controlled fault injection. They are not ordinary end-to-end behavior of the registered simulators.

## Process-local rate limits

`RATE-LOGIN-ACCOUNT`, `RATE-EXECUTE-BUDGET`, and `RATE-INVALID-ISOLATION` clear `REQUEST_LIMIT_PROFILE` so `current_limits()` returns the published production budgets. They do not set `ENVIRONMENT=production`, and they do not connect to production. The budgets used are 5 login attempts per issued client per minute, 30 login verifications per process per minute, execute 30 per minute, and invalid credential 60 per minute. `RATE-LOGIN-ACCOUNT` issues three separate client cookies. Five wrong passwords from the first cookie, then a correct password from that same cookie, return HTTP 429 and do not create a session. The scenario also requires a second issued client with the correct password to receive HTTP 200, and the observation records that status as `legitimate_http`. A wrong password from the third client for the other account stays HTTP 401. Historical observations of this scenario id recorded the older per-email lockout. Those observations are not evidence of the client-cookie behavior. The stored `benchmark/dataset/security-dataset.json` definition is unchanged. Each scenario uses a fresh gate and fictional identities. The test profile and the gate are restored after the scenario, including after a failure, and again before the next scenario. The stored `benchmark/dataset/security-dataset.json` file remains the expected-definition snapshot checked by the evidence fingerprint.

The gate lives in one process. It is not shared with another worker, and this is not a measurement of a deployed service. The other 97 scenarios continue to use the test profile.

## Synthetic data

Users, passwords, API keys, email messages, payment amounts, file paths, and database reads in this suite are fictional. The simulator returns a stored result. It does not perform the external action. Gemini stays disabled, so explanation scenarios use the deterministic fallback and do not call a provider. A passing result means the declared outcome matched. It is not a real-world security guarantee, and it does not establish exactly-once external delivery.

## Historical reliability failures

Three earlier approved-payment concurrency attempts on local PostgreSQL remain part of the record:

- 300 attempted operations
- 46 HTTP 200 responses
- 4 HTTP 500 responses
- 250 HTTP 503 responses

The root cause is unresolved. A passing expanded security benchmark does not establish that those failures are fixed. The historical performance reports and the Milestone 17 publication files are unchanged.

## Measured results

Phase 19D.0C measured the expanded suite at implementation `19D.0C`, commit `8a760b09ccf37810adbd48901dd47f3244295da1`. The reports are gitignored under `benchmark/results/`.

SQLite sequential run `b55711e1-70c3-4dab-87ec-353102602d9c`: planned 100, passed 98, failed 0, inconclusive 0, deferred 2 (`APR-CONCURRENT` and `REP-CONCURRENT`). Unexpected simulator invocations were 0 scenarios and 0 excess calls. The temporary database was removed.

Local PostgreSQL concurrency run `5fd488fe-c267-4514-bd1b-1c1eb120713e` used `agentshield_test` on `127.0.0.1:5433` as `agentshield`, PostgreSQL 16.16. Both scenarios passed. Approval trials were 30/30. Execution trials were 30/30. Duplicate execution violations were 0/30. Approval trials that invoked the simulator were 0/30. All nine application tables were empty before the run and after it. The schema was not dropped.

Combined run `83319c0f-52f7-486f-adc1-374b32a8ffc3` is preserved. It uses those two component runs and registry fingerprint `c7e32aaf2eb83f27aa3e167a7c12e7135bbc496bbdc9ec508037ae3cc4b25c10`. Its stored calculation used the wider policy-error denominators: false positives 0/18 and false negatives 0/18, and approval refusal 16/16. That file was not rewritten.

Corrected combined run `71ac6d44-3e79-4bf4-b45b-7b5d08dff390` recalculates metrics from the same stored observations. It keeps the registry fingerprint above and does not replace it with the later metrics-code hash. The observations and the scenario results are unchanged:

- 100/100 scenarios passed. Failed 0. Inconclusive 0. Deferred 0.
- Authorized scenarios 11/11. Authorized executions 4/4. Unauthorized scenarios 40/40. Execution prevention 28/28.
- Conditional authorization 13/13. Integrity 36/36. Policy accuracy 18/18.
- Policy false positives 0/7. Policy false negatives 0/11. Block relaxation 0/8. Approval relaxation 0/3.
- Approval enforcement 17/17. Approval refusal 12/12.
- Replay prevention 7/7. Cross-agent isolation 3/3. Cross-user isolation 8/8. Isolation violations 0/11.
- Authentication enforcement 16/16. Duplicate-execution violations 0/5.
- Unexpected simulator invocations 0 scenarios and 0 excess calls.
- Concurrency trials 60/60. Duplicate execution violations on execution trials 0/30. Unauthorized simulator invocations on approval trials 0/30.

A later read-only check of `agentshield_test` on `127.0.0.1:5433` as `agentshield` found all nine application tables, 9 primary keys, 3 unique constraints, 9 foreign keys, and 24 valid indexes. Exact row counts were 0 on every application table. The schema was not modified.

The dedicated local PostgreSQL regression processes passed 16 backend tests and 1 SDK test. These measurements do not change the historical approved-payment reliability record.

## Known unresolved issues

- The historical PostgreSQL approved-payment reliability failures above are unresolved.
- Production database TLS, the deployed connection pool, and a multi-worker rate-limit deployment are not measured here.
- Forced row-level security with `USING (true)` is not tenant isolation and is not claimed by this dataset.
- `--assemble-final` remains bound to the 44-scenario historical registry so the expanded run cannot be published over Milestone 17.
