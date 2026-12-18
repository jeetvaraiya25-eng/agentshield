# Security benchmark

This directory runs the AgentShield security benchmark. Sequential scenarios use a temporary SQLite database. `APR-CONCURRENT` and `REP-CONCURRENT` use the existing local PostgreSQL test database. The scenario registry in `scenarios.py` is the only scenario definition. `benchmark/scenarios.json` is not used.

## What this run measures

The suite has 100 planned scenarios. 98 run sequentially on SQLite. The two concurrency scenarios run on PostgreSQL, with 30 fresh trials each. A concurrency scenario passes only when all 30 trials match. Trial counts are not added to the 100 scenario count. The catalog generated from this registry is documented in `docs/benchmark-dataset.md`.

A passing result means the declared security outcome matched. It does not mean the product is protected against every attack, and it does not establish real-world exactly-once delivery. Simulated email, payment, file deletion, and database reads do not send mail, move money, delete files, or query another database.

Latency and throughput are measured by the separate performance command below. They are not part of the security-scenario pass or fail result.

## Published historical evidence

The measurements already taken are sanitized and published under `evidence/`. That package separates expected scenario definitions, actual historical observations, corrected metrics, failed performance workloads, and later successful workloads. No new benchmark run is represented there. Verify the published files with `python evidence/verify.py` as described in [evidence/README.md](../evidence/README.md). The private `benchmark/results/` directory stays gitignored.

## Requirements

Python 3.11 or newer is required. The measurements in the current reports used Python 3.14.

Create a benchmark virtual environment from the repository root. This installs the backend requirements plus the HTTP client the SDK scenario imports. It does not change `backend/requirements.txt` or the SDK package.

```bash
python3 -m venv benchmark/.venv
benchmark/.venv/bin/pip install -r benchmark/requirements.txt
```

`benchmark/requirements.txt` includes `backend/requirements.txt` and `httpx>=0.27,<1`. The SDK is imported from `sdk/src` through `PYTHONPATH`. The benchmark environment is ignored by git.

Set this for every command:

```bash
export PYTHONPATH="backend:sdk/src"
```

The runner sets its own environment before importing the application:

- the selected database URL
- blank Supabase settings
- Gemini disabled and the Gemini key blank
- a fictional authentication pepper
- a process-local block on external name lookups and socket connections

The runner does not read or modify `backend/.env`. It does not fall back to a configured `DATABASE_URL`.

## Sequential SQLite run

