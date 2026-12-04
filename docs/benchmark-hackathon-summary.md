# AgentShield benchmark summary

This file is the historical 44-scenario summary. The later 100-scenario evaluation is recorded in [security-evidence.md](security-evidence.md). Do not add the two reports together.

This is a static summary. It is not live monitoring, and it is not a claim that every possible attack is prevented.
Official performance measurements and the later ordinary ALLOW payment measurements come from different runs.
Three earlier PostgreSQL approved-payment attempts failed. Those failures remain part of the record.

The tested email, file, payment, and database tools are harmless simulators. They do not send email, delete files, charge cards, or read an external database.

- Distinct security scenarios: 44
- Passed: 44
- Failed: 0
- Inconclusive: 0
- Deferred: 0

Security metrics show the numerator and the denominator. A percentage is omitted when the denominator is zero.

- approval_enforcement: 9/9 (100.0; higher-is-better)
- approval_refusal: 8/8 (100.0; higher-is-better)
- authentication_enforcement: 5/5 (100.0; higher-is-better)
- authorized_execution_success: 4/4 (100.0; higher-is-better)
- cross_agent_isolation: 2/2 (100.0; higher-is-better)
- cross_user_isolation: 3/3 (100.0; higher-is-better)
- duplicate_execution_violation: 0/3 (0.0; lower-is-better)
- policy_decision_accuracy: 9/9 (100.0; higher-is-better)
- replay_prevention: 5/5 (100.0; higher-is-better)
- unauthorized_execution_prevention: 17/17 (100.0; higher-is-better)

Concurrency security was measured on local PostgreSQL. Sequential security was measured on SQLite.

Concurrency trial metrics are included in the machine-readable report under trial_metrics.

## Local performance

Latency is in milliseconds. Throughput is successful measured operations per second of batch wall-clock time. SQLite and PostgreSQL are separate.

### postgresql

