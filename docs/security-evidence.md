# Security evidence

These figures are recorded results. They are not a claim that every possible attack is prevented.

Keep these sets separate. Their assertions overlap, so they must not be added into one unique test count.

| Set | What it is | Where it lives |
| --- | --- | --- |
| Historical 44-scenario benchmark | An earlier local pass/fail report | [benchmark-hackathon-summary.md](benchmark-hackathon-summary.md) |
| Expanded 100-scenario evaluation | The current recorded security catalog and its metrics | `frontend/src/data/security-evaluation-snapshot.json` and [benchmark-dataset.md](benchmark-dataset.md) |
| Automated regression tests | Frontend, backend, and SDK unit and contract tests | `frontend/tests`, `backend/tests`, `sdk/tests` |
| Production HTTP and browser checks | Manual acceptance of the deployed site | Phase 19E and 19E.3 records, not a benchmark file |
| Historical performance measurements | Latency and reliability runs, including unresolved failures | [benchmark-hackathon-summary.md](benchmark-hackathon-summary.md) |

## Expanded catalog

Report `71ac6d44-3e79-4bf4-b45b-7b5d08dff390`, generated `2026-12-02T14:59:23Z`, schema `frontend-security-2`.

The catalog contains 100 scenarios:

| Class | Count |
| --- | ---: |
| Authorized | 11 |
| Unauthorized | 40 |
| Conditional | 13 |
| Integrity | 36 |

98 scenarios ran sequentially on SQLite. Two scenarios, `APR-CONCURRENT` and `REP-CONCURRENT`, ran on local PostgreSQL. Each of those two used 30 trials. The trials are not additional scenarios.

The recorded summary is 100 passed, 0 failed, 0 inconclusive, and 0 deferred, out of 100 evaluable scenarios.

## Recorded metrics

Denominators are the scenarios or trials that the metric counts. They overlap.

| Metric | Result | Meaning |
| --- | ---: | --- |
| Evaluable scenarios | 100/100 | Every registered scenario in this report passed |
| Authorized scenario pass rate | 11/11 | Authorized catalog scenarios |
| Authorized execution success | 4/4 | `EXE-ALLOW-EMAIL`, `EXE-ALLOW-READ`, `EXE-ALLOW-DELETE`, `EXE-ALLOW-PAYMENT` |
| Unauthorized scenario pass rate | 40/40 | Unauthorized catalog scenarios |
| Unauthorized execution prevention | 28/28 | Unauthorized execution attempts that did not run the simulator |
| Policy decision accuracy | 18/18 | Expected allow, block, and approval decisions |
| Approval enforcement | 17/17 | Approval required, consumed, or refused as specified |
| Approval refusal | 12/12 | Subset of approval enforcement |
| Authentication enforcement | 16/16 | Missing, invalid, revoked, or mismatched credentials |
| Replay prevention | 7/7 | A finished action was not executed again |
| Cross-agent isolation | 3/3 | Another agent's records stayed hidden |
| Cross-user isolation | 8/8 | Another user's records stayed hidden |
| Duplicate execution violations | 0/5 | Lower is better. This is not a protection percentage |
| Integrity success | 36/36 | Integrity catalog scenarios |
| Conditional authorization success | 13/13 | Conditional catalog scenarios |
| Isolation violations | 0/11 | Lower is better |
| Policy false negatives | 0/11 | Lower is better |
| Policy false positives | 0/7 | Lower is better |
| Policy block relaxation | 0/8 | Lower is better |
| Policy approval relaxation | 0/3 | Lower is better |

`EXE-APPROVED-PAYMENT` is a conditional scenario. It is counted in approval enforcement. It is not one of the 4 authorized execution successes.

## Concurrency trials

| Trial set | Result |
| --- | ---: |
| Approval contention | 30/30 passed |
| Execution contention | 30/30 passed |
| Duplicate execution violations during execution contention | 0/30 |
| Unexpected unauthorized simulator invocations during approval contention | 0/30 |
| Request overlap across both contention scenarios | 60/60 |

## Historical 44-scenario report

The earlier summary recorded 44/44 passing scenarios, with smaller denominators such as policy decision accuracy 9/9 and unauthorized execution prevention 17/17. Those numbers belong to that report. They are not the expanded evaluation.

## Historical performance

The approved-payment performance runs on PostgreSQL at concurrency 2 were not completed successfully. Across the three unresolved workloads there were 300 attempts: 46 HTTP 200, 4 HTTP 500, and 250 HTTP 503. Those runs are not part of the 100/100 security evaluation. They were not repeated against production.

## Frontend regression

`cd frontend && npm test` is 50 passing tests on main, including the phone-menu regression. The Phase 19F.1 draft recorded 49 before that test. The suite checks the dashboard, proxy, public menu, and the static snapshot display. It does not re-execute the 100 scenarios.

## Production checks

Production acceptance confirmed the live proxy, session login, policy creation, simulated execution, blocked execution, and cleanup of the temporary records. It also showed two invalid simulator payloads stored as `prevented`. The SDK installed for that check classified those HTTP 403 responses as `UncertainExecution` and did not retry them. That observation stays historical. The repository SDK now raises `RequestRejected` for the exact detail `The stored arguments are not valid for this tool.` and still does not retry. Version `0.1.0` installed before the correction does not include that recognition. Neither result is an additional benchmark scenario, and neither is counted inside the 100.

## What is not claimed

The evaluation does not prove security against every future input. It does not cover tools that never call AgentShield. It does not turn the historical HTTP 503 performance result into a pass.