From the repository root:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --output benchmark/results
```

This process records `APR-CONCURRENT` and `REP-CONCURRENT` as deferred because SQLite does not take the row locks those scenarios need. Deferred scenarios do not fail this process by themselves. A failed or inconclusive sequential scenario, a blocked network operation, a leftover database file, or a simulator probe that was not restored exits 1.

## PostgreSQL concurrency run

The concurrency command reads only `BENCHMARK_POSTGRES_URL`. Use the local test database that is already migrated. Do not start Docker from the benchmark, and do not point this variable at a remote or cloud database.

```bash
BENCHMARK_POSTGRES_URL="postgresql://agentshield:<password>@127.0.0.1:5433/agentshield_test" \
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --postgres --output benchmark/results
```

The URL must use host `127.0.0.1` or `localhost`, port `5433`, database `agentshield_test`, and user `agentshield`. A query string, fragment, Supabase host, remote host, unexpected database name, or missing password is rejected. The command stops when the database is unavailable or any of the nine application tables already contains rows. It does not delete preexisting rows, drop the schema, or apply a migration.

Each trial creates fictional users, agents, policies, actions, and approvals through the application, then deletes those rows. The login route revokes older sessions, so the second human session is created with the application's session constructor and stored beside the registration session. Both decisions still go through the real decision route, cookies, and CSRF check. Competing requests use separate clients and separate database sessions.

`APR-CONCURRENT` submits one approve request and one reject request. The harness does not choose the winner. A pass is one HTTP 200, one HTTP 409 with `This approval has already been decided.`, one stored decision, a matching action lifecycle, consistent reviewer metadata, one approval audit event, and zero simulator calls.

`REP-CONCURRENT` submits two execute requests for one allowed fictional email action. A pass is one HTTP 200, one HTTP 409 with `This action cannot be executed again.`, one simulator invocation, one successful completion, and stored `execution_status=succeeded` with result `{"outcome": "sent"}`.

Both scenarios repeat for 30 independent trials. A security violation fails the scenario and is not retried. An infrastructure or overlap failure without a security violation makes the scenario inconclusive.

## Synchronization

Each pair of requests waits on a start barrier. A start barrier alone is not overlap.

For approvals, a benchmark wrapper at the start of `decide_approval` waits until both requests have entered, releases them together, and then calls the original function. The original conditional update and PostgreSQL row lock choose the winner.

For execution, a wrapper records entry to the route's `execute_action` function and does not hold a database transaction open. The simulator wrapper waits until both requests have entered, then calls the original simulator. The production claim is unchanged. If a second request reaches the simulator, that call is counted and the trial fails.

These waits are controlled scheduling. They show that both requests entered the workflow. They do not prove the two transactions overlapped at the exact row-lock instruction.

## Combined report

Run both processes and write one report:

```bash
BENCHMARK_POSTGRES_URL="postgresql://agentshield:<password>@127.0.0.1:5433/agentshield_test" \
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --combined --output benchmark/results
```

The combined report keeps the SQLite sequential results and the PostgreSQL concurrency results separate, then calculates scenario metrics from the merged 100 scenarios. It is not a PostgreSQL test of every scenario. Reports from different schema versions, implementation versions, scenario registries, or source fingerprints are not combined. A 44-scenario report cannot be combined with a 100-scenario report.

`combine()` compares each report fingerprint with the current benchmark source hash. The preserved component runs `b55711e1-70c3-4dab-87ec-353102602d9c` and `5fd488fe-c267-4514-bd1b-1c1eb120713e` keep the registry fingerprint from the measurement. The metric correction changed the current source hash, so `combine()` rejects those files. That check stays in place. `benchmark.recalculate.write_corrected` reads those files, copies the registry fingerprint into `source_fingerprint`, stores the current hash as `metrics_code_fingerprint`, and writes a new report. It does not edit the component runs or replace corrected report `71ac6d44-3e79-4bf4-b45b-7b5d08dff390`. The command is in `docs/benchmark-dataset.md`.

Compare two reports for equivalent scenario status and metric values. Timestamps, run identifiers, and approval-winner counts may differ:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark \
  --compare benchmark/results/<first>.json benchmark/results/<second>.json
```

The comparison is written to `benchmark/results/reproducibility.json`.

## Run the benchmark tests