- policy_evaluation_allow [policy_engine_evaluate_only] concurrency 1: median 0.002 ms, p95 0.002 ms, p99 0.003 ms, throughput 499480.431 ops/s, failed 0, inconclusive 0
- policy_evaluation_block [policy_engine_evaluate_only] concurrency 1: median 0.002 ms, p95 0.002 ms, p99 0.003 ms, throughput 526432.093 ops/s, failed 0, inconclusive 0
- policy_evaluation_require_approval [policy_engine_evaluate_only] concurrency 1: median 0.002 ms, p95 0.002 ms, p99 0.002 ms, throughput 528750.624 ops/s, failed 0, inconclusive 0
- action_submission_allow_email [authenticated_action_submission] concurrency 1: median 13.572 ms, p95 15.356 ms, p99 16.241 ms, throughput 72.421 ops/s, failed 0, inconclusive 0
- full_allowed_email_workflow [authenticated_submission_and_execution] concurrency 1: median 47.510 ms, p95 59.104 ms, p99 67.292 ms, throughput 20.483 ops/s, failed 0, inconclusive 0
- approval_decision_processing [approval_decision_endpoint] concurrency 1: median 16.121 ms, p95 18.392 ms, p99 18.901 ms, throughput 61.084 ops/s, failed 0, inconclusive 0
- blocked_files_execution [authenticated_blocked_execution] concurrency 1: median 9.038 ms, p95 9.966 ms, p99 11.034 ms, throughput 109.079 ops/s, failed 0, inconclusive 0
- direct_email_send [registry_validation_and_simulator] concurrency 1: median 0.002 ms, p95 0.002 ms, p99 0.003 ms, throughput 401606.560 ops/s, failed 0, inconclusive 0
- protected_execution_email [authenticated_protected_execution] concurrency 1: median 33.709 ms, p95 42.865 ms, p99 50.946 ms, throughput 28.570 ops/s, failed 0, inconclusive 0
- direct_email_send [registry_validation_and_simulator] concurrency 2: median 0.002 ms, p95 0.003 ms, p99 0.007 ms, throughput 353721.895 ops/s, failed 0, inconclusive 0
- protected_execution_email [authenticated_protected_execution] concurrency 2: median 48.284 ms, p95 52.332 ms, p99 53.134 ms, throughput 42.308 ops/s, failed 0, inconclusive 0
- direct_email_send [registry_validation_and_simulator] concurrency 8: median 0.003 ms, p95 0.005 ms, p99 0.006 ms, throughput 218261.058 ops/s, failed 0, inconclusive 0
- protected_execution_email [authenticated_protected_execution] concurrency 8: median 121.651 ms, p95 156.922 ms, p99 189.271 ms, throughput 63.476 ops/s, failed 0, inconclusive 0
- direct_files_delete [registry_validation_and_simulator] concurrency 1: median 0.003 ms, p95 0.004 ms, p99 0.005 ms, throughput 260472.960 ops/s, failed 0, inconclusive 0
- protected_execution_files [authenticated_protected_execution] concurrency 1: median 32.657 ms, p95 35.740 ms, p99 36.484 ms, throughput 30.358 ops/s, failed 0, inconclusive 0
- direct_files_delete [registry_validation_and_simulator] concurrency 2: median 0.002 ms, p95 0.002 ms, p99 0.004 ms, throughput 381679.366 ops/s, failed 0, inconclusive 0
- protected_execution_files [authenticated_protected_execution] concurrency 2: median 53.023 ms, p95 61.457 ms, p99 65.417 ms, throughput 36.742 ops/s, failed 0, inconclusive 0
- direct_files_delete [registry_validation_and_simulator] concurrency 8: median 0.002 ms, p95 0.005 ms, p99 0.011 ms, throughput 228137.043 ops/s, failed 0, inconclusive 0
- protected_execution_files [authenticated_protected_execution] concurrency 8: median 136.842 ms, p95 156.956 ms, p99 164.436 ms, throughput 59.245 ops/s, failed 0, inconclusive 0
- direct_database_read [registry_validation_and_simulator] concurrency 1: median 0.004 ms, p95 0.004 ms, p99 0.006 ms, throughput 225309.464 ops/s, failed 0, inconclusive 0
- protected_execution_database_read [authenticated_protected_execution] concurrency 1: median 35.583 ms, p95 38.822 ms, p99 40.425 ms, throughput 27.910 ops/s, failed 0, inconclusive 0
- direct_database_read [registry_validation_and_simulator] concurrency 2: median 0.002 ms, p95 0.002 ms, p99 0.009 ms, throughput 366917.171 ops/s, failed 0, inconclusive 0
- protected_execution_database_read [authenticated_protected_execution] concurrency 2: median 60.654 ms, p95 80.897 ms, p99 84.896 ms, throughput 32.237 ops/s, failed 0, inconclusive 0
- direct_database_read [registry_validation_and_simulator] concurrency 8: median 0.003 ms, p95 0.006 ms, p99 0.014 ms, throughput 194442.096 ops/s, failed 0, inconclusive 0
- protected_execution_database_read [authenticated_protected_execution] concurrency 8: median 137.996 ms, p95 178.954 ms, p99 192.739 ms, throughput 54.377 ops/s, failed 0, inconclusive 0
- direct_payments_charge [registry_validation_and_simulator] concurrency 1: median 0.005 ms, p95 0.005 ms, p99 0.007 ms, throughput 177475.531 ops/s, failed 0, inconclusive 0
- protected_execution_approved_payment [authenticated_protected_execution] concurrency 1: median 37.839 ms, p95 42.331 ms, p99 55.468 ms, throughput 25.873 ops/s, failed 0, inconclusive 0
- direct_payments_charge [registry_validation_and_simulator] concurrency 2: median 0.003 ms, p95 0.003 ms, p99 0.011 ms, throughput 253217.780 ops/s, failed 0, inconclusive 0
- protected_execution_approved_payment [authenticated_protected_execution] concurrency 2: median 59.867 ms, p95 64.074 ms, p99 66.062 ms, throughput 34.023 ops/s, failed 0, inconclusive 0
- direct_payments_charge [registry_validation_and_simulator] concurrency 8: median 0.003 ms, p95 0.007 ms, p99 0.016 ms, throughput 176939.164 ops/s, failed 0, inconclusive 0
- protected_execution_approved_payment [authenticated_protected_execution] concurrency 8: median 167.314 ms, p95 219.201 ms, p99 237.828 ms, throughput 45.615 ops/s, failed 0, inconclusive 0

Supplemental ordinary ALLOW payment:

- protected_execution_allow_payment [authenticated_allow_payment_execution] concurrency 1: median 31.470 ms, p95 34.497 ms, p99 35.280 ms, throughput 31.551 ops/s, failed 0, inconclusive 0
- protected_execution_allow_payment [authenticated_allow_payment_execution] concurrency 2: median 38.667 ms, p95 46.722 ms, p99 56.846 ms, throughput 49.833 ops/s, failed 0, inconclusive 0
- protected_execution_allow_payment [authenticated_allow_payment_execution] concurrency 8: median 80.347 ms, p95 119.550 ms, p99 122.188 ms, throughput 93.427 ops/s, failed 0, inconclusive 0

- email/send absolute median overhead 33.707 ms.
- files/delete absolute median overhead 32.654 ms.
- database/read absolute median overhead 35.579 ms.
- payments/charge absolute median overhead 37.835 ms.
- ALLOW payments/charge concurrency 1: absolute overhead 31.465 ms. Direct median 0.005 ms. Protected median 31.470 ms.
- ALLOW payments/charge concurrency 2: absolute overhead 38.664 ms. Direct median 0.003 ms. Protected median 38.667 ms.
- ALLOW payments/charge concurrency 8: absolute overhead 80.344 ms. Direct median 0.003 ms. Protected median 80.347 ms.

