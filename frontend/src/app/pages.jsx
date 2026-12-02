import React, { useEffect, useMemo, useRef, useState } from "react";
import { CredentialPanel } from "./credentials.jsx";
import { usePagedList } from "./paging.jsx";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import { approvalPresentation, decisionSubmissionAllowed, validateApprovalList } from "../services/approvals.js";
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

export function DashboardPage({ onViewActivity, onAgentCount, revision = 0 }) {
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
    return { dashboard, agentNames, approvals: approvalDetails };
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
  const activity = summary?.recent_activity || [];

  useEffect(() => {
    if (Number.isInteger(summary?.agents?.total)) onAgentCount?.(summary.agents.total);
  }, [summary, onAgentCount]);

  const heading = (
    <PageHeading
      description="Review what your agents tried to do and how AgentShield responded."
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
              <StatCard
                detail="Policy allowed"
                icon="checkCircle"
                label="Allowed"
                tone="green"
                value={decisions.allow.toLocaleString()}
              />
              <StatCard
                detail="Waiting for your decision"
                icon="alertTriangle"
                label="Needs your permission"
                tone="amber"
                value={summary.approvals.actionable_pending.toLocaleString()}
              />
              <StatCard
                detail="Stopped by the policy engine"
                icon="xCircle"
                label="Not allowed"
                tone="red"
                value={decisions.block.toLocaleString()}
              />
            </div>

            {decisionError && <div className="inline-error page-error" role="alert">{decisionError}</div>}
            <div className="overview-grid">
              <Panel
                className="permission-panel"
                title={
                  <span className="panel-title-with-pill">
                    Needs your permission
                    <span className="permission-pill"><i /> Needs permission</span>
                  </span>
                }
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
                ) : (
                  <div className="overview-empty">No action requests need your permission.</div>
                )}
              </Panel>
              <Panel className="recent-panel" title="Recent activity">
                <ActivityFeed
                  agentNames={data.agentNames}
                  items={activity}
                  onViewAll={onViewActivity}
                />
              </Panel>
            </div>
            <p className="metric-disclaimer">
              Allowed and blocked counts are all-time policy decisions; pending is the current actionable approval count. The API does not provide day-only counts.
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