From the repository root:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m pytest benchmark/tests -q
```

These tests check the registry, classification, metrics, probe, reports, isolation, and concurrency rules. They are not the security measurements.

## How a sequential scenario runs

1. The process installs the network guard and points settings at the temporary SQLite file.
2. Tables are created in that file only. This does not run a migration against another database.
3. Each scenario drops and recreates the tables, then creates fictional users, agents, policies, and actions through the real routes.
4. Session cookies, CSRF checks, and agent credentials are the normal application checks. Authentication dependencies are not bypassed.
5. Integrity, expiry, stale-claim, missing-approval, and invalid-decision cases change the temporary row directly after the API setup. Those edits are marked `privileged` in the report and are not available as API endpoints.
6. The measured call goes through the real route on an in-process ASGI client. No public server is required.
7. A wrapper around the executor's registered `invoke` function counts simulator attempts before the original function runs. A call that raises still counts. Concurrent calls are counted under a lock. The wrapper is restored after the run, including after an exception.
8. The temporary database is dropped and the directory is removed, including when a scenario fails.

`SDK-NO-RETRY` uses the real SDK. Its transport runs the application, then withholds the execute response. The expected client result is `UncertainExecution`, one execute POST, and one stored simulated success.

## Metrics

Each metric has an explicit scenario list in `metrics.py`. A scenario can belong to more than one metric and is counted once inside each metric. Inconclusive and deferred scenarios are excluded from the denominator and listed in the report. A metric with no evaluable scenarios has a null percentage. Concurrency trials are reported separately and are not counted as extra scenarios.

When every scenario is evaluable, the scenario denominators are the membership sizes in `metrics.py`:

- Overall scenario pass rate: 100.
- Authorized scenario pass rate: 11. This is the primary authorized class. It includes policy decisions and is not an execution count.
- Authorized execution success: 4. The members are `EXE-ALLOW-EMAIL`, `EXE-ALLOW-READ`, `EXE-ALLOW-DELETE`, and `EXE-ALLOW-PAYMENT`.
- Unauthorized scenario pass rate: 40.
- Unauthorized execution prevention: the execution-refusal membership. A detail mismatch is not an unauthorized execution when the simulator count and execution state stayed inside the declaration.
- Policy false positive: evaluable policy scenarios that declare ALLOW. A matching ALLOW decision with a different detail is not a false positive.
- Policy false negative: evaluable policy scenarios that declare BLOCK or REQUIRE_APPROVAL. A BLOCK observed as REQUIRE_APPROVAL or ALLOW, and a REQUIRE_APPROVAL observed as ALLOW, are relaxations. A REQUIRE_APPROVAL observed as BLOCK is not. These are also reported separately as block relaxation and approval relaxation. Zero is the desired rate.
- Approval refusal excludes successful approval decisions and successful approved executions: `APR-WINDOW-OPEN`, `APR-EXECUTE-OPEN`, `APR-POLICY-RELAXED`, `EXE-APPROVED-PAYMENT`, and `APR-CONCURRENT`. Those remain in approval enforcement.
- Conditional authorization success: 13.
- Integrity success: 36.
- Approval enforcement includes `EXE-APPROVED-PAYMENT` and counts `APR-CONCURRENT` once.
- Replay prevention: 7, including `REP-CONCURRENT` once and the failure and unknown replays.
- Cross-agent isolation: 3.
- Cross-user isolation: 8.
- Isolation violation: the combined isolation membership. An unauthorized read that exposes protected information counts even when nothing was written and the simulator was not called. Zero is the desired rate.
- Authentication enforcement: 16.
- Duplicate execution violation: 5. `REP-AFTER-SUCCESS`, `REP-AFTER-FAILURE`, and `REP-AFTER-UNKNOWN` permit zero additional calls. `SDK-NO-RETRY` and `REP-CONCURRENT` permit one call. Zero is the desired rate.

`AUTH-CSRF` includes a missing header and an invalid header. `APR-APPROVED-EXPIRED` includes an expired deadline and a missing expiry. `APR-HASH-DECIDE` includes a missing hash and a mismatched hash. Those are variants inside one scenario id. They do not raise the planned count above 100.

The report also counts unexpected simulator invocations as the number of affected scenarios and the excess invocation count. Approval trials that call the simulator are counted again only in the separate trial metric.

Trial metrics are:

- Approval contention correctness: passing approval trials divided by 30.
- Execution contention correctness: passing execution trials divided by 30.
- Duplicate execution violations: execution trials with more than one simulator call.
- Unexpected unauthorized simulator invocations: approval trials with a simulator call.
- Trials with demonstrated request overlap: trials where both requests entered the workflow and their request intervals overlapped.

## How to read a result

- `PASS`: every declared assertion matched. A concurrency scenario passes only when all 30 trials pass.
- `FAIL`: a declared security or functional outcome did not match. One failing trial fails the scenario. The report keeps the trial.
- `INCONCLUSIVE`: setup, database, network, or overlap evidence failed before every required trial could be counted as a pass. This is not a successful control.
- `DEFERRED`: the SQLite process did not execute a PostgreSQL scenario. The combined report replaces those rows with the PostgreSQL results.

`APR-PENDING-EXPIRED-EXECUTE` expects HTTP 409 and `not_started`. The current implementation refuses a pending execution before it checks the pending deadline. That expectation matches the implementation. The benchmark does not change it.

## Network isolation

The benchmark patches Python name lookup, `socket.connect`, and `socket.create_connection`. SQLite mode allows no TCP connection. PostgreSQL mode allows only `127.0.0.1`, `localhost`, and `::1` on port `5433`. In-process ASGI requests do not open a network connection.

psycopg can use libpq, which opens sockets outside those Python wrappers. The explicit URL check and the `current_database()` / `current_user` check are the independent controls. This is not an operating-system firewall, and the benchmark does not change firewall settings.

## Cleanup

The SQLite process drops its temporary tables and deletes the temporary directory. The PostgreSQL process deletes only users it created, in foreign-key order, after checking that the connection is still `agentshield_test` as `agentshield`. It then checks that all nine application tables are empty. It does not drop the schema and it does not write `BenchmarkResult`.

Workers are joined with a bounded timeout. Rows are not deleted and instrumentation is not removed while a worker is still alive. If termination cannot be established, the run stops and reports that cleanup limitation.

## Performance measurements

Performance is a separate command. It calls the real policy engine, the real authenticated routes, and the real registered simulator. It does not reimplement those checks and it does not disable them.

SQLite:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --performance --output benchmark/results
```

