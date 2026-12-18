# Historical benchmark evidence

This directory publishes the sanitized historical observations behind AgentShield's recorded security evaluation. It is a transparency package for measurements taken on 2 December 2026. It is not a new benchmark run, and it is not a claim that AgentShield is universally secure.

A third party can verify the published figures from this repository alone. The private `benchmark/results/` directory stays gitignored and is not required.

## What is in here

| Path | Contents |
| --- | --- |
| `security/2026-12-02/71ac6d44-corrected/` | Corrected security report, scenario observations, and concurrency trials |
| `security/2026-12-02/83319c0f-pre-correction/` | Earlier combined report, kept distinct from the corrected one |
| `security/2026-12-02/components/` | SQLite component `b55711e1` and PostgreSQL concurrency component `5fd488fe` |
| `security/2026-12-02/observation-comparison.json` | States that the two combined reports share observations and records which denominators differ |
| `performance/historical-failures/` | Failed payment runs `a714fa8b`, `aed7270a`, and `2392ba70` |
| `performance/later-passes/` | Later passing runs `6c8ccad3` and `7703cde3`, stored separately |
| `performance/diagnostic-m18-07.json` | Diagnostic result, stored separately from both groups |
| `dataset/security-dataset-fingerprint.json` | SHA-256 of the tracked expected-outcome file |
| `manifest.json` | Provenance and SHA-256 for every published artifact |
| `HOW-TO-VERIFY.txt` | Short verification instructions |

`frontend/public/evidence/` contains byte-identical copies of the files a visitor can download from the Security Evaluation page. Those copies are checked by the verifier.

## How to verify

From the repository root:

```bash
PYTHONPATH="backend:sdk/src:." python evidence/verify.py
```

The verifier reads only tracked files. It does not need production credentials, Supabase, Gemini, a running backend, or the private results directory. It fails if a published file is missing, malformed, hash-mismatched, or inconsistent with the scenario registry.

It recalculates:

- 100/100 security scenarios, by re-judging the 98 sequential observations with `benchmark.classification.judge` and checking the two concurrency scenarios from their trial records
- 28/28 unauthorized execution prevention, using `benchmark.metrics.calculate` on those re-derived statuses and the stored simulator observations
- 18/18 policy decision accuracy, from the same recalculation
- 60/60 concurrency trials, from the stored trial records
- 46 HTTP 200, 4 HTTP 500, and 250 HTTP 503 across the three historical payment failures

## What the verifier can and cannot re-derive

The 98 sequential scenario statuses are re-derived from the stored `actual` fields and the scenario registry. The 30 execution-contention trials are reclassified with `benchmark.trials.classify_execution_trial`.

The 30 approval-contention trials do not store `approval_rows` or `winner_status`. The original approval classifier cannot be reapplied in full. The verifier checks every field those records do contain and reports the limitation. It does not treat a stored `PASS` label as sufficient on its own for the sequential scenarios or the execution trials.

## Provenance

The security measurements were produced from a dirty worktree at `8a760b09ccf37810adbd48901dd47f3244295da1`. The performance measurements were produced from a dirty worktree at `7badad5a5c080f7c209a40de6468bc1028d219da`. Neither worktree diff was preserved.

Commit `cdbc06c393b0844252e84d48aabebae754763eb8` is the published hackathon tree. It did not produce these measurements. No original benchmark command line was stored in the source artifacts, so none is invented here. Dependency versions were recorded on the performance artifacts and were not recorded on the security artifacts. The diagnostic artifact does not record a git commit.

Checking these files verifies the published artifacts. It does not reproduce the historical environment. SHA-256 checksums establish that a file still has its recorded bytes. They are not independent proof that the original observations were correct.

## Original and corrected reports

`83319c0f` and `71ac6d44` contain the same scenario observations. Their metric denominators differ because `71ac6d44` recalculated membership:

| Metric | Pre-correction | Corrected |
| --- | ---: | ---: |
| Approval refusal | 16/16 | 12/12 |
| Policy false positive | 0/18 | 0/7 |
| Policy false negative | 0/18 | 0/11 |
| Policy block relaxation | not reported | 0/8 |
| Policy approval relaxation | not reported | 0/3 |

No actual outcome was replaced by an expected outcome.

## Historical payment failures

The three failed approved-payment workloads at concurrency 2 remain visible:

| Run | HTTP 200 | HTTP 500 | HTTP 503 |
| --- | ---: | ---: | ---: |
| `a714fa8b` | 18 | 1 | 81 |
| `aed7270a` | 4 | 2 | 94 |
| `2392ba70` | 24 | 1 | 75 |
| Total | 46 | 4 | 250 |

That is 300 measured attempts and 254 unsuccessful HTTP responses. Run `aed7270a` records 5 simulator attempts against 4 HTTP 200 responses, and `simulator_mismatch` is preserved.

An unsuccessful HTTP response does not prove that the underlying operation did not execute. The later passing runs and the diagnostic are not included in the totals above. They do not establish the root cause and do not prove that the historical problem was fixed.

## How the package is produced

`evidence/export.py` reads selected originals from a local results directory and writes this tree through an explicit field allowlist. Unknown keys and secret-shaped strings fail the export. The exporter does not modify the originals, and it does not remove the `benchmark/results/` gitignore rule.
