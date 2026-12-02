# Benchmark frontend contract

This contract is for a static benchmark page. The backend does not expose a benchmark endpoint, and the page must not write `BenchmarkResult`.

The example file `docs/benchmark-frontend-snapshot.example.json` is a static snapshot generated from one measured report. It is not live monitoring. Replace it only by rerunning the benchmark and exporting a new snapshot. Identify that file for review before publication. Do not commit raw reports or raw samples from `benchmark/results/`.

Export a new snapshot from a final report:

```bash
PYTHONPATH="backend:sdk/src" benchmark/.venv/bin/python -m benchmark \
  --export-frontend benchmark/results/<final>.json
```

The command also writes `docs/benchmark-hackathon-summary.md`.

## Schema

The snapshot schema version is `frontend-1`.

| Field | Meaning |
|---|---|
| `schema_version` | `frontend-1` |
| `static_snapshot` | `true`. The file is a copy, not a live feed. |
| `live_monitoring` | `false` |
| `benchmark_run_id` | Final report identifier |
| `generated_at` | UTC timestamp of the final report |
| `security_summary` | Planned, passed, failed, inconclusive, and deferred scenario counts |
| `metrics` | Security metric cards |
| `concurrency` | Trial-level concurrency results |
| `duplicate_execution_violations` | The duplicate-execution metric |
| `scenarios` | One row per scenario: `id`, `status`, `category` |
| `performance` | Separate `sqlite` and `postgresql` workload lists |
| `comparisons` | Protected-versus-direct overhead for matching workloads |
| `units.latency` | `milliseconds` |
| `units.throughput` | `successful_operations_per_second` |
| `display` | How to present special values |
| `limitations` | Scope limits that stay visible on the page |

Each metric card has:

- `numerator`
- `denominator`
- `percentage` or `null`
- `direction`: `higher-is-better` or `lower-is-better`

Each performance workload has database label, concurrency, status, planned and completed counts, latency minimum, maximum, mean, median, p95, and p99, throughput, tool, and timed interval. Latency values are milliseconds. Throughput is successful measured operations per second of batch wall-clock time.

Each comparison has the tool, database, concurrency, absolute overhead in milliseconds, relative overhead percent or `null`, ratio or `null`, and a reason when the ratio is omitted.

## Display rules

- `PASS`: show the scenario as passed.
- `FAIL`: show the scenario as failed.
- `INCONCLUSIVE`: show it as inconclusive. Do not treat it as a pass or as zero.
- `DEFERRED`: show it as deferred and exclude it from the percentage.
- Unavailable values: show "unavailable". Do not draw them as zero.
- A zero denominator: show the denominator as zero and the percentage as unavailable.
- A zero duplicate-execution violation count is a desirable result, not a failed metric. The direction is `lower-is-better`.
- A missing performance workload is unavailable, not zero.
- Show SQLite and PostgreSQL in separate groups. Do not average them.
- Show the numerator and the denominator beside every percentage. Do not hide a small denominator.
- Quote absolute overhead in milliseconds. Do not headline a relative percentage. The direct simulator median is only a few microseconds, so a very large percentage is not a large delay and it does not isolate policy-evaluation cost.
- Show ordinary ALLOW payment execution apart from approved-payment execution.
- Show `historical_performance_failures` apart from the security metric cards. A later passing performance run does not erase those rows. HTTP 503 is an unsuccessful request even when `inconclusive` is the harness classification.
- Do not use a chart scale that stretches a few milliseconds into an implied outage, and do not hide that overhead by starting the axis far above zero without labeling the scale.
- State that the tools are harmless simulators and that local in-process timings are not public internet performance.

## Recommended views

- Security metric cards with numerator, denominator, and direction.
- Scenario pass, fail, inconclusive, and deferred counts.
- Approval contention: trials passed, HTTP 200 and 409 pairs, and the approve versus reject winner counts.
- Duplicate-execution violations, with zero shown as the desired outcome.
- Protected-versus-direct median latency, with absolute overhead labeled in milliseconds.
- Median, p95, and p99 for the same workload.
- Throughput by concurrency level 1, 2, and 8, kept separate.
- A scenario result table.
- The environment and the limitations, including SQLite for sequential security, local PostgreSQL for concurrency security, in-process transport, Gemini disabled, and no real external side effects.

## What this snapshot does not claim

The page must not say that AgentShield prevents every attack, guarantees exactly-once external delivery, is production-ready because the benchmark passed, protects an agent that bypasses the gateway, or that local ASGI throughput is deployed internet capacity.