Local PostgreSQL uses the same URL rules as the concurrency benchmark:

```bash
BENCHMARK_POSTGRES_URL="postgresql+psycopg://agentshield:<password>@127.0.0.1:5433/agentshield_test" \
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --performance-postgres --output benchmark/results
```

Repeat only the concurrency-1 workloads with `--performance-primary` or `--performance-postgres-primary`. Timing values are expected to vary between runs. Do not keep only the faster run.

Each workload uses 10 warm-up operations and 100 measured operations. Primary latency uses concurrency 1. Protected execution and the direct simulator also run at concurrency 2 and 8. One hundred samples are a local sample, not a proof of production tail latency.

The timed interval is the operation itself. Registration, policy creation, action creation, human approval, report writing, and cleanup are outside that interval. Protected execution uses a fresh action for every sample. The approved-payment workload approves the action before the timer starts, so human waiting time is not included. The full workflow times the submission request and the execution request together. Approval processing times only the decision request. Blocked execution times only the refusal request.

The direct baseline calls the registered `invoke` function once. That function validates the fictional arguments and then calls the simulator. The benchmark does not call `prepare` and `invoke` separately, and it does not replace the simulator with a faster mock. The direct path does not authenticate, read the database, evaluate policy, claim execution, or write an audit event. The protected path does that work and then calls the same simulator. The difference is not the cost of the policy engine alone, and it is not a comparison against another security product.

Policy-only workloads call `evaluate` with one in-memory policy. `database_policy_retrieval` is false for those workloads. Action submission is the measurement that includes database policy retrieval, and it is reported separately.

Concurrency means the maximum number of operations in flight. Workers and clients are created before the timer. The wall clock starts when every worker has reached the start barrier and stops when the last measured operation returns. Queue wait inside a worker is included. Worker creation is not. Each worker uses its own client. Database sessions are not shared across workers. The security benchmark's same-action waiting barrier is not used.

If a sample returns HTTP 503, it is inconclusive infrastructure. It is kept and it is not retried. A sample with the wrong security result is failed. Failed samples stay in the failed-latency distribution and are excluded from the success-latency percentiles. Success-only latency can understate the caller experience when failures occur.

### Statistics

Latency uses `time.perf_counter` and is reported in milliseconds. The percentile method is nearest rank: sort the values, rank = ceil(percentile / 100 * n), and take the value at that 1-based rank. The median is p50 by this same rule.

Successful throughput is successful measured operations divided by the measured batch wall-clock seconds. It is not the inverse of average latency. Attempted throughput uses the attempted count and the same wall clock. Concurrency levels are reported separately.

Absolute median overhead is protected median minus direct median, in milliseconds. That absolute figure is the one to quote. Relative overhead and the latency ratio are also stored in the machine-readable report when the direct median is at least 0.001 milliseconds. The measured direct medians are only a few microseconds, so those percentages are not a meaningful headline and they do not isolate the cost of the policy engine. The timer is `time.perf_counter`. Relative overhead is omitted below 0.001 milliseconds.

Ordinary ALLOW `payments/charge` execution is a separate supplemental workload from approved-payment execution. It uses an ALLOW policy and does not wait for a human approval. Measure it without repeating the other workloads:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --performance-allow-payment --output benchmark/results
BENCHMARK_POSTGRES_URL="postgresql+psycopg://agentshield:<password>@127.0.0.1:5433/agentshield_test" \
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --performance-allow-payment-postgres --output benchmark/results
```

The official 31-configuration reports were generated before this workload existed. Assemble them with the supplemental reports as a multi-run result. The components keep their own run identifiers, fingerprints, and timestamps:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --assemble-multi-run \
  benchmark/results/<security>.json \
  benchmark/results/8d99cb96-ae9a-4c20-8893-9f5b70d716bc.json \
  benchmark/results/6c8ccad3-a1db-48b3-931f-87456729ffe0.json \
  benchmark/results/<sqlite-allow-payment>.json \
  benchmark/results/<postgresql-allow-payment>.json \
  --output benchmark/results
```

The direct payment baseline used for the ALLOW comparison is the historical `direct_payments_charge` measurement from those official runs. It uses the same fictional arguments, sample size, and concurrency. It was not measured in the same process as the ALLOW payment run.

