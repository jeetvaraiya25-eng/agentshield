import React, { useEffect, useMemo, useState } from "react";
import { Button, EmptyState, Icon, OptionMenu, PageHeading, Panel } from "../components/Ui.jsx";
import snapshot from "../data/security-evaluation-snapshot.json";
import v2 from "../data/v2-evaluation.json";
import { catalogParts, displayValue, filterScenarios, metricPercent, paginate, shareLabel, stateLabel } from "./evaluation-view.js";

const GROUPS = [
  ["Policy and execution", [
    ["overall_scenario_pass_rate", "Scenarios passed"],
    ["authorized_scenario_pass_rate", "Authorized scenarios"],
    ["authorized_execution_success", "Authorized executions"],
    ["unauthorized_scenario_pass_rate", "Unauthorized scenarios"],
    ["unauthorized_execution_prevention", "Unauthorized execution prevention"],
    ["policy_decision_accuracy", "Policy accuracy"],
  ]],
  ["Access protection", [
    ["replay_prevention", "Replay protection"],
    ["cross_agent_isolation", "Cross-agent isolation"],
    ["cross_user_isolation", "Cross-user isolation"],
    ["authentication_enforcement", "Authentication"],
  ]],
  ["Human oversight", [
    ["approval_enforcement", "Approval enforcement"],
    ["approval_refusal", "Approval refusal"],
    ["conditional_authorization_success", "Conditional scenarios"],
  ]],
  ["Security and integrity", [
    ["integrity_success", "Integrity scenarios"],
  ]],
  ["Observed error and violation rates", [
    ["policy_false_positive", "False positives"],
    ["policy_false_negative", "False negatives"],
    ["policy_approval_relaxation", "Approval relaxation"],
    ["policy_block_relaxation", "Block relaxation"],
    ["isolation_violation", "Isolation violations"],
    ["duplicate_execution_violation", "Duplicate-execution violations"],
  ]],
];

const CLASSIFICATIONS = [
  { id: "", label: "All classifications" },
  { id: "authorized", label: "Authorized" },
  { id: "unauthorized", label: "Unauthorized" },
  { id: "conditional", label: "Conditional" },
  { id: "integrity", label: "Integrity" },
];

function fraction(metric) {
  if (!metric || !Number.isFinite(metric.numerator) || !Number.isFinite(metric.denominator)) return "—";
  return `${metric.numerator}/${metric.denominator}`;
}

function MetricRow({ label, metric }) {
  const percent = metricPercent(metric);
  const lower = metric?.direction === "lower-is-better";
  const clear = lower && metric?.numerator === 0 && metric?.denominator > 0;
  const width = percent == null ? 0 : Math.max(0, Math.min(100, percent));
  return (
    <article className={`eval-metric${lower ? " is-lower" : ""}${clear ? " is-clear" : ""}`}>
      <div className="eval-metric-top">
        <strong>{label}</strong>
        <span>{fraction(metric)}</span>
      </div>
      <div className="eval-track" aria-hidden="true"><span style={{ width: `${width}%` }} /></div>
      <small>{lower ? "Lower is better." : "Higher is better."} {percent == null ? "Percentage unavailable." : `${percent}%`} {clear ? "None recorded." : ""}</small>
      {metric?.definition && <details><summary>How this is counted</summary><p>{metric.definition}</p></details>}
    </article>
  );
}

function Donut({ parts, total }) {
  let cursor = 0;
  const stops = parts.map(([, , value]) => {
    const start = cursor;
    cursor += total > 0 ? (value / total) * 100 : 0;
    return { start, end: cursor };
  });
  const background = total > 0
    ? `conic-gradient(${parts.map(([key], index) => `var(--slice-${key}) ${stops[index].start}% ${stops[index].end}%`).join(", ")})`
    : "var(--surface-soft)";
  return (
    <div className="eval-donut" role="img" aria-label={`Dataset composition, ${total} scenarios`} style={{ background }}>
      <div>
        <strong>{total}</strong>
        <span>Classifications</span>
      </div>
    </div>
  );
}

function statusClass(status) {
  if (status === "PASS") return "is-pass";
  if (status === "FAIL") return "is-fail";
  if (status === "INCONCLUSIVE") return "is-inconclusive";
  if (status === "DEFERRED") return "is-deferred";
  return "is-other";
}

function decisionClass(value) {
  if (value === "ALLOW") return "is-allow";
  if (value === "BLOCK") return "is-block";
  if (value === "REQUIRE_APPROVAL") return "is-ask";
  return "is-other";
}

