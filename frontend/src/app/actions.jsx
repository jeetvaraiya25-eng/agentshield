import React, { useState } from "react";
import { AgentPicker, Button, EmptyState, ErrorState, formatDate, getErrorMessage, Icon, LoadingState, PageHeading, Panel } from "../components/Ui.jsx";
import { api } from "../services/api.js";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import { policyReasonLabel } from "../services/policy-conditions.js";
import { actionStateView, argumentRows, executionCopy, explanationSourceLabel, humanize, safeJson } from "../services/records.js";
import { usePagedList } from "./paging.jsx";

export function ActionsPage({ agentId, onOpenAgents, onSelectAgent, onOpenAction, revision = 0 }) {
  const agents = usePagedList(`agents:${revision}`, (cursor) => api.listAgents({ limit: PAGE_SIZE, cursor: cursor || undefined }));
  const actions = usePagedList(`${agentId}:${revision}`, (cursor) =>
    agentId ? api.listActions(agentId, { limit: PAGE_SIZE, cursor: cursor || undefined }) : Promise.resolve({ items: [], page: { total: 0, nextCursor: null } }),
  );
  return (
    <div className="page-content">
      <PageHeading description="Monitor your agents' actions and execution outcomes." title="Actions" />
      <div className="field">
        <label htmlFor="action-agent" id="action-agent-label">Agent</label>
        <AgentPicker agents={agents.items} buttonId="action-agent" labelledBy="action-agent-label" onChange={onSelectAgent} value={agentId} />
      </div>
      {agents.page?.nextCursor && <Button onClick={agents.more} size="sm" type="button" variant="secondary">Load more agents</Button>}
      {!agentId ? (
        <Panel className="picker-empty">
          <EmptyState
            action={!agents.loading && agents.page?.total === 0 ? <Button onClick={onOpenAgents} type="button">Go to Agents</Button> : null}
            className="is-agents"
            description="Select an agent to explore its action history and security decisions."
            icon="activity"
            title="No agent selected"
          />
        </Panel>
      )
        : actions.loading ? <LoadingState label="Loading actions…" />
          : actions.error && !actions.items.length ? <ErrorState error={actions.error} onRetry={actions.refresh} />
            : (
              <Panel title="Stored action requests">
                {actions.items.length ? (
                  <div className="table-scroll">
                    <table className="activity-table">
                      <thead><tr><th>When</th><th>Tool</th><th>Action</th><th>Policy</th><th>Lifecycle</th><th>Approval</th><th>Execution</th><th></th></tr></thead>
                      <tbody>
                        {actions.items.map((action) => {
                          const state = actionStateView(action);
                          return (
                            <tr key={action.id}>
                              <td>{formatDate(action.created_at)}</td>
                              <td>{action.tool}</td>
                              <td>{action.action}</td>
                              <td>{humanize(state.decision)}</td>
                              <td>{humanize(state.lifecycle)}</td>
                              <td>{state.approval === "none" ? "None" : `${humanize(state.approval)}${state.approvalExpired ? " (expired)" : ""}`}</td>
                              <td>{humanize(state.execution)}</td>
                              <td><Button onClick={() => onOpenAction(action.id)} size="sm" type="button" variant="secondary">Details</Button></td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                    <div className="table-footer">
                      <span>{pageSummary(actions.items.length, actions.page?.total)}</span>
                      {actions.page?.nextCursor && <Button disabled={actions.loadingMore} onClick={actions.more} size="sm" type="button" variant="secondary">Load more</Button>}
                    </div>
                  </div>
                ) : <EmptyState description="This agent has no stored action requests." icon="activity" title="No actions" />}
              </Panel>
            )}
      <section className="guide">
        <h2>Understanding actions</h2>
        <div className="guide-cards">
          <article className="is-info"><Icon name="shield" size={18} /><strong>Policy decision</strong><span>Whether an action is allowed, blocked or requires approval.</span></article>
          <article className="is-info"><Icon name="agents" size={18} /><strong>Human approval</strong><span>Whether a sensitive request has been approved or rejected.</span></article>
          <article className="is-info"><Icon name="activity" size={18} /><strong>Execution outcome</strong><span>Whether an action was executed and its recorded outcome.</span></article>
        </div>
        <div className="guide-note">
          <Icon name="info" size={18} />
          <p>Authorization does not mean execution. A timed-out request has an uncertain outcome, not necessarily a failed execution.</p>
        </div>
      </section>
    </div>
  );
}

export function ActionDetailPage({ actionId, onBack }) {
  const [action, setAction] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [explanation, setExplanation] = useState(null);
  const [explainError, setExplainError] = useState("");
  const [explaining, setExplaining] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [reasonCode, setReasonCode] = useState(undefined);

  React.useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    setExplanation(null);
    setExplainError("");
    setReasonCode(undefined);
    api.listAudit({ action_request_id: actionId, event_type: "action_decided" }, { limit: 5 }).then(
      (page) => {
        if (!active) return;
        const found = page.items?.find((item) => item.policy_reason_code);
        setReasonCode(found?.policy_reason_code ?? null);
      },
      () => {
        if (active) setReasonCode(null);
      },
    );
    api.action(actionId).then(
      (result) => {
        if (!active) return;
        setAction(result);
        setLoading(false);
      },
      (requestError) => {
        if (!active) return;
        setError(requestError);
        setLoading(false);
      },
    );
    return () => {
      active = false;
    };
  }, [actionId, reloadKey]);

  async function explain() {
    setExplaining(true);
    setExplainError("");
    try {
      setExplanation(await api.explainAction(actionId));
    } catch (requestError) {
      setExplainError(getErrorMessage(requestError));
    } finally {
      setExplaining(false);
    }
  }

  if (loading) return <LoadingState label="Loading action…" />;
  if (error) return <ErrorState error={error} onRetry={() => setReloadKey((value) => value + 1)} />;
  const state = actionStateView(action);
  return (
    <div className="page-content action-detail">
      <button className="back-link" onClick={onBack} type="button">
        <Icon name="back" size={16} />
        Back to actions
      </button>
      <PageHeading description="These four fields come from the stored record. An allowed or approved request is not a successful execution." title={`${action.tool} / ${action.action}`} />
      <div className="stats-grid overview-stats">
        <StateCard label="Policy decision" tone={state.decision} value={humanize(state.decision)} />
        <StateCard label="Lifecycle" tone={state.lifecycle} value={humanize(state.lifecycle)} />
        <StateCard label="Approval" tone={state.approval} value={state.approval === "none" ? "None" : humanize(state.approval)} />
        <StateCard label="Execution" tone={state.execution} value={humanize(state.execution)} />
      </div>
      <div className="detail-sections">
        <section>
          <h2>Record</h2>
          <dl>
            <div><dt>Created</dt><dd>{formatDate(action.created_at)}</dd></div>
            <div><dt>Executed</dt><dd>{formatDate(action.executed_at)}</dd></div>
            <div><dt>Resource</dt><dd>{action.resource || "None stored."}</dd></div>
          </dl>
          {state.approvalExpired && <p>The approval window is effectively expired. The stored approval status was not rewritten.</p>}
        </section>
        <section>
          <h2>Arguments</h2>
          {argumentRows(action.arguments).length ? (
            <dl className="argument-list">
              {argumentRows(action.arguments).map((row) => <div key={row.key}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}
            </dl>
          ) : <p>No arguments were stored.</p>}
          <p>Resource is stored with the request hash and is not an authorization input.</p>
        </section>
        <section>
          <h2>Authorization reason</h2>
          <p>{reasonCode === undefined ? "Loading the stored reason code…" : policyReasonLabel(reasonCode)}</p>
          <p>This is the reason stored when the action was decided. A later policy change can still block execution. Gemini does not choose this reason.</p>
        </section>
        <section>
          <h2>Execution result</h2>
          <p>{executionCopy(state.execution)}</p>
          {action.execution_result ? <pre className="safe-block">{safeJson(action.execution_result)}</pre> : <p>None stored.</p>}
          {action.simulated === true && <p>This result came from the simulator. It is not a real-world side effect.</p>}
        </section>
      </div>
      <section className="explanation-panel">
        <h2>Decision explanation</h2>
        <p>An explanation describes the stored snapshot. It does not change authorization and it does not execute the action.</p>
        <p>If a request times out, that timeout is not recorded here as a failure. Reload this record before deciding what happened. This page does not retry actions.</p>
        <Button disabled={explaining} onClick={explain} type="button">{explaining ? "Requesting explanation…" : "Explain this decision"}</Button>
        {explaining && <p role="status">Requesting the stored explanation…</p>}
        {explainError && <div className="inline-error page-error" role="alert">{explainError}</div>}
        {explanation && (
          <div className="explanation-body">
            <p>{explanation.explanation}</p>
            <p>{explanation.review_guidance}</p>
            <p>{explanationSourceLabel(explanation.explanation_source)}</p>
          </div>
        )}
      </section>
    </div>
  );
}

function StateCard({ label, tone, value }) {
  return <article className={`stat-card is-${tone}`}><div className="stat-copy"><div className="stat-label">{label}</div><div className="stat-value stat-value-text">{value}</div></div></article>;
}
