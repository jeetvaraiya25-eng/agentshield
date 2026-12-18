import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CredentialPanel } from "./credentials.jsx";
import {
  NOTIFICATION_DEFAULTS,
  NOTIFICATION_PREFERENCES,
  NOTIFICATION_STORAGE_KEY,
  THEME_MODES,
  accountPresentation,
  nextThemeMode,
} from "./settings-view.js";
import { usePagedList } from "./paging.jsx";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import {
  agentCountLabel,
  agentRuleSummary,
  beginPolicyPreview,
  presentPolicyPreview,
  settlePolicyPreview,
} from "../services/agent-view.js";
import { approvalPresentation, decisionSubmissionAllowed, validateApprovalList } from "../services/approvals.js";
import { MAX_POLICIES, summarizePolicy } from "../services/policy-conditions.js";
import { recentDecisionView } from "../services/records.js";
import { api } from "../services/api.js";
import {
  Button,
  EmptyState,
  ErrorState,
  formatDate,
  getErrorMessage,
  Icon,
  LoadingState,
  Modal,
  PageHeading,
  Panel,
  StatCard,
  StatusPill,
} from "../components/Ui.jsx";

function useRemoteData(loader, identity = "") {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [revision, setRevision] = useState(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    loaderRef.current().then(
      (result) => {
        if (active) {
          setData(result);
          setLoading(false);
        }
      },
      (requestError) => {
        if (active) {
          setError(requestError);
          setLoading(false);
        }
      },
    );
    return () => {
      active = false;
    };
  }, [identity, revision]);

  return { data, loading, error, refresh: () => setRevision((value) => value + 1) };
}

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function requireArray(value, label, requiredFields = []) {
  if (
    !Array.isArray(value) ||
    value.some(
      (item) =>
        !isRecord(item) ||
        requiredFields.some((field) => typeof item[field] !== "string"),
    )
  ) {
    throw new Error(`The API returned an invalid ${label} response.`);
  }
  return value;
}

function requireRecord(value, label, requiredFields = []) {
  if (
    !isRecord(value) ||
    requiredFields.some((field) => typeof value[field] !== "string")
  ) {
    throw new Error(`The API returned an invalid ${label} response.`);
  }
  return value;
}

function validateDashboard(value) {
  if (!isRecord(value)) {
    throw new Error("The API returned an invalid dashboard response.");
  }
  const counts = [
    value?.agents?.total,
    value?.actions?.decisions?.allow,
    value?.actions?.decisions?.require_approval,
    value?.actions?.decisions?.block,
    value?.approvals?.actionable_pending,
  ];
  if (
    !counts.every(Number.isFinite) ||
    !Array.isArray(value.recent_activity)
  ) {
    throw new Error("The API returned an invalid dashboard response.");
  }
  requireArray(value.recent_activity, "dashboard activity", [
    "id",
    "agent_id",
    "event_type",
    "created_at",
    "tool",
    "action",
  ]);
  if (value.recent_actions !== undefined) {
    requireArray(value.recent_actions, "dashboard actions", ["id", "agent_id", "tool", "action", "created_at"]);
  }
  return value;
}

function validateAuditPage(value) {
  if (!isRecord(value) || !Number.isFinite(value.total)) {
    throw new Error("The API returned an invalid audit log response.");
  }
  requireArray(value.items, "audit events", [
    "id",
    "agent_id",
    "event_type",
    "created_at",
    "tool",
    "action",
  ]);
  return value;
}

function DataState({ loading, error, onRetry, children }) {
  if (loading) return <LoadingState />;
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  return typeof children === "function" ? children() : children;
}