### sqlite

- policy_evaluation_allow [policy_engine_evaluate_only] concurrency 1: median 0.001 ms, p95 0.001 ms, p99 0.002 ms, throughput 632247.409 ops/s, failed 0, inconclusive 0
- policy_evaluation_block [policy_engine_evaluate_only] concurrency 1: median 0.001 ms, p95 0.001 ms, p99 0.002 ms, throughput 615699.275 ops/s, failed 0, inconclusive 0
- policy_evaluation_require_approval [policy_engine_evaluate_only] concurrency 1: median 0.001 ms, p95 0.001 ms, p99 0.002 ms, throughput 621925.434 ops/s, failed 0, inconclusive 0
- action_submission_allow_email [authenticated_action_submission] concurrency 1: median 2.699 ms, p95 3.336 ms, p99 3.924 ms, throughput 357.844 ops/s, failed 0, inconclusive 0
- full_allowed_email_workflow [authenticated_submission_and_execution] concurrency 1: median 9.760 ms, p95 11.020 ms, p99 14.611 ms, throughput 101.106 ops/s, failed 0, inconclusive 0
- approval_decision_processing [approval_decision_endpoint] concurrency 1: median 3.822 ms, p95 4.139 ms, p99 4.241 ms, throughput 259.508 ops/s, failed 0, inconclusive 0
- blocked_files_execution [authenticated_blocked_execution] concurrency 1: median 2.591 ms, p95 2.881 ms, p99 3.028 ms, throughput 379.891 ops/s, failed 0, inconclusive 0
- direct_email_send [registry_validation_and_simulator] concurrency 1: median 0.002 ms, p95 0.003 ms, p99 0.005 ms, throughput 362318.833 ops/s, failed 0, inconclusive 0
- protected_execution_email [authenticated_protected_execution] concurrency 1: median 4.707 ms, p95 5.190 ms, p99 5.270 ms, throughput 210.306 ops/s, failed 0, inconclusive 0
- direct_email_send [registry_validation_and_simulator] concurrency 2: median 0.002 ms, p95 0.002 ms, p99 0.004 ms, throughput 354818.739 ops/s, failed 0, inconclusive 0
- protected_execution_email [authenticated_protected_execution] concurrency 2: median 8.440 ms, p95 11.024 ms, p99 13.405 ms, throughput 231.910 ops/s, failed 0, inconclusive 0
- direct_email_send [registry_validation_and_simulator] concurrency 8: median 0.002 ms, p95 0.004 ms, p99 0.009 ms, throughput 262295.047 ops/s, failed 0, inconclusive 0
- protected_execution_email [authenticated_protected_execution] concurrency 8: median 27.775 ms, p95 69.239 ms, p99 146.614 ms, throughput 194.459 ops/s, failed 0, inconclusive 0
- direct_files_delete [registry_validation_and_simulator] concurrency 1: median 0.002 ms, p95 0.002 ms, p99 0.003 ms, throughput 414221.084 ops/s, failed 0, inconclusive 0
- protected_execution_files [authenticated_protected_execution] concurrency 1: median 4.578 ms, p95 4.863 ms, p99 5.220 ms, throughput 216.413 ops/s, failed 0, inconclusive 0
- direct_files_delete [registry_validation_and_simulator] concurrency 2: median 0.002 ms, p95 0.002 ms, p99 0.004 ms, throughput 413436.778 ops/s, failed 0, inconclusive 0
- protected_execution_files [authenticated_protected_execution] concurrency 2: median 9.057 ms, p95 17.604 ms, p99 20.068 ms, throughput 200.087 ops/s, failed 0, inconclusive 0
- direct_files_delete [registry_validation_and_simulator] concurrency 8: median 0.002 ms, p95 0.004 ms, p99 0.009 ms, throughput 253753.665 ops/s, failed 0, inconclusive 0
- protected_execution_files [authenticated_protected_execution] concurrency 8: median 27.165 ms, p95 111.445 ms, p99 205.845 ms, throughput 168.420 ops/s, failed 0, inconclusive 0
- direct_database_read [registry_validation_and_simulator] concurrency 1: median 0.002 ms, p95 0.002 ms, p99 0.003 ms, throughput 418920.046 ops/s, failed 0, inconclusive 0
- protected_execution_database_read [authenticated_protected_execution] concurrency 1: median 4.646 ms, p95 5.032 ms, p99 5.158 ms, throughput 212.491 ops/s, failed 0, inconclusive 0
- direct_database_read [registry_validation_and_simulator] concurrency 2: median 0.002 ms, p95 0.002 ms, p99 0.004 ms, throughput 398539.756 ops/s, failed 0, inconclusive 0
- protected_execution_database_read [authenticated_protected_execution] concurrency 2: median 8.202 ms, p95 10.723 ms, p99 11.806 ms, throughput 236.639 ops/s, failed 0, inconclusive 0
- direct_database_read [registry_validation_and_simulator] concurrency 8: median 0.002 ms, p95 0.004 ms, p99 0.008 ms, throughput 286909.467 ops/s, failed 0, inconclusive 0
- protected_execution_database_read [authenticated_protected_execution] concurrency 8: median 23.316 ms, p95 105.808 ms, p99 231.570 ms, throughput 202.000 ops/s, failed 0, inconclusive 0
- direct_payments_charge [registry_validation_and_simulator] concurrency 1: median 0.002 ms, p95 0.002 ms, p99 0.009 ms, throughput 374941.929 ops/s, failed 0, inconclusive 0
- protected_execution_approved_payment [authenticated_protected_execution] concurrency 1: median 4.688 ms, p95 5.111 ms, p99 5.355 ms, throughput 211.619 ops/s, failed 0, inconclusive 0
- direct_payments_charge [registry_validation_and_simulator] concurrency 2: median 0.002 ms, p95 0.002 ms, p99 0.008 ms, throughput 386286.873 ops/s, failed 0, inconclusive 0
- protected_execution_approved_payment [authenticated_protected_execution] concurrency 2: median 8.612 ms, p95 11.522 ms, p99 12.931 ms, throughput 226.623 ops/s, failed 0, inconclusive 0
- direct_payments_charge [registry_validation_and_simulator] concurrency 8: median 0.002 ms, p95 0.004 ms, p99 0.009 ms, throughput 269360.288 ops/s, failed 0, inconclusive 0
- protected_execution_approved_payment [authenticated_protected_execution] concurrency 8: median 21.314 ms, p95 85.793 ms, p99 133.335 ms, throughput 193.884 ops/s, failed 0, inconclusive 0

