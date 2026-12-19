# AgentShield V2 changelog

The hackathon submission is commit `cdbc06c393b0844252e84d48aabebae754763eb8`, tag `hackathon-submission-2026-12-05`. The judges evaluated that version. AgentShield V2 is the later work on branch `agentshield-v2`. It was not the version originally evaluated by the judges.

The tools remain simulators. V2 does not send email, delete files, charge payments, or query an external database. It does not claim complete production-grade security or exactly-once external execution.

## After the submission

- Argument-aware policies add typed conditions for payment amount and recipient, email domain, file path, and database table and row limit.
- A matching version 2 block or approval requirement stays ahead of a broader allow. A version 2 allow that does not match does not narrow a legacy allow.
- Every policy update and delete requires the loaded revision. Older clients that omit it are rejected.
- A database trigger refuses a 101st policy for one agent.
- Approval decisions bind the stored request hash and an expiry. Execution checks that binding again.
- Execution claims move `not_started` to `executing` and commit before the simulator. A second execute is refused. A stale claim becomes `unknown` and is not retried.
- `/health` stays a liveness check. `/ready`, approvals, submissions, and executions probe the live schema. A previous success is not reused.
- The dashboard, proxy, and SDK carry the revision, the condition contract, and the same uncertainty rules. The SDK does not retry an uncertain submission or execution.
- Local security evaluations were rerun for the original 100 scenarios, the 60 concurrency trials, the 23 argument scenarios, the 10 recipient and collection scenarios, and the 14 adversarial scenarios. Historical observation bytes were not replaced.
- The frontend fingerprint is now `frontend-fingerprint-2`. It covers evaluation data, static assets, public evidence files, the lockfile, build configuration, and the API proxy. Earlier reports keep the hash they recorded under the previous coverage. Those hashes are not relabeled.
- The metrics fingerprint is now `metrics-fingerprint-2`. It skips virtual environments, site-packages, caches, and generated results. The historical report still records its original metrics fingerprint, and the evidence verifier still discloses that difference.

## Not yet deployed

Migrations `0005` and `0006` are not on production. The deployment steps are in [Phase 10 deployment runbook](phase10-deployment-runbook.md). Apply `0005` transactionally. Replace the runtime database credential before migration. Do not treat a live preliminary backup as the sole recovery point.