function humanize(value) {
  if (!value) return "";
  return String(value)
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function shortId(value) {
  return value ? String(value).slice(0, 8) : "—";
}

function relativeTime(value) {
  if (!value) return "No recent activity";
  const timestamp = new Date(value).getTime();
  if (Number.isNaN(timestamp)) return "No recent activity";
  const minutes = Math.max(0, Math.floor((Date.now() - timestamp) / 60000));
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hr${hours === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  return `${days} day${days === 1 ? "" : "s"} ago`;
}

function actionLabel(action) {
  if (!action) return "Action request";
  const verb = humanize(action.action).toLowerCase();
  const tool = humanize(action.tool).toLowerCase();
  return `${verb || "requested"} ${tool || "action"}`;
}

function decisionLabel(decision) {
  if (decision === "ALLOW") return "Allowed";
  if (decision === "REQUIRE_APPROVAL") return "Needs permission";
  if (decision === "BLOCK") return "Not allowed";
  return humanize(decision || "unrecognized");
}

function decisionTone(decision) {
  if (decision === "ALLOW") return "green";
  if (decision === "REQUIRE_APPROVAL") return "orange";
  if (decision === "BLOCK") return "red";
  return "muted";
}

function eventText(event) {
  if (event.tool || event.action) {
    return `${humanize(event.action || "action")} ${humanize(event.tool || "request")}`;
  }
  return humanize(event.event_type || "Security event");
}

function ActivityFeed({ items, agentNames, onViewAll }) {
  if (!items.length) {
    return (
      <div className="activity-empty">
        <span className="activity-dot activity-dot-muted" />
        <div><strong>No recent activity</strong><small>New agent actions will appear here.</small></div>
      </div>
    );
  }

  return (
    <div className="activity-feed">
      {items.slice(0, 5).map((item) => {
        const tone = decisionTone(item.decision);
        const agentName = agentNames.get(item.agent_id) || `Agent ${shortId(item.agent_id)}`;
        return (
          <div className="activity-feed-item" key={item.id}>
            <span className={`activity-dot activity-dot-${tone}`} />
            <div className="activity-feed-copy">
              <strong>{eventText(item)}</strong>
              <small>{agentName} · {relativeTime(item.created_at)}</small>
            </div>
          </div>
        );
      })}
      {onViewAll && (
        <button className="text-link activity-view-all" onClick={onViewAll} type="button">
          View all activity <Icon name="arrow" size={14} />
        </button>
      )}
    </div>
  );
}

function ApprovalRequest({ item, agentNames, onDecision, onRetry, busy }) {
  const action = item.actionDetails;
  const view = approvalPresentation(item, action, agentNames);
  const agentName = view.agentName || (view.agentId ? `Agent ${shortId(view.agentId)}` : "");
  const isExpired = view.expired;
  const summary = view.detailFailed
    ? "Action details are unavailable"
    : `${agentName} wants to ${actionLabel(action)}`;

  return (
    <div className="request-row">
      <div className="request-copy">
        <strong>{summary}</strong>
        <small>
          {view.detailFailed
            ? "Approve and deny are disabled until the action record can be checked."
            : `Decision ${decisionLabel(view.decision)} · Execution ${humanize(view.executionStatus || "not recorded")} · ${relativeTime(item.created_at)}`}
          {` · Approval ${humanize(view.approvalStatus)}`}
          {isExpired && " · Review window expired"}
        </small>
      </div>
      <div className="request-actions">
        {view.detailFailed && (
          <Button onClick={onRetry} size="sm" type="button" variant="secondary">Check again</Button>
        )}
        <Button
          disabled={busy || !view.actionable}
          onClick={() => onDecision(item, "rejected")}
          size="sm"
          variant="deny"
        >
          Deny
        </Button>
        <Button
          disabled={busy || !view.actionable}
          onClick={() => onDecision(item, "approved")}
          size="sm"
          variant="approve"
        >
          Approve
        </Button>
      </div>
    </div>
  );
}

function DecisionMix({ allow, ask, block }) {
  const rows = [
    ["Allowed", allow, "var(--green)"],
    ["Requires approval", ask, "var(--orange)"],
    ["Blocked", block, "var(--red)"],
  ];
  const total = rows.reduce((sum, row) => sum + row[1], 0);
  const max = Math.max(1, ...rows.map((row) => row[1]));
  let cursor = 0;
  const stops = rows.map(([, value, color]) => {
    const start = cursor;
    cursor += total ? (value / total) * 100 : 0;
    return `${color} ${start}% ${cursor}%`;
  });
  return (
    <div className="decision-mix">
      <div className="decision-donut" style={{ background: total ? `conic-gradient(${stops.join(", ")})` : "var(--surface-soft)" }}>
        <div>
          <strong>{total.toLocaleString()}</strong>
          <span>Decisions</span>
        </div>
      </div>
      <div className="decision-bars">
        {rows.map(([label, value, color]) => (
          <div key={label}>
            <div className="mix-label"><span>{label}</span><strong>{Number(value).toLocaleString()}</strong></div>
            <div className="mix-track"><span style={{ width: `${(value / max) * 100}%`, background: color }} /></div>
          </div>
        ))}
      </div>
    </div>
  );
}

function decisionPill(decision) {
  if (decision === "ALLOW") return ["ALLOW", "is-allow"];
  if (decision === "BLOCK") return ["BLOCK", "is-block"];
  if (decision === "REQUIRE_APPROVAL") return ["Require approval", "is-ask"];
  return [decision ? humanize(decision) : "—", "is-none"];
}

export function DashboardPage({ onAddAgent, onOpenAgents, onViewActivity, onAgentCount, revision = 0 }) {
  const remote = useRemoteData(async () => {
    const [dashboardResponse, agentsResponse, approvalsResponse] = await Promise.all([
      api.dashboard(),
      api.agents(),
      api.approvals("pending", 50),
    ]);
    const dashboard = validateDashboard(dashboardResponse);
    const agents = requireArray(agentsResponse, "agents", ["id", "name", "status"]);
    const approvals = validateApprovalList(approvalsResponse)
      .filter((approval) => approval.status === "pending")
      .slice(0, 3);
    const agentNames = new Map(agents.map((agent) => [agent.id, agent.name]));
    const approvalDetails = await Promise.all(
      approvals.map(async (approval) => {
        try {
          const actionDetails = await api.action(approval.action_request_id);
          if (typeof actionDetails?.id !== "string" || actionDetails.id !== approval.action_request_id || typeof actionDetails.agent_id !== "string" || !actionDetails.agent_id) {
            return { ...approval, actionDetails: null, actionError: new Error("The action record could not be verified.") };
          }
          return { ...approval, actionDetails, agent_id: actionDetails.agent_id };
        } catch (error) {
          return { ...approval, actionDetails: null, actionError: error };
        }
      }),
    );
    return { dashboard, agents, agentNames, approvals: approvalDetails };
  }, String(revision));

  const [busyApprovalId, setBusyApprovalId] = useState("");
  const [decisionError, setDecisionError] = useState("");
  const decidingRef = useRef(false);

  async function decide(approval, status) {
    if (decidingRef.current) return;
    if (!decisionSubmissionAllowed({ approval, action: approval.actionDetails, busy: false })) {
      setDecisionError(approval.actionDetails
        ? "This approval can no longer be decided."
        : "This approval cannot be decided until its action details are verified.");
      return;
    }
    decidingRef.current = true;
    setDecisionError("");
    setBusyApprovalId(approval.id);
    try {
      await api.decideApproval(approval.id, { status, comment: "" });
      remote.refresh();
    } catch (error) {
      setDecisionError(getErrorMessage(error));
    } finally {
      decidingRef.current = false;
      setBusyApprovalId("");
    }
  }

  const data = remote.data;
  const summary = data?.dashboard;
  const decisions = summary?.actions?.decisions;
  const recent = recentDecisionView(summary);

  useEffect(() => {
    if (Number.isInteger(summary?.agents?.total)) onAgentCount?.(summary.agents.total);
  }, [summary, onAgentCount]);

  const heading = (
    <PageHeading
      actions={onAddAgent ? (
        <Button onClick={onAddAgent} type="button">
          <Icon name="plus" size={15} />
          Add agent
        </Button>
      ) : null}
      description="Monitor your agents and security decisions."
      title="Overview"
    />
  );

  return (
    <div className="page-content overview-page">
      {heading}
      <DataState error={remote.error} loading={remote.loading} onRetry={remote.refresh}>
        {() => (
          <>
            <div className="stats-grid overview-stats">
              <article className="stat-card overview-stat is-blue">
                <div className="stat-label"><i />Total agents</div>
                <div className="stat-value">{summary.agents.total.toLocaleString()}</div>
                <div className="stat-detail">Registered agents</div>
              </article>
              <article className="stat-card overview-stat is-green">
                <div className="stat-label"><i />Allowed</div>
                <div className="stat-value">{decisions.allow.toLocaleString()}</div>
                <div className="stat-detail">All-time decisions</div>
              </article>
              <article className="stat-card overview-stat is-amber">
                <div className="stat-label"><i />Needs review</div>
                <div className="stat-value">{summary.approvals.actionable_pending.toLocaleString()}</div>
                <div className="stat-detail">Pending approvals</div>
              </article>
              <article className="stat-card overview-stat is-red">
                <div className="stat-label"><i />Blocked</div>
                <div className="stat-value">{decisions.block.toLocaleString()}</div>
                <div className="stat-detail">All-time decisions</div>
              </article>
            </div>

            {decisionError && <div className="inline-error page-error" role="alert">{decisionError}</div>}
            <div className="overview-stage">
              <Panel className="decision-panel" description="All-time policy outcomes" title="Recorded decisions">
                <DecisionMix allow={decisions.allow} ask={decisions.require_approval} block={decisions.block} />
              </Panel>
              <Panel
                actions={onOpenAgents ? <button className="text-link view-all" onClick={onOpenAgents} type="button">View all</button> : null}
                className="agent-rail"
                title="Agents"
              >
                {data.agents.length ? (
                  <ul className="agent-rail-list">
                    {data.agents.slice(0, 8).map((agent) => (
                      <li key={agent.id}>
                        <span className="agent-rail-icon"><Icon name="agents" size={14} /></span>
                        <span>{agent.name}</span>
                        <em className={agent.status === "active" ? "is-active" : ""}>
                          {agent.status === "active" ? "Active" : agent.status === "inactive" ? "Inactive" : humanize(agent.status)}
                        </em>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <EmptyState
                    action={onAddAgent ? <Button onClick={onAddAgent} type="button"><Icon name="plus" size={15} />Add your first agent</Button> : null}
                    className="is-agents"
                    description="Register your first AI agent and define what it can do."
                    icon="agents"
                    title="No agents connected"
                  />
                )}
              </Panel>
            </div>
            <Panel
              className="record-panel"
              actions={onViewActivity ? <button className="text-link view-all" onClick={onViewActivity} type="button">View all</button> : null}
              description={recent.note}
              title={recent.title}
            >
              {data.approvals.length ? (
                <div className="request-list">
                  {data.approvals.map((approval) => (
                    <ApprovalRequest
                      agentNames={data.agentNames}
                      busy={busyApprovalId === approval.id}
                      item={approval}
                      key={approval.id}
                      onDecision={decide}
                      onRetry={remote.refresh}
                    />
                  ))}
                </div>
              ) : null}
              {recent.rows.length ? (
                <table className="record-table">
                  <thead>
                    <tr>
                      <th>Agent</th>
                      <th>Operation</th>
                      <th>Decision</th>
                      <th>Execution</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recent.rows.map((item) => {
                      const [pill, tone] = decisionPill(item.decision);
                      const agent = item.agentLabel || data.agentNames.get(item.agentId) || `Agent ${shortId(item.agentId)}`;
                      return (
                        <tr key={item.id}>
                          <td>{agent}</td>
                          <td>{item.operation}</td>
                          <td><span className={`decision-pill ${tone}`}>{pill}</span></td>
                          <td>{item.execution ? humanize(item.execution) : "—"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              ) : (
                <EmptyState
                  description="New decisions show up here after an agent submits a protected action."
                  icon="activity"
                  title="No recent decisions"
                />
              )}
            </Panel>
            <p className="metric-disclaimer">
              Allowed and blocked are all-time totals. Needs review is the current pending count, not a daily figure.
            </p>
          </>
        )}
      </DataState>
    </div>
  );
}

function agentIcon(policies) {
  const tool = policies?.[0]?.tool?.toLowerCase();
  if (tool && (tool.includes("email") || tool.includes("mail"))) return "mail";
  if (tool && tool.includes("calendar")) return "calendar";
  if (tool && (tool.includes("file") || tool.includes("drive"))) return "folder";
  if (tool && (tool.includes("code") || tool.includes("github"))) return "code";
  return "agents";
}

function effectLabel(effect) {
  if (effect === "ALLOW") return "Allowed";
  if (effect === "REQUIRE_APPROVAL") return "Needs permission";
  if (effect === "BLOCK") return "Not allowed";
  return "Unrecognized";
}

function AgentPolicyPreview({ preview, onRetry }) {
  if (preview.status === "loading") {
    return (
      <div className="agent-no-rules agent-preview-loading" role="status">
        <span aria-hidden="true" className="spinner" />
        Loading rules…
      </div>
    );
  }
  if (preview.status === "failed") {
    return (
      <div className="agent-no-rules agent-preview-failed" role="alert">
        Rules are unavailable.
        <button className="text-link" onClick={onRetry} type="button">Retry</button>
      </div>
    );
  }
  if (preview.status === "empty") {
    return <div className="agent-no-rules">No rules configured. Unmatched requests are blocked.</div>;
  }
  return (
    <div className="agent-permissions">
      {preview.items.map((policy) => (
        <div className="agent-permission-row" key={policy.id}>
          <span>{humanize(policy.action || policy.tool || policy.name)}</span>
          <StatusPill value={effectLabel(policy.effect)} />
        </div>
      ))}
      {Number.isFinite(preview.total) && preview.total > preview.items.length && (
        <div className="agent-more-rules">+{preview.total - preview.items.length} more rules</div>
      )}
    </div>
  );
}

export function AgentsPage({ onAddAgent, onManageAgent, onOpenPolicies, onOpenSdk, onAgentCount, revision = 0 }) {
  const agentsPage = usePagedList(String(revision), (cursor) => api.listAgents({ limit: PAGE_SIZE, cursor: cursor || undefined }));
  const previewIdentity = agentsPage.items.map((agent) => agent.id).join(",");
  const [previewTick, setPreviewTick] = useState(0);
  const [policyPreview, setPolicyPreview] = useState(() => beginPolicyPreview(""));
  useEffect(() => {
    const identity = previewIdentity;
    const items = agentsPage.items;
    let active = true;
    if (items.length === 0) {
      setPolicyPreview(settlePolicyPreview(beginPolicyPreview(identity), { active: true, identity, pages: new Map() }));
      return undefined;
    }
    setPolicyPreview(beginPolicyPreview(identity));
    Promise.all(items.map(async (agent) => {
      const page = await api.listPolicies(agent.id, { limit: 3 });
      requireArray(page.items, "policies", ["id", "name", "effect"]);
      return [agent.id, page];
    })).then(
      (pairs) => {
        if (!active) return;
        setPolicyPreview((current) => settlePolicyPreview(current, { active: true, identity, pages: new Map(pairs) }));
      },
      (requestError) => {
        if (!active) return;
        setPolicyPreview((current) => settlePolicyPreview(current, { active: true, identity, error: requestError }));
      },
    );
    return () => {
      active = false;
    };
  }, [previewIdentity, previewTick]);
  const activity = useRemoteData(async () => validateDashboard(await api.dashboard()).recent_activity, String(revision));

  const lastActivity = useMemo(() => {
    const map = new Map();
    for (const event of activity.data || []) {
      if (!map.has(event.agent_id)) map.set(event.agent_id, event.created_at);
    }
    return map;
  }, [activity.data]);

  useEffect(() => {
    if (Number.isInteger(agentsPage.page?.total)) onAgentCount?.(agentsPage.page.total);
  }, [agentsPage.page, onAgentCount]);

  const heading = (
    <PageHeading
      description={`${agentCountLabel(agentsPage.page?.total)}. You decide what each one can do.`}
      title="Agents"
    />
  );

  return (
    <div className="page-content">
      {heading}
      <DataState error={agentsPage.error} loading={agentsPage.loading} onRetry={agentsPage.refresh}>
        {() => (
          agentsPage.items.length ? (
            <div className="agents-grid">
              {agentsPage.items.map((agent) => {
                const preview = presentPolicyPreview(policyPreview, agent.id, previewIdentity);
                const policies = preview.status === "ready" ? preview.items : [];
                return (
                  <article className="agent-card" key={agent.id}>
                    <button
                      aria-label={`Manage ${agent.name}`}
                      className="agent-card-open"
                      onClick={() => onManageAgent(agent.id)}
                      type="button"
                    >
                      <span className="agent-icon"><Icon name={agentIcon(policies)} size={18} /></span>
                      <span className="agent-title-copy">
                        <strong>{agent.name}</strong>
                        <small>{agentRuleSummary(agent.description, preview)}</small>
                      </span>
                      <Icon className="agent-chevron" name="chevronRight" size={17} />
                    </button>
                    <AgentPolicyPreview onRetry={() => setPreviewTick((value) => value + 1)} preview={preview} />
                    <div className="agent-card-footer">
                      <span>{agent.status === "active" ? "Last active " : "Agent inactive · last active "}
                        {relativeTime(lastActivity.get(agent.id))}
                      </span>
                      <button className="text-link" onClick={() => onManageAgent(agent.id)} type="button">
                        Manage <Icon name="arrow" size={13} />
                      </button>
                    </div>
                  </article>
                );
              })}
              <div className="table-footer">
                <span>{pageSummary(agentsPage.items.length, agentsPage.page?.total)}</span>
                {agentsPage.page?.nextCursor && <Button disabled={agentsPage.loadingMore} onClick={agentsPage.more} size="sm" type="button" variant="secondary">Load more</Button>}
              </div>
            </div>
          ) : (
            <div className="agents-empty">
              <Panel>
                <EmptyState
                  action={onAddAgent ? <Button onClick={onAddAgent} type="button"><Icon name="plus" size={15} />Add your first agent</Button> : null}
                  className="is-agents"
                  description="Register your first AI agent and define what it can do."
                  icon="agents"
                  title="No agents connected"
                />
              </Panel>
              <h2>Getting started</h2>
              <div className="start-grid">
                <button onClick={onAddAgent} type="button">
                  <Icon name="agents" size={18} />
                  <strong>Register</strong>
                  <span>Create an agent</span>
                </button>
                <button onClick={onOpenPolicies} type="button">
                  <Icon name="shield" size={18} />
                  <strong>Configure</strong>
                  <span>Define policies</span>
                </button>
                <button onClick={onOpenSdk} type="button">
                  <Icon name="code" size={18} />
                  <strong>Connect</strong>
                  <span>Integrate the SDK</span>
                </button>
              </div>
            </div>
          )
        )}
      </DataState>
    </div>
  );
}

export function AgentCreateModal({ onClose, onCreated }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [createdKey, setCreatedKey] = useState("");
  const [copied, setCopied] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api.createAgent({ name, description: description || undefined });
      if (typeof result?.api_key !== "string" || !result.api_key) {
        throw new Error("The agent was created, but the API did not return its one-time key.");
      }
      setCreatedKey(result.api_key);
      onCreated();
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function copyKey() {
    try {
      await navigator.clipboard.writeText(createdKey);
      setCopied(true);
    } catch {
      setError("Clipboard access was denied. Select and copy the key manually.");
    }
  }

  function close() {
    setCreatedKey("");
    setCopied(false);
    onClose();
  }

  return (
    <Modal
      description={createdKey ? "Copy this credential now. It is only returned once." : "Connect an agent to your AgentShield workspace."}
      onClose={close}
      title={createdKey ? "Agent connected" : "Add agent"}
    >
      {createdKey ? (
        <div className="created-key">
          <div className="key-warning"><Icon name="alert" size={17} /> Store this key in the agent runtime, not in this dashboard.</div>
          <label className="field"><span>Agent API key</span><input readOnly value={createdKey} /></label>
          <Button onClick={copyKey} variant="secondary"><Icon name="copy" size={15} />{copied ? "Copied" : "Copy key"}</Button>
          {error && <div className="inline-error" role="alert">{error}</div>}
          <div className="form-actions"><Button onClick={close}>Done</Button></div>
        </div>
      ) : (
        <form className="form-stack" onSubmit={submit}>
          <label className="field">
            <span>Agent name</span>
            <input maxLength={120} onChange={(event) => setName(event.target.value)} required value={name} />
          </label>
          <label className="field">
            <span>Connection details <small>Optional</small></span>
            <input maxLength={2048} onChange={(event) => setDescription(event.target.value)} placeholder="e.g. Connected to Gmail" value={description} />
          </label>
          {error && <div className="inline-error" role="alert">{error}</div>}
          <div className="form-actions">
            <Button onClick={close} type="button" variant="secondary">Cancel</Button>
            <Button disabled={busy} type="submit">{busy ? "Connecting…" : "Add agent"}</Button>
          </div>
        </form>
      )}
    </Modal>
  );
}

const effectOptions = [
  { value: "ALLOW", label: "Allowed" },
  { value: "REQUIRE_APPROVAL", label: "Ask me" },
  { value: "BLOCK", label: "Not allowed" },
];

function AgentPolicyRule({ policy, onChange, busy }) {
  return (
    <div className="rule-row">
      <div className="rule-copy">
        <strong>{humanize(policy.action || policy.name)}</strong>
        <small>{policy.enabled ? "" : "Disabled. This rule does not match. "}{Number(policy.semantics_version) === 2 ? "Argument-aware. " : "Legacy. "}{summarizePolicy(policy)}</small>
      </div>
      <div aria-label={`Rule for ${policy.name}`} className="segmented rule-selector" role="group">
        {effectOptions.map((option) => (
          <button
            aria-pressed={policy.effect === option.value}
            className={`rule-option ${policy.effect === option.value ? `rule-option-${option.value.toLowerCase()}` : ""}`}
            disabled={busy}
            key={option.value}
            onClick={() => policy.effect !== option.value && onChange(policy, option.value)}
            type="button"
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function AgentPolicyCreateModal({ agentId, onClose, onCreated }) {
  const [name, setName] = useState("");
  const [tool, setTool] = useState("");
  const [action, setAction] = useState("");
  const [effect, setEffect] = useState("REQUIRE_APPROVAL");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.createPolicy({
        agent_id: agentId,
        name,
        tool: tool || undefined,
        action: action || undefined,
        effect,
        priority: 100,
        enabled: true,
      });
      onCreated();
    } catch (requestError) {
      setError(getErrorMessage(requestError));
      setBusy(false);
    }
  }

  return (
    <Modal description="Add a legacy rule for this agent. Argument-aware conditions are created on the Policies page. Requests without a matching rule remain blocked." onClose={onClose} title="Add a rule">
      <form className="form-stack" onSubmit={submit}>
        <label className="field">
          <span>Rule name</span>
          <input maxLength={120} onChange={(event) => setName(event.target.value)} required value={name} />
        </label>
        <div className="field-row">
          <label className="field">
            <span>Tool</span>
            <input onChange={(event) => setTool(event.target.value)} required value={tool} />
          </label>
          <label className="field">
            <span>Action</span>
            <input onChange={(event) => setAction(event.target.value)} required value={action} />
          </label>
        </div>
        <label className="field">
          <span>Decision</span>
          <select onChange={(event) => setEffect(event.target.value)} value={effect}>
            <option value="ALLOW">Allowed</option>
            <option value="REQUIRE_APPROVAL">Ask me</option>
            <option value="BLOCK">Not allowed</option>
          </select>
        </label>
        {error && <div className="inline-error" role="alert">{error}</div>}
        <div className="form-actions">
          <Button onClick={onClose} type="button" variant="secondary">Cancel</Button>
          <Button disabled={busy} type="submit">{busy ? "Saving…" : "Add rule"}</Button>
        </div>
      </form>
    </Modal>
  );
}

export function AgentDetailPage({ agentId, onBack, onChanged, onOpenPolicies, revision = 0 }) {
  const remote = useRemoteData(async () => {
    if (!agentId) throw new Error("No agent was selected.");
    const [agent, policiesResponse, actionsResponse] = await Promise.all([
      api.agent(agentId),
      api.listPolicies(agentId, { limit: PAGE_SIZE }),
      api.agentActions(agentId),
    ]);
    return {
      agent: requireRecord(agent, "agent", ["id", "name", "status"]),
      policies: requireArray(policiesResponse.items, "policies", ["id", "name", "effect"]),
      policyPage: policiesResponse.page,
      actions: requireArray(actionsResponse, "agent actions", ["id", "created_at"]),
    };
  }, `${agentId}:${revision}`);
  const [busyId, setBusyId] = useState("");
  const [mutationError, setMutationError] = useState("");
  const [createRuleOpen, setCreateRuleOpen] = useState(false);

  async function updateRule(policy, effect) {
    setMutationError("");
    setBusyId(policy.id);
    try {
      await api.updatePolicy(policy.id, { effect, expected_revision: policy.revision });
      onChanged();
    } catch (error) {
      setMutationError(getErrorMessage(error));
    } finally {
      setBusyId("");
    }
  }

  async function toggleAgent() {
    setMutationError("");
    setBusyId("agent");
    try {
      await api.updateAgent(agentId, {
        status: remote.data.agent.status === "active" ? "inactive" : "active",
      });
      onChanged();
    } catch (error) {
      setMutationError(getErrorMessage(error));
    } finally {
      setBusyId("");
    }
  }

  const latestBlocked = remote.data?.actions.find(
    (item) => item.decision === "BLOCK" || item.execution_status === "prevented",
  );
  const groupedRules = useMemo(() => {
    const groups = new Map();
    for (const policy of remote.data?.policies || []) {
      const group = humanize(policy.tool || "Other");
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(policy);
    }
    return [...groups.entries()];
  }, [remote.data]);

  return (
    <div className="page-content agent-detail-page">
      <DataState error={remote.error} loading={remote.loading} onRetry={remote.refresh}>
        {() => (
          <>
            <div className="detail-heading">
              <div>
                <button className="back-link" onClick={onBack} type="button">
                  <Icon name="back" size={15} /> Back to agents
                </button>
                <h1>{remote.data.agent.name}</h1>
                <p>{remote.data.agent.description || `Agent ${shortId(remote.data.agent.id)}`} · {remote.data.agent.status === "active" ? "Active" : "Paused"}</p>
              </div>
              <Button
                disabled={busyId === "agent"}
                onClick={toggleAgent}
                size="sm"
                variant="secondary"
              >
                <Icon name={remote.data.agent.status === "active" ? "pause" : "play"} size={15} />
                {remote.data.agent.status === "active" ? "Pause agent" : "Resume agent"}
              </Button>
            </div>
            {mutationError && <div className="inline-error page-error" role="alert">{mutationError}</div>}
            <div className="detail-grid">
              <Panel
                className="rules-panel"
                description={`Choose a rule for each action. Effect changes save automatically and send the loaded revision. ${Number.isFinite(remote.data.policyPage?.total) ? `${remote.data.policyPage.total} of ${MAX_POLICIES} policies.` : "Policy count unavailable."}`}
                actions={<Button onClick={() => setCreateRuleOpen(true)} size="sm" type="button"><Icon name="plus" size={14} /> Add policy</Button>}
                title="What can this agent do?"
              >
                {groupedRules.length ? (
                  groupedRules.map(([group, policies]) => (
                    <div className="rule-group" key={group}>
                      <div className="rule-group-title">{group.toUpperCase()}</div>
                      {policies.map((policy) => (
                        <AgentPolicyRule
                          busy={busyId === policy.id}
                          key={policy.id}
                          onChange={updateRule}
                          policy={policy}
                        />
                      ))}
                    </div>
                  ))
                ) : remote.data.policies.length ? null : (
                  <EmptyState
                    action={
                      <Button onClick={() => setCreateRuleOpen(true)}>
                        <Icon name="plus" size={14} /> Add a rule
                      </Button>
                    }
                    description="The API has no policy rules for this agent. Requests without a matching rule are blocked."
                    icon="policies"
                    title="No rules configured"
                  />
                )}
                {remote.data.policyPage?.nextCursor && (
                  <button className="text-link" onClick={onOpenPolicies} type="button">More policies are on the Policies page.</button>
                )}
              </Panel>
              <div className="detail-aside">
                {latestBlocked && (
                  <div className="blocked-callout">
                    <span className="blocked-icon"><Icon name="xCircle" size={17} /></span>
                    <div>
                      <strong>Stopped by AgentShield</strong>
                      <span>
                        {latestBlocked.decision === "BLOCK"
                          ? `${humanize(latestBlocked.action)} ${humanize(latestBlocked.tool)} was blocked by policy.`
                          : "Execution was prevented before the tool was run."}
                      </span>
                    </div>
                  </div>
                )}
                <Panel className="latest-panel" title="Latest decisions">
                  {remote.data.actions.length ? (
                    <div className="latest-list">
                      {remote.data.actions.slice(0, 3).map((item) => {
                        const tone = decisionTone(item.decision);
                        return (
                          <div className="latest-item" key={item.id}>
                            <span className={`activity-dot activity-dot-${tone}`} />
                            <div><strong>{eventText(item)}</strong><small>{decisionLabel(item.decision)} · {relativeTime(item.created_at)}</small></div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="aside-empty">No action requests recorded for this agent.</div>
                  )}
                </Panel>
                <div className="detail-last-active">
                  <Icon name="clock" size={14} />
                  Last active {relativeTime(remote.data.actions[0]?.created_at)}
                </div>
              </div>
            </div>
            <CredentialPanel agentId={agentId} />
          </>
        )}
      </DataState>
      {createRuleOpen && (
        <AgentPolicyCreateModal
          agentId={agentId}
          onClose={() => setCreateRuleOpen(false)}
          onCreated={() => {
            setCreateRuleOpen(false);
            onChanged();
          }}
        />
      )}
    </div>
  );
}

const activityFilters = [
  { id: "all", label: "All", decision: undefined },
  { id: "allowed", label: "Allowed", decision: "ALLOW" },
  { id: "pending", label: "Needs permission", decision: "REQUIRE_APPROVAL" },
  { id: "blocked", label: "Not allowed", decision: "BLOCK" },
];

export function ActivityPage({ revision = 0 }) {
  const [filter, setFilter] = useState("all");
  const selectedFilter = activityFilters.find((item) => item.id === filter);
  const remote = useRemoteData(async () => {
    const [agentsResponse, ...pages] = await Promise.all([
      api.agents(),
      ...activityFilters.map((item) =>
        api.auditLogs(
          item.id === selectedFilter.id ? 50 : 1,
          0,
          { decision: item.decision },
        ),
      ),
    ]);
    const auditPages = pages.map(validateAuditPage);
    const auditPage = auditPages[activityFilters.findIndex((item) => item.id === selectedFilter.id)];
    const agents = requireArray(agentsResponse, "agents", ["id", "name", "status"]);
    return {
      ...auditPage,
      counts: Object.fromEntries(
        activityFilters.map((item, index) => [item.id, auditPages[index].total]),
      ),
      agentNames: new Map(agents.map((agent) => [agent.id, agent.name])),
    };
  }, `${selectedFilter.decision || "all"}:${revision}`);

  return (
    <div className="page-content">
      <PageHeading
        description="Everything your agents tried to do, and what AgentShield decided."
        title="Activity"
      />
      <DataState error={remote.error} loading={remote.loading} onRetry={remote.refresh}>
        {() => (
          <>
            <div aria-label="Filter activity by decision" className="filter-chips" role="group">
              {activityFilters.map((item) => (
                <button
                  aria-pressed={filter === item.id}
                  className={`filter-chip ${filter === item.id ? "filter-chip-active" : ""}`}
                  key={item.id}
                  onClick={() => setFilter(item.id)}
                  type="button"
                >
                  {item.id !== "all" && <span className={`activity-dot activity-dot-${item.id === "allowed" ? "green" : item.id === "pending" ? "orange" : "red"}`} />}
                  {item.label}<b>{remote.data.counts[item.id].toLocaleString()}</b>
                </button>
              ))}
              <button aria-label="Refresh activity" className="icon-button activity-refresh" onClick={remote.refresh} type="button">
                <Icon name="refresh" size={15} />
              </button>
            </div>
            <Panel className="activity-table-panel">
              {remote.data.items.length ? (
                <div className="table-scroll">
                  <table className="activity-table">
                    <thead><tr><th>Time</th><th>Agent</th><th>Action</th><th>Result</th><th>Reason</th></tr></thead>
                    <tbody>
                      {remote.data.items.map((item) => {
                        const tone = decisionTone(item.decision);
                        return (
                          <tr key={item.id}>
                            <td>{new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" }).format(new Date(item.created_at))}</td>
                            <td>{remote.data.agentNames.get(item.agent_id) || `Agent ${shortId(item.agent_id)}`}</td>
                            <td>{eventText(item)}</td>
                            <td><span className={`result-pill result-${tone}`}><i />{decisionLabel(item.decision)}</span></td>
                            <td className="reason-cell">{humanize(item.reason_code || item.event_type)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState
                  description={`No ${selectedFilter.label.toLowerCase()} events were returned by the audit API.`}
                  icon="activity"
                  title="No activity to show"
                />
              )}
              {remote.data.total > 50 && (
                <div className="table-footer">Showing 50 of {remote.data.total.toLocaleString()} events.</div>
              )}
            </Panel>
          </>
        )}
      </DataState>
    </div>
  );
}

function loadNotifications() {
  const saved = window.localStorage.getItem(NOTIFICATION_STORAGE_KEY);
  if (!saved) return NOTIFICATION_DEFAULTS;
  try {
    const parsed = JSON.parse(saved);
    if (!parsed || typeof parsed !== "object") return NOTIFICATION_DEFAULTS;
    const flag = (key) => (typeof parsed[key] === "boolean" ? parsed[key] : NOTIFICATION_DEFAULTS[key]);
    return { permission: flag("permission"), blocked: flag("blocked"), summary: flag("summary") };
  } catch {
    return NOTIFICATION_DEFAULTS;
  }
}

function SettingToggle({ checked, onChange, label }) {
  return (
    <button
      aria-checked={checked}
      aria-label={label}
      className={`setting-toggle ${checked ? "setting-toggle-on" : ""}`}
      onClick={() => onChange(!checked)}
      role="switch"
      type="button"
    >
      <span />
    </button>
  );
}

function ThemeMark({ name }) {
  if (name === "system") {
    return (
      <svg aria-hidden="true" fill="none" height="18" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="18">
        <rect x="3" y="4" width="18" height="13" rx="2" />
        <path d="M8 21h8M12 17v4" />
      </svg>
    );
  }
  return <Icon name={name} size={18} />;
}

function LockMark() {
  return (
    <svg aria-hidden="true" fill="none" height="18" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="18">
      <rect x="5" y="11" width="14" height="9" rx="2" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3" />
    </svg>
  );
}

function ThemePreviewChrome() {
  return (
    <>
      <span className="theme-preview-bar" />
      <span className="theme-preview-side" />
      <span className="theme-preview-main"><span /><span /></span>
    </>
  );
}

function ThemePicker({ themeMode, onThemeChange }) {
  const buttons = useRef([]);

  function onKeyDown(event) {
    const next = nextThemeMode(themeMode, event.key);
    if (!next) return;
    event.preventDefault();
    onThemeChange(next);
    const index = THEME_MODES.findIndex((mode) => mode.id === next);
    window.requestAnimationFrame(() => buttons.current[index]?.focus());
  }

  return (
    <div aria-label="Theme" className="settings-themes" onKeyDown={onKeyDown} role="radiogroup">
      {THEME_MODES.map((mode, index) => {
        const selected = themeMode === mode.id;
        return (
          <button
            aria-checked={selected}
            className={selected ? "theme-card is-selected" : "theme-card"}
            key={mode.id}
            onClick={() => onThemeChange(mode.id)}
            ref={(node) => { buttons.current[index] = node; }}
            role="radio"
            tabIndex={selected ? 0 : -1}
            type="button"
          >
            <span aria-hidden="true" className={`theme-preview is-${mode.id}`}>
              {mode.id === "system" ? (
                <>
                  <span className="theme-half is-light"><span className="theme-mini"><ThemePreviewChrome /></span></span>
                  <span className="theme-half is-dark"><span className="theme-mini"><ThemePreviewChrome /></span></span>
                </>
              ) : (
                <ThemePreviewChrome />
              )}
            </span>
            <span className="theme-card-meta">
              <ThemeMark name={mode.icon} />
              <span>{mode.label}</span>
              {selected && (
                <span className="theme-card-check">
                  <Icon name="check" size={14} />
                </span>
              )}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function SignOutDialog({ busy, onCancel, onConfirm }) {
  const dialogRef = useRef(null);
  const cancelRef = useRef(null);

  useEffect(() => {
    cancelRef.current?.focus();
    function onKey(event) {
      if (event.key === "Escape" && !busy) {
        event.preventDefault();
        onCancel();
        return;
      }
      if (event.key !== "Tab" || !dialogRef.current) return;
      const items = [...dialogRef.current.querySelectorAll("button:not(:disabled)")];
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [busy, onCancel]);

  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && !busy && onCancel()}>
      <section aria-describedby="sign-out-copy" aria-labelledby="sign-out-title" aria-modal="true" className="modal settings-dialog" ref={dialogRef} role="dialog">
        <div className="modal-heading">
          <div>
            <h2 id="sign-out-title">Sign out?</h2>
            <p id="sign-out-copy">This ends your AgentShield session on this browser.</p>
          </div>
        </div>
        <div className="settings-dialog-actions">
          <button className="button button-secondary button-md" onClick={onCancel} ref={cancelRef} type="button">Cancel</button>
          <button className="button button-secondary-danger button-md" disabled={busy} onClick={onConfirm} type="button">{busy ? "Signing out…" : "Sign out"}</button>
        </div>
      </section>
    </div>
  );
}

export function SettingsPage({ focusTarget, themeMode, onThemeChange, onLogout, user }) {
  const [notifications, setNotifications] = useState(loadNotifications);
  const [logoutError, setLogoutError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const signOutRef = useRef(null);
  const account = accountPresentation(user);

  useEffect(() => {
    if (!focusTarget?.section) return;
    const node = document.getElementById(focusTarget.section);
    if (!node) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    node.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
    node.setAttribute("tabindex", "-1");
    node.focus({ preventScroll: true });
  }, [focusTarget]);

  useEffect(() => {
    const stored = {
      permission: Boolean(notifications.permission),
      blocked: Boolean(notifications.blocked),
      summary: Boolean(notifications.summary),
    };
    window.localStorage.setItem(NOTIFICATION_STORAGE_KEY, JSON.stringify(stored));
  }, [notifications]);

  const cancelSignOut = useCallback(() => {
    if (signingOut) return;
    setConfirming(false);
    window.requestAnimationFrame(() => signOutRef.current?.focus());
  }, [signingOut]);

  async function confirmSignOut() {
    setLogoutError("");
    setSigningOut(true);
    try {
      await onLogout();
    } catch (error) {
      setLogoutError(getErrorMessage(error));
      setSigningOut(false);
      setConfirming(false);
    }
  }

  function setNotification(key, value) {
    setNotifications((current) => ({ ...current, [key]: value }));
  }

  return (
    <div className="page-content settings-page">
      <PageHeading
        description="Appearance, security defaults, and preferences saved in this browser."
        title="Settings"
      />
      <Panel className="settings-panel" description="Light, dark, or the same theme as this device." headingId="settings-appearance" title="Appearance">
        <ThemePicker onThemeChange={onThemeChange} themeMode={themeMode} />
      </Panel>

      <div className="settings-grid">
        <Panel className="settings-panel" description="What happens when an action matches no policy." title="Security defaults">
          <div className="settings-panel-body">
            <div aria-readonly="true" className="settings-deny">
              <span className="settings-lock"><LockMark /></span>
              <div>
                <p className="settings-kicker">Default deny</p>
                <strong>Block by default</strong>
                <p>Actions without a matching policy are automatically blocked.</p>
                <p>This behavior is enforced by the backend and cannot be changed here.</p>
              </div>
            </div>
          </div>
        </Panel>

        <Panel className="settings-panel" description="Manage your current session." headingId="settings-account" title="Account">
          <div className="settings-panel-body">
            <div className="settings-account">
              <span aria-hidden="true" className="settings-avatar">
                {account.initials || <Icon name="agents" size={20} />}
              </span>
              <div>
                <strong>{account.title}</strong>
                <p>{account.detail}</p>
              </div>
              <button className="button button-secondary-danger button-md settings-signout" onClick={() => setConfirming(true)} ref={signOutRef} type="button">
                <Icon name="logout" size={16} />
                Sign out
              </button>
            </div>
            {logoutError && <div className="inline-error" role="alert">{logoutError}</div>}
          </div>
        </Panel>
      </div>

      <Panel className="settings-panel" description="Manage your browser-local preferences." title="Notification preferences">
        <p className="settings-callout">Preferences are saved locally in this browser. Email, push notifications and daily summary delivery are not currently supported.</p>
        {NOTIFICATION_PREFERENCES.map(([key, title, description]) => (
          <div className="settings-preference" key={key}>
            <div>
              <strong>{title}</strong>
              <p>{description}</p>
            </div>
            <SettingToggle checked={notifications[key]} label={title} onChange={(value) => setNotification(key, value)} />
          </div>
        ))}
      </Panel>

      {confirming && <SignOutDialog busy={signingOut} onCancel={cancelSignOut} onConfirm={confirmSignOut} />}
    </div>
  );
}