export function AgentsPage({ onManageAgent, onAgentCount, revision = 0 }) {
  const agentsPage = usePagedList(String(revision), (cursor) => api.listAgents({ limit: PAGE_SIZE, cursor: cursor || undefined }));
  const policyPreview = useRemoteData(async () => {
    const pairs = await Promise.all(agentsPage.items.map(async (agent) => {
      const page = await api.listPolicies(agent.id, { limit: 3 });
      requireArray(page.items, "policies", ["id", "name", "effect"]);
      return [agent.id, page];
    }));
    return new Map(pairs);
  }, agentsPage.items.map((agent) => agent.id).join(","));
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
      description={`${Number.isFinite(agentsPage.page?.total) ? agentsPage.page.total : "—"} agents connected. You decide what each one can do.`}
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
                const preview = policyPreview.data?.get(agent.id);
                const policies = preview?.items || [];
                const policyTotal = preview?.page?.total;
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
                        <small>{agent.description || `${policies.length} ${policies.length === 1 ? "rule" : "rules"} configured`}</small>
                      </span>
                      <Icon className="agent-chevron" name="chevronRight" size={17} />
                    </button>
                    {policies.length ? (
                      <div className="agent-permissions">
                        {policies.slice(0, 3).map((policy) => (
                          <div className="agent-permission-row" key={policy.id}>
                            <span>{humanize(policy.action || policy.tool || policy.name)}</span>
                            <StatusPill value={effectLabel(policy.effect)} />
                          </div>
                        ))}
                        {Number.isFinite(policyTotal) && policyTotal > policies.length && <div className="agent-more-rules">+{policyTotal - policies.length} more rules</div>}
                      </div>
                    ) : (
                      <div className="agent-no-rules">No rules configured. Unmatched requests are blocked.</div>
                    )}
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
            <Panel>
              <EmptyState
                description="Use Add agent to register the first agent in this workspace."
                icon="agents"
                title="No agents connected"
              />
            </Panel>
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
        <small>{policy.enabled ? "" : "Disabled. This rule does not match. "}{policy.description || `${humanize(policy.tool || "Any tool")} · ${humanize(policy.action || "any action")}`}</small>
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
    <Modal description="Add a rule for this agent. Requests without a matching rule remain blocked." onClose={onClose} title="Add a rule">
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
      await api.updatePolicy(policy.id, { effect });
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
                description="Choose a rule for each action. Changes save automatically."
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

const themeModes = [
  { id: "light", label: "Light" },
  { id: "dark", label: "Dark" },
  { id: "system", label: "System" },
];

const notificationDefaults = {
  permission: true,
  blocked: true,
  summary: false,
};

function loadNotifications() {
  const saved = window.localStorage.getItem("agentshield-notifications");
  if (!saved) return notificationDefaults;
  try {
    return { ...notificationDefaults, ...JSON.parse(saved) };
  } catch {
    return notificationDefaults;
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

export function SettingsPage({ themeMode, onThemeChange, onLogout, user }) {
  const [notifications, setNotifications] = useState(loadNotifications);
  const [logoutError, setLogoutError] = useState("");

  useEffect(() => {
    window.localStorage.setItem("agentshield-notifications", JSON.stringify(notifications));
  }, [notifications]);

  async function signOut() {
    setLogoutError("");
    try {
      await onLogout();
    } catch (error) {
      setLogoutError(getErrorMessage(error));
    }
  }

  function setNotification(key, value) {
    setNotifications((current) => ({ ...current, [key]: value }));
  }

  return (
    <div className="page-content settings-page">
      <PageHeading
        description="Choose how AgentShield looks and when it contacts you."
        title="Settings"
      />
      <Panel className="settings-panel" title="Appearance">
        <div className="setting-row">
          <div><strong>Theme</strong><small>Light and dark mode are both available.</small></div>
          <div aria-label="Theme" className="segmented theme-segmented" role="group">
            {themeModes.map((mode) => (
              <button
                aria-pressed={themeMode === mode.id}
                className={themeMode === mode.id ? "segment-selected" : ""}
                key={mode.id}
                onClick={() => onThemeChange(mode.id)}
                type="button"
              >
                {mode.label}
              </button>
            ))}
          </div>
        </div>
      </Panel>

      <Panel className="settings-panel" title="New actions">
        <div className="setting-row">
          <div>
            <strong>Default rule</strong>
            <small>What AgentShield does when an action has no matching policy.</small>
          </div>
          <div aria-label="Default action rule" className="segmented default-rule-segmented" role="group">
            <button disabled title="The backend does not support a global allow default." type="button">Allowed</button>
            <button disabled title="The backend does not support a global approval default." type="button">Ask me</button>
            <button aria-pressed="true" className="rule-option-block" disabled type="button">Not allowed</button>
          </div>
        </div>
        <p className="settings-note">The backend blocks requests with no matching policy; this setting is read-only.</p>
      </Panel>

      <Panel className="settings-panel notifications-panel" title="Notifications">
        {[
          ["permission", "Needs permission", "Tell me when an agent is waiting for my decision."],
          ["blocked", "Not allowed", "Tell me when an action is stopped."],
          ["summary", "Daily summary", "A browser-local preference. AgentShield does not send email from this switch."],
        ].map(([key, title, description]) => (
          <div className="setting-row notification-row" key={key}>
            <div><strong>{title}</strong><small>{description}</small></div>
            <SettingToggle
              checked={notifications[key]}
              label={title}
              onChange={(value) => setNotification(key, value)}
            />
          </div>
        ))}
        <p className="settings-note">These are saved in this browser. The current API does not deliver notification preferences.</p>
      </Panel>

      <Panel className="settings-panel account-panel" title="Account">
        <div className="setting-row">
          <div>
            <strong>{user?.name || "Your account"}</strong>
            <small>{user?.email || "Your name is unavailable after refresh. The API has no profile endpoint."}</small>
          </div>
          <Button onClick={signOut} size="sm" variant="secondary">Sign out</Button>
        </div>
        {logoutError && <div className="inline-error" role="alert">{logoutError}</div>}
      </Panel>
    </div>
  );
}
