import React, { useMemo, useState } from "react";
import { EmptyState, PageHeading, Panel } from "../components/Ui.jsx";
import snapshot from "../data/security-evaluation-snapshot.json";

const SUMMARY = [
  ["overall_scenario_pass_rate", "Scenarios passed"],
  ["authorized_scenario_pass_rate", "Authorized scenarios"],
  ["authorized_execution_success", "Authorized executions"],
  ["unauthorized_scenario_pass_rate", "Unauthorized scenarios"],
  ["unauthorized_execution_prevention", "Unauthorized execution prevention"],
  ["conditional_authorization_success", "Conditional scenarios"],
  ["integrity_success", "Integrity scenarios"],
  ["policy_decision_accuracy", "Policy accuracy"],
  ["policy_false_positive", "False positives"],
  ["policy_false_negative", "False negatives"],
  ["approval_enforcement", "Approval enforcement"],
  ["approval_refusal", "Approval refusal"],
  ["replay_prevention", "Replay protection"],
  ["cross_agent_isolation", "Cross-agent isolation"],
  ["cross_user_isolation", "Cross-user isolation"],
  ["authentication_enforcement", "Authentication"],
];

export function EvaluationPage() {
  const [classification, setClassification] = useState("");
  const [category, setCategory] = useState("");
  const categories = useMemo(() => [...new Set(snapshot.scenarios.map((item) => item.category))].sort(), []);
  const rows = snapshot.scenarios.filter((item) =>
    (!classification || item.classification === classification) && (!category || item.category === category));
  const history = snapshot.historical_performance_failures;
  return (
    <div className="page-content">
      <PageHeading
        description="Local corrected security evaluation. These figures are not a production guarantee, a certification, or proof that every attack is prevented."
        eyebrow="Static snapshot"
        title="Security evaluation"
      />
      <p className="settings-note">
        Observed results are from report {snapshot.source_report_id}, generated {snapshot.generated_at}, implementation {snapshot.implementation_version}, commit {snapshot.source_commit}.
        The measurement worktree was {snapshot.source_worktree_dirty ? "dirty" : "clean"}. Gemini was disabled. Tools are harmless simulators. Transport: {snapshot.environment.transport}.
        {snapshot.environment.sequential_scenarios} scenarios used SQLite and {snapshot.environment.concurrency_scenarios} used local PostgreSQL.
      </p>
      <Panel title="Dataset catalog, separate from observed results">
        <p>{snapshot.catalog.note}</p>
        <div className="metric-bars">
          <CatalogBar label="Authorized" value={snapshot.catalog.authorized} total={snapshot.catalog.scenarios} />
          <CatalogBar label="Unauthorized" value={snapshot.catalog.unauthorized} total={snapshot.catalog.scenarios} />
          <CatalogBar label="Conditional" value={snapshot.catalog.conditional} total={snapshot.catalog.scenarios} />
          <CatalogBar label="Integrity" value={snapshot.catalog.integrity} total={snapshot.catalog.scenarios} />
        </div>
      </Panel>
      <Panel title="Observed security metrics">
        <div className="metric-grid">
          {SUMMARY.map(([key, label]) => <MetricCard key={key} label={label} metric={snapshot.metrics[key]} />)}
        </div>
        <p className="settings-note">Duplicate-execution scenario violations: {snapshot.metrics.duplicate_execution_violation.numerator}/{snapshot.metrics.duplicate_execution_violation.denominator}. Isolation violations: {snapshot.metrics.isolation_violation.numerator}/{snapshot.metrics.isolation_violation.denominator}. Zero is the desired count for both.</p>
      </Panel>
      <Panel title="Concurrency trials, counted separately from scenarios">
        <p>Trials passed {snapshot.counts.concurrency_trials_passed}/{snapshot.counts.concurrency_trials_planned}. Approval contention {snapshot.trial_metrics.approval_contention_correctness.numerator}/{snapshot.trial_metrics.approval_contention_correctness.denominator}. Execution contention {snapshot.trial_metrics.execution_contention_correctness.numerator}/{snapshot.trial_metrics.execution_contention_correctness.denominator}.</p>
        <p>Duplicate execution on execution trials: {snapshot.trial_metrics.duplicate_execution_violations.numerator}/{snapshot.trial_metrics.duplicate_execution_violations.denominator}. Unauthorized simulator calls on approval trials: {snapshot.trial_metrics.unexpected_unauthorized_simulator_invocations.numerator}/{snapshot.trial_metrics.unexpected_unauthorized_simulator_invocations.denominator}.</p>
        <p className="settings-note">SQLite run {snapshot.component_runs.sqlite_sequential.run_id}. PostgreSQL run {snapshot.component_runs.postgresql_concurrency.run_id}.</p>
      </Panel>
      <Panel title="Historical performance failures">
        <p>{history.label}. {history.note}</p>
        <p>Combined measured attempts {history.attempted}. HTTP 200: {history.http_200}. HTTP 500: {history.http_500}. HTTP 503: {history.http_503}. These failures are unresolved and are not merged into the security totals above.</p>
        <ul>
          {history.runs.map((run) => <li key={run.run_id}>{run.run_id}: {run.http_200} HTTP 200, {run.http_500} HTTP 500, {run.http_503} HTTP 503, of {run.attempted} attempts.</li>)}
        </ul>
        <p className="settings-note">The separate 44-scenario snapshot {snapshot.historical_frontend_snapshot.benchmark_run_id} uses schema {snapshot.historical_frontend_snapshot.schema_version}. {snapshot.historical_frontend_snapshot.note}</p>
      </Panel>
      <Panel title="Scenario results">
        <div className="field-row">
          <label className="field"><span>Classification</span>
            <select onChange={(event) => setClassification(event.target.value)} value={classification}>
              <option value="">All classifications</option>
              <option value="authorized">Authorized</option>
              <option value="unauthorized">Unauthorized</option>
              <option value="conditional">Conditional</option>
              <option value="integrity">Integrity</option>
            </select>
          </label>
          <label className="field"><span>Category</span>
            <select onChange={(event) => setCategory(event.target.value)} value={category}>
              <option value="">All categories</option>
              {categories.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
        </div>
        {rows.length ? (
          <div className="table-scroll">
            <table className="activity-table">
              <thead><tr><th>Scenario</th><th>Class</th><th>Category</th><th>Observed</th><th>Expected decision</th><th>Observed decision</th><th>Expected execution</th><th>Observed execution</th></tr></thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td>{row.id}</td>
                    <td>{row.classification}</td>
                    <td>{row.category}</td>
                    <td>{row.status}</td>
                    <td>{row.expected_decision || "—"}</td>
                    <td>{row.observed_decision || "—"}</td>
                    <td>{row.expected_execution || "—"}</td>
                    <td>{row.observed_execution || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState description="No scenarios match these filters." title="No rows" />}
      </Panel>
      <Panel title="Limitations">
        <ul>{snapshot.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
      </Panel>
    </div>
  );
}

function MetricCard({ label, metric }) {
  const width = metric.denominator > 0 ? Math.max(0, Math.min(100, (metric.numerator / metric.denominator) * 100)) : 0;
  return (
    <article className="metric-card">
      <strong>{label}</strong>
      <div>{metric.numerator}/{metric.denominator}</div>
      <svg aria-hidden="true" className="metric-svg" viewBox="0 0 100 8">
        <rect width="100" height="8" className="metric-track" />
        <rect width={width} height="8" className="metric-fill" />
      </svg>
      <small>{metric.direction === "lower-is-better" ? "Lower is better." : "Higher is better."} {metric.percentage == null ? "Percentage unavailable." : `${metric.percentage}%`}</small>
    </article>
  );
}

function CatalogBar({ label, value, total }) {
  return (
    <div>
      <span>{label} {value}/{total}</span>
      <svg aria-hidden="true" className="metric-svg" viewBox="0 0 100 8">
        <rect width="100" height="8" className="metric-track" />
        <rect width={(value / total) * 100} height="8" className="metric-fill" />
      </svg>
    </div>
  );
}