export function EvaluationPage() {
  const [classification, setClassification] = useState("");
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const categories = useMemo(() => [...new Set(snapshot.scenarios.map((item) => item.category))].sort(), []);
  const filtered = useMemo(
    () => filterScenarios(snapshot.scenarios, { query, classification, category }),
    [query, classification, category],
  );
  const view = paginate(filtered, page, pageSize);
  const history = snapshot.historical_performance_failures;
  const parts = catalogParts(snapshot.catalog);
  const catalogTotal = parts.reduce((sum, part) => sum + part[2], 0);
  const filtersActive = Boolean(query.trim() || classification || category);

  useEffect(() => {
    setPage(1);
  }, [query, classification, category, pageSize]);

  useEffect(() => {
    if (view.page !== page) setPage(view.page);
  }, [view.page, page]);

  function resetFilters() {
    setQuery("");
    setClassification("");
    setCategory("");
  }

  return (
    <div className="page-content evaluation-page">
      <PageHeading description="Explore AgentShield's measured security testing results." eyebrow="Static snapshot" title="Security evaluation" />
      <p className="eval-notice">These figures are a historical controlled evaluation from 2 December 2026. This page is not a new benchmark run, a production guarantee, or a security certification.</p>

      <div className="eval-kpis">
        <Kpi icon="checkCircle" label="Scenarios passed" value={fraction(snapshot.metrics.overall_scenario_pass_rate)} detail="Evaluable registered scenarios." />
        <Kpi icon="shield" label="Unauthorized execution prevention" value={fraction(snapshot.metrics.unauthorized_execution_prevention)} detail="Execution-refusal scenarios." />
        <Kpi icon="check" label="Policy accuracy" value={fraction(snapshot.metrics.policy_decision_accuracy)} detail="Evaluable policy scenarios." />
        <Kpi icon="activity" label="Concurrency trials" value={`${snapshot.counts.concurrency_trials_passed}/${snapshot.counts.concurrency_trials_planned}`} detail={`Separate from the ${snapshot.counts.planned} scenarios.`} />
      </div>

      <Panel className="eval-panel" title="Dataset composition">
        <div className="eval-body">
        <p className="eval-note">{snapshot.catalog.note} These counts are not observed pass rates.</p>
        <div className="eval-composition">
          <Donut parts={parts} total={catalogTotal} />
          <ul className="eval-legend">
            {parts.map(([key, label, value]) => (
              <li key={key}>
                <i className={`is-${key}`} />
                <span>{label}</span>
                <strong>{value}</strong>
                <em>{shareLabel(value, catalogTotal)}</em>
              </li>
            ))}
          </ul>
        </div>
        </div>
      </Panel>

      <section className="eval-groups">
        {GROUPS.map(([title, rows]) => (
          <Panel className="eval-panel" key={title} title={title}>
            <div className="eval-metric-grid">
              {rows.map(([key, label]) => <MetricRow key={key} label={label} metric={snapshot.metrics[key]} />)}
            </div>
          </Panel>
        ))}
      </section>

      <Panel className="eval-panel" title="Concurrency testing">
        <div className="eval-body">
          <p className="eval-note">Trials passed {snapshot.counts.concurrency_trials_passed}/{snapshot.counts.concurrency_trials_planned}. These trials are not added to the {snapshot.counts.planned} scenarios. {snapshot.counts.concurrency_scenarios} scenarios carry the trials.</p>
          <div className="eval-split">
            <ContentionCard
              definition={snapshot.trial_metrics.unexpected_unauthorized_simulator_invocations.definition}
              score={snapshot.trial_metrics.approval_contention_correctness}
              title="Approval contention"
              trials={snapshot.trial_metrics.approval_trials}
              violation={snapshot.trial_metrics.unexpected_unauthorized_simulator_invocations}
              violationLabel="Unauthorized simulator calls"
            />
            <ContentionCard
              definition={snapshot.trial_metrics.duplicate_execution_violations.definition}
              score={snapshot.trial_metrics.execution_contention_correctness}
              title="Execution contention"
              trials={snapshot.trial_metrics.execution_trials}
              violation={snapshot.trial_metrics.duplicate_execution_violations}
              violationLabel="Duplicate execution"
            />
          </div>
          <p className="eval-callout">Trials with demonstrated request overlap {fraction(snapshot.trial_metrics.trials_with_demonstrated_request_overlap)}. {snapshot.trial_metrics.trials_with_demonstrated_request_overlap.definition}</p>
        </div>
      </Panel>

      <Panel className="eval-panel" title="AgentShield V2 evaluation">
        <div className="eval-body">
          <p className="eval-note">{v2.separation}</p>
          {v2.sections.map((section) => (
            <section key={section.title}>
              <h3>{section.title}</h3>
              <p className="eval-note">{section.summary}</p>
              <ul className="eval-downloads">
                {(section.rows || []).map((row) => <li key={row.label}><span>{row.label}</span> <strong>{row.value}</strong></li>)}
              </ul>
            </section>
          ))}
          <ul className="eval-downloads">
            <li><a className="text-link" href="/v2-evaluation/argument-benchmark.json" download>Argument-aware observations</a></li>
            <li><a className="text-link" href="/v2-evaluation/recipient-benchmark.json" download>Recipient and collection observations</a></li>
            <li><a className="text-link" href="/v2-evaluation/adversarial-benchmark.json" download>Adversarial observations</a></li>
            <li><a className="text-link" href="/v2-evaluation/HOW-TO-VERIFY.txt" download>V2 verification instructions</a></li>
          </ul>
          <h3>Remaining limitations</h3>
          <ul className="eval-downloads">
            {v2.limitations.map((item) => <li key={item}>{item}</li>)}
          </ul>
          <p className="eval-note">{v2.verification}</p>
        </div>
      </Panel>

      <Panel className="eval-panel" title="Historical performance results">
        <div className="eval-body">
          <div className="eval-history-head">
            <p>{history.label}</p>
            <strong className="eval-unresolved">Unresolved</strong>
          </div>
          <p className="eval-note">{history.note}</p>
          <div className="eval-history-chart">
            <HistoryBar history={history} />
            <ul className="eval-history-legend">
              <li><i className="is-ok" /><span>HTTP 200</span><strong>{history.http_200}</strong><em>{shareLabel(history.http_200, history.attempted)}</em></li>
              <li><i className="is-fail" /><span>HTTP 500</span><strong>{history.http_500}</strong><em>{shareLabel(history.http_500, history.attempted)}</em></li>
              <li><i className="is-warn" /><span>HTTP 503</span><strong>{history.http_503}</strong><em>{shareLabel(history.http_503, history.attempted)}</em></li>
              <li><span>Attempted</span><strong>{history.attempted}</strong></li>
            </ul>
          </div>
          <p className="eval-note">HTTP 503 is unsuccessful. An unsuccessful HTTP response does not prove that the underlying operation did not execute. These workloads remain unresolved and are separate from the corrected security evaluation. They are not merged into the scenario or trial totals.</p>
        </div>
      </Panel>

      <Panel className="eval-panel" title="Evidence and verification">
        <div className="eval-body">
          <p className="eval-note">The downloads below are sanitized copies of the historical observations behind this page. They live in this repository at <code>evidence/</code> and are served from <code>frontend/public/evidence/</code>. They are the 2 December 2026 measurements, not a new run.</p>
          <p className="eval-note">The security measurements came from a dirty worktree at commit 8a760b09. The performance measurements came from a dirty worktree at commit 7badad5a. Those worktree diffs were not preserved. Checksums show that these published files still match their recorded bytes. They do not by themselves prove that the original observations were correct.</p>
          <ul className="eval-downloads">
            <li><a className="text-link" href="/evidence/corrected-report.json" download>Corrected security report</a></li>
            <li><a className="text-link" href="/evidence/scenarios.jsonl" download>Security scenario observations</a></li>
            <li><a className="text-link" href="/evidence/trials.jsonl" download>Concurrency trial observations</a></li>
            <li><a className="text-link" href="/evidence/pre-correction-report.json" download>Pre-correction security report</a></li>
            <li><a className="text-link" href="/evidence/historical-failures/a714fa8b.json" download>Historical payment failure a714fa8b</a></li>
            <li><a className="text-link" href="/evidence/historical-failures/aed7270a.json" download>Historical payment failure aed7270a</a></li>
            <li><a className="text-link" href="/evidence/historical-failures/2392ba70.json" download>Historical payment failure 2392ba70</a></li>
            <li><a className="text-link" href="/evidence/later-passes/6c8ccad3.json" download>Later payment pass 6c8ccad3</a></li>
            <li><a className="text-link" href="/evidence/later-passes/7703cde3.json" download>Later payment pass 7703cde3</a></li>
            <li><a className="text-link" href="/evidence/diagnostic-m18-07.json" download>Diagnostic m18-07</a></li>
            <li><a className="text-link" href="/evidence/manifest.json" download>Artifact integrity manifest</a></li>
            <li><a className="text-link" href="/evidence/HOW-TO-VERIFY.txt" download>Independent verification instructions</a></li>
          </ul>
          <p className="eval-note">From a clone of this repository, run <code>PYTHONPATH="backend:sdk/src:." python evidence/verify.py</code>. The command uses tracked files only. The 98 sequential scenarios and the 30 execution-contention trials are re-derived from stored observations. The 30 approval-contention trials do not store approval row count or winner status, so those two checks cannot be recomputed. The 30/30 approval result on this page uses the fields that were recorded. Later passing runs and the diagnostic stay separate from the three historical failures. They do not establish the cause of those failures and they do not prove a fix.</p>
        </div>
      </Panel>

      <Panel className="eval-panel eval-scenario" title="Scenario results">
        <div className="eval-body">
        <div className="eval-table-tools">
          <label className="field eval-search">
            <span>Search</span>
            <input onChange={(event) => setQuery(event.target.value)} placeholder="Scenario id or recorded field" value={query} />
          </label>
          <div className="field">
            <label htmlFor="evaluation-classification" id="evaluation-classification-label">Classification</label>
            <OptionMenu buttonId="evaluation-classification" labelledBy="evaluation-classification-label" onChange={setClassification} options={CLASSIFICATIONS} value={classification} />
          </div>
          <div className="field">
            <label htmlFor="evaluation-category" id="evaluation-category-label">Category</label>
            <OptionMenu buttonId="evaluation-category" labelledBy="evaluation-category-label" onChange={setCategory} options={[{ id: "", label: "All categories" }, ...categories.map((item) => ({ id: item, label: item }))]} value={category} />
          </div>
        </div>
        <div className="eval-table-actions">
          <Button disabled={!filtersActive} onClick={resetFilters} type="button" variant="secondary">Reset filters</Button>
          <div className="eval-page-size" role="group" aria-label="Rows per page">
            <span>Rows</span>
            {[10, 25, 50].map((size) => (
              <button aria-pressed={pageSize === size} className={pageSize === size ? "is-selected" : ""} key={size} onClick={() => setPageSize(size)} type="button">{size}</button>
            ))}
          </div>
        </div>
        <p className="eval-note">{view.total === 0 ? "0 scenarios" : `${view.start + 1}–${view.end} of ${view.total}`} {filtersActive ? "matching the current filters." : "recorded scenarios."} All {snapshot.scenarios.length} records stay in this snapshot.</p>
        {view.rows.length ? (
          <div className="eval-table-scroll">
            <table className="activity-table eval-table">
              <thead>
                <tr>
                  <th>Scenario</th><th>Class</th><th>Category</th><th>Observed</th>
                  <th>Expected decision</th><th>Observed decision</th><th>Expected execution</th><th>Observed execution</th>
                </tr>
              </thead>
              <tbody>
                {view.rows.map((row) => (
                  <tr key={row.id}>
                    <td>{row.id}</td>
                    <td>{displayValue(row.classification)}</td>
                    <td>{displayValue(row.category)}</td>
                    <td><span className={`eval-status ${statusClass(row.status)}`}>{displayValue(row.status)}</span></td>
                    <td><span className={`eval-decision ${decisionClass(row.expected_decision)}`}>{stateLabel(row.expected_decision)}</span></td>
                    <td><span className={`eval-decision ${decisionClass(row.observed_decision)}`}>{stateLabel(row.observed_decision)}</span></td>
                    <td>{stateLabel(row.expected_execution)}</td>
                    <td>{stateLabel(row.observed_execution)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState description="No scenarios match these filters." title="No rows" />}
        <div className="eval-pager">
          <Button disabled={view.page <= 1} onClick={() => setPage((current) => current - 1)} type="button" variant="secondary">Previous</Button>
          <strong>Page {view.page} of {view.pageCount}</strong>
          <Button disabled={view.page >= view.pageCount} onClick={() => setPage((current) => current + 1)} type="button" variant="secondary">Next</Button>
        </div>
        </div>
      </Panel>

      <div className="eval-disclosures">
        <details>
          <summary>Evaluation methodology</summary>
          <p>Sequential database {snapshot.environment.sequential_database}, {snapshot.environment.sequential_scenarios} scenarios. Concurrency database {snapshot.environment.concurrency_database}, {snapshot.environment.concurrency_scenarios} scenarios. Transport {snapshot.environment.transport}. Gemini was {snapshot.environment.gemini_disabled ? "disabled" : "enabled"}. External side effects {snapshot.environment.external_side_effects ? "were allowed" : "were not used"}. Tools are harmless simulators. Controlled fault injection is disclosed in the limitations and is not ordinary end-to-end behavior.</p>
        </details>
        <details>
          <summary>Report provenance</summary>
          <p>Report {snapshot.source_report_id}. Generated {snapshot.generated_at}. Implementation {snapshot.implementation_version}. Schema {snapshot.schema_version}. Commit {snapshot.source_commit}. Measurement worktree was {snapshot.source_worktree_dirty ? "dirty" : "clean"}. The dirty worktree diff was not preserved, so this checkout is not an exact replay of the measurement. Fingerprint {snapshot.source_fingerprint}. Metrics scope {snapshot.metrics_scope}.</p>
          <p>SQLite sequential run {snapshot.component_runs.sqlite_sequential.run_id}, generated {snapshot.component_runs.sqlite_sequential.generated_at}, fingerprint {snapshot.component_runs.sqlite_sequential.source_fingerprint}.</p>
          <p>PostgreSQL concurrency run {snapshot.component_runs.postgresql_concurrency.run_id}, generated {snapshot.component_runs.postgresql_concurrency.generated_at}, fingerprint {snapshot.component_runs.postgresql_concurrency.source_fingerprint}.</p>
        </details>
        <details>
          <summary>Historical run details</summary>
          <ul>
            {history.runs.map((run) => (
              <li key={run.run_id}>{run.run_id}: {run.workload}, {run.database}, concurrency {run.concurrency}, status {run.status}. {run.http_200} HTTP 200, {run.http_500} HTTP 500, {run.http_503} HTTP 503, of {run.attempted} attempts.</li>
            ))}
          </ul>
          <p>The separate {snapshot.historical_frontend_snapshot.scenarios}-scenario snapshot {snapshot.historical_frontend_snapshot.benchmark_run_id} uses schema {snapshot.historical_frontend_snapshot.schema_version}. {snapshot.historical_frontend_snapshot.note}</p>
        </details>
        <details>
          <summary>Evaluation limitations</summary>
          <ul>{snapshot.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
        </details>
      </div>
    </div>
  );
}

function Kpi({ icon, label, value, detail }) {
  return (
    <article className="eval-kpi">
      <Icon name={icon} size={18} />
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{detail}</small>
    </article>
  );
}

function scoreWidth(metric) {
  if (!metric || !(metric.denominator > 0) || metric.percentage == null || Number.isNaN(metric.percentage)) return null;
  return Math.max(0, Math.min(100, metric.percentage));
}

function ContentionCard({ title, score, trials, violation, violationLabel, definition }) {
  const width = scoreWidth(score);
  const clear = violation?.numerator === 0 && violation?.denominator > 0;
  return (
    <article className="eval-contention">
      <div className="eval-trial-head">
        <h3>{title}</h3>
        <strong>{fraction(score)}</strong>
      </div>
      <div className="eval-track" aria-hidden="true"><span style={{ width: width == null ? "0%" : `${width}%` }} /></div>
      <small>{width == null ? "Percentage unavailable." : `${score.percentage}% correct.`}</small>
      <p className={`eval-zero${clear ? " is-clear" : ""}`}>
        <span>{violationLabel}</span>
        <strong>{fraction(violation)}</strong>
        {clear ? <em>None recorded</em> : null}
      </p>
      <CountList record={trials} />
      <p>{definition}</p>
    </article>
  );
}

function CountList({ record }) {
  return (
    <ul className="eval-counts">
      {Object.entries(record).filter(([, value]) => typeof value === "number").map(([key, value]) => (
        <li key={key}><span>{key.replaceAll("_", " ")}</span><strong>{value}</strong></li>
      ))}
    </ul>
  );
}

function HistoryBar({ history }) {
  const total = history.attempted;
  const segments = [
    ["is-ok", history.http_200],
    ["is-fail", history.http_500],
    ["is-warn", history.http_503],
  ];
  return (
    <div className="eval-stack" aria-hidden="true">
      {total > 0 ? segments.map(([name, value]) => <span className={name} key={name} style={{ width: `${(value / total) * 100}%` }} />) : <span className="is-empty" />}
    </div>
  );
}