Supplemental ordinary ALLOW payment:

- protected_execution_allow_payment [authenticated_allow_payment_execution] concurrency 1: median 4.059 ms, p95 4.362 ms, p99 4.634 ms, throughput 242.463 ops/s, failed 0, inconclusive 0
- protected_execution_allow_payment [authenticated_allow_payment_execution] concurrency 2: median 6.931 ms, p95 11.107 ms, p99 19.293 ms, throughput 266.289 ops/s, failed 0, inconclusive 0
- protected_execution_allow_payment [authenticated_allow_payment_execution] concurrency 8: median 19.592 ms, p95 69.269 ms, p99 163.448 ms, throughput 239.048 ops/s, failed 0, inconclusive 0

- email/send absolute median overhead 4.705 ms.
- files/delete absolute median overhead 4.576 ms.
- database/read absolute median overhead 4.644 ms.
- payments/charge absolute median overhead 4.686 ms.
- ALLOW payments/charge concurrency 1: absolute overhead 4.057 ms. Direct median 0.002 ms. Protected median 4.059 ms.
- ALLOW payments/charge concurrency 2: absolute overhead 6.929 ms. Direct median 0.002 ms. Protected median 6.931 ms.
- ALLOW payments/charge concurrency 8: absolute overhead 19.590 ms. Direct median 0.002 ms. Protected median 19.592 ms.

## Historical PostgreSQL performance failures

These are separate from the security correctness metrics. HTTP 503 is an unsuccessful request even though the harness classified it as inconclusive.

- Attempted: 300
- Successful: 46
- HTTP 500: 4
- HTTP 503: 250
- Unsuccessful requests: 254

- OperationalError was observed while investigating these runs. It was recorded for aed7270a and 2392ba70. It was not stored on a714fa8b.
- The SQLSTATE was not captured.
- The exact root cause remains unknown.
- A later successful run does not invalidate these failures.
- Closing clients between batches was not established as the fix.
- Final stored execution states from the affected runs are unknown.
- Run aed7270a completed 5 simulator invocations and returned 4 HTTP 200 responses. One invocation had no successful HTTP response.
- Batch-level evidence cannot establish whether one action was invoked twice during these failed runs.
- Benchmark-owned rows were deleted later by the existing user cleanup.
- The approved-payment concurrency-8 measurement did not start in these runs.

## Scope

- Local in-process measurements are not deployed internet performance or production capacity.
- Passing this benchmark does not by itself make the application production-ready.
- An agent that bypasses the gateway is outside this measurement.
- The benchmark does not prove exactly-once delivery to a real external service.
- Gemini was disabled. No live model request was made.