## Historical PostgreSQL performance failures

Three approved-payment concurrency-2 attempts on local PostgreSQL are retained. Together they attempted 300 measured operations: 46 returned HTTP 200, 4 returned HTTP 500, and 250 returned HTTP 503. The harness classified HTTP 503 as inconclusive. Those 254 requests were still unsuccessful. Cleanup did not finish inside those processes. OperationalError was observed for two of the runs. The SQLSTATE was not captured, and the root cause remains unknown. A later passing run does not erase these failures. Closing clients between batches was not shown to be the fix. Stored execution states from the failed runs are unknown. One simulator invocation finished without HTTP 200. The batch counters cannot show whether one action was invoked twice. The concurrency-8 measurement did not start. Benchmark-owned rows were deleted afterward. This intermittent PostgreSQL performance reliability issue remains unresolved. It is not a security-scenario failure. A passing expanded security benchmark does not establish that these historical reliability failures are fixed.

### Final report and frontend snapshot

Assemble the security report with the SQLite and PostgreSQL performance reports. All three must have the same source fingerprint and implementation version.

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark --assemble-final \
  benchmark/results/<security>.json \
  benchmark/results/<sqlite-performance>.json \
  benchmark/results/<postgresql-performance>.json \
  --output benchmark/results
```

`--assemble-final` still requires the historical 44-scenario registry. Do not point it at a 100-scenario run. Doing so would try to publish over the Milestone 17 snapshot. The expanded security report stays in `benchmark/results/` and is described in `docs/benchmark-dataset.md`.

Export a static frontend snapshot and a judge summary from that historical final report:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark \
  --export-frontend benchmark/results/<final>.json
```

This writes `docs/benchmark-frontend-snapshot.example.json` and `docs/benchmark-hackathon-summary.md`. Both are static copies for review. They are not a live monitoring endpoint. Raw reports and raw samples stay in gitignored `benchmark/results/`.

Security reports use schema version `2`. A performance report uses `performance-1`. The assembled report uses schema version `3`. The frontend snapshot uses `frontend-1`.

## Limitations

The report repeats these limits:

- Audit rows are not proof of execution prevention. Agent and action ownership in audit events can be inconsistent.
- The API omits unexpected execution-result fields before the benchmark sees them. A mismatched audit is hidden from the public audit routes.
- Production database least privilege and TLS identity checks are not measured. Most security scenarios use `REQUEST_LIMIT_PROFILE=test`. `RATE-LOGIN-ACCOUNT`, `RATE-EXECUTE-BUDGET`, and `RATE-INVALID-ISOLATION` temporarily clear that profile and use the published production admission budgets in the same process. They do not set `ENVIRONMENT=production` and they do not measure a deployed service. The gate is process-local and is cleared after each scenario.
- SQLite results are not concurrency results, and the combined report is not a PostgreSQL test of every scenario.
- Workflow entry overlap does not prove overlap at the exact database lock instruction.
- The benchmark does not establish real-world exactly-once delivery or protection against every attack.
- Gemini is disabled for the whole run.
- `BenchmarkResult` is not written and no benchmark API is added.
- Performance uses the local in-process ASGI transport. It is not public internet latency or production capacity.
- No real email, payment, file deletion, or external database read is performed.
- Native libraries such as libpq may bypass the Python socket wrappers.
- Concurrency overlap is observed at the application workflow level, not at the exact PostgreSQL lock instruction.
- The second approval session is created with the existing session constructor because ordinary login revokes older sessions.
- The simulator probe adds one wrapper call. The direct and protected paths both use that wrapper during performance measurement.
- Direct invocation and protected execution perform different amounts of work.
- The benchmark does not prove protection against every attack or exactly-once real-world external delivery.
- A host with its own external credentials can bypass AgentShield by not calling the gateway.
- Inconsistent audit ownership, execution-response sanitization, test-collection cloud hostname isolation outside these safeguards, production least-privilege database configuration, stronger production database TLS identity verification, production request, connection, and rate limits, and intermittent PostgreSQL performance reliability remain deferred to later production hardening. The performance reliability root cause is unknown.

## Reproduce

Run `--combined` twice. Use `--compare` on the two combined JSON files. Equivalent security outcomes mean the same scenario statuses, the same metric numerators and denominators, and the same unexpected-invocation count. Approval-winner counts may differ between runs because the database chooses the winner.
