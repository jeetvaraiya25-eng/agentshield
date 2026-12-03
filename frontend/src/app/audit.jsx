import React, { useEffect, useRef, useState } from "react";
import { Button, EmptyState, ErrorState, formatDate, Icon, LoadingState, PageHeading, Panel } from "../components/Ui.jsx";
import { api } from "../services/api.js";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import { humanize } from "../services/records.js";
import { usePagedList } from "./paging.jsx";

const DECISIONS = [
  { id: "", label: "All decisions" },
  { id: "ALLOW", label: "Allow" },
  { id: "REQUIRE_APPROVAL", label: "Require approval" },
  { id: "BLOCK", label: "Block" },
];

const EVENT_TYPES = [
  "",
  "action_requested",
  "action_decided",
  "approval_decided",
  "execution_claimed",
  "execution_succeeded",
  "execution_failed",
  "execution_prevented",
  "execution_replayed",
  "execution_deferred",
  "execution_uncertain",
  "execution_recovered",
];

function FilterMenu({ label, value, options, onChange }) {
  const [open, setOpen] = useState(false);
  const root = useRef(null);
  const selected = options.find((item) => item.id === value) || options[0];

  useEffect(() => {
    if (!open) return undefined;
    function onPointer(event) {
      if (!root.current?.contains(event.target)) setOpen(false);
    }
    function onKey(event) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className={`agent-picker${open ? " is-open" : ""}`} ref={root}>
      <button
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-label={label}
        className="agent-picker-button"
        onClick={() => setOpen((current) => !current)}
        type="button"
      >
        <span>{selected.label}</span>
      </button>
      {open && (
        <ul className="agent-picker-menu" role="listbox">
          {options.map((item) => (
            <li key={item.id || "all"}>
              <button
                aria-selected={item.id === value}
                onClick={() => {
                  onChange(item.id);
                  setOpen(false);
                }}
                role="option"
                type="button"
              >
                {item.label}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function AuditPage({ revision = 0, onOpenAction }) {
  const [decision, setDecision] = useState("");
  const [eventType, setEventType] = useState("");
  const [agentId, setAgentId] = useState("");
  const agents = usePagedList(`audit-agents:${revision}`, (cursor) => api.listAgents({ limit: PAGE_SIZE, cursor: cursor || undefined }));
  const logs = usePagedList(`${decision}:${eventType}:${agentId}:${revision}`, (cursor) =>
    api.listAudit(
      { decision: decision || undefined, event_type: eventType || undefined, agent_id: agentId || undefined },
      { limit: PAGE_SIZE, cursor: cursor || undefined },
    ));
  const names = new Map(agents.items.map((agent) => [agent.id, agent.name]));
  const filtersActive = Boolean(decision || eventType || agentId);
  const eventOptions = EVENT_TYPES.map((item) => ({ id: item, label: item ? humanize(item) : "All events" }));
  const agentOptions = [{ id: "", label: "All owned agents" }, ...agents.items.map((agent) => ({ id: agent.id, label: agent.name }))];

  function resetFilters() {
    setDecision("");
    setEventType("");
    setAgentId("");
  }

  return (
    <div className="page-content">
      <PageHeading description="Track security decisions and agent activity." title="Audit logs" />
      <div className="audit-filters">
        <label className="field">
          <span>Decision</span>
          <FilterMenu label="Decision" onChange={setDecision} options={DECISIONS} value={decision} />
        </label>
        <label className="field">
          <span>Event</span>
          <FilterMenu label="Event" onChange={setEventType} options={eventOptions} value={eventType} />
        </label>
        <label className="field">
          <span>Agent</span>
          <FilterMenu label="Agent" onChange={setAgentId} options={agentOptions} value={agentId} />
        </label>
      </div>
      <div className="audit-filter-actions">
        <Button disabled={!filtersActive} onClick={resetFilters} type="button" variant="secondary">Reset filters</Button>
        {agents.page?.nextCursor && <Button onClick={agents.more} size="sm" type="button" variant="secondary">Load more agents</Button>}
      </div>
      {logs.loading ? <LoadingState label="Loading audit events…" /> : logs.error && !logs.items.length ? <ErrorState error={logs.error} onRetry={logs.refresh} /> : (
        <>
          <Panel className="audit-history" title="Audit history">
            {logs.items.length ? (
              <div className="table-scroll">
                <table className="activity-table">
                  <thead><tr><th>Time</th><th>Agent</th><th>Event</th><th>Decision</th><th>Tool</th><th>Action</th><th></th></tr></thead>
                  <tbody>
                    {logs.items.map((item) => (
                      <tr key={item.id}>
                        <td>{formatDate(item.created_at)}</td>
                        <td>{names.get(item.agent_id) || item.agent_id}</td>
                        <td>{humanize(item.event_type)}</td>
                        <td>{item.decision ? humanize(item.decision) : "None"}</td>
                        <td>{item.tool}</td>
                        <td>{item.action}</td>
                        <td>{item.action_request_id && <Button onClick={() => onOpenAction(item.action_request_id)} size="sm" type="button" variant="secondary">Action</Button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="table-footer">
                  <span>{pageSummary(logs.items.length, logs.page?.total)} This is the backend total for the active filters, not a count of only this page.</span>
                  {logs.page?.nextCursor ? <Button disabled={logs.loadingMore} onClick={logs.more} size="sm" type="button" variant="secondary">Load more</Button> : <span>No further pages.</span>}
                </div>
              </div>
            ) : (
              <EmptyState
                className="is-agents"
                description={filtersActive
                  ? "No audit events matched these filters. Reset them to see the full recorded history."
                  : "Events appear here after a protected action is requested, a person approves or rejects it, or an execution is recorded."}
                icon="activity"
                title={filtersActive ? "No matching events" : "No audit events yet"}
              />
            )}
          </Panel>
          {!logs.items.length && (
            <section className="guide">
              <div className="guide-cards">
                <article className="is-info">
                  <Icon name="shield" size={18} />
                  <strong>Policy decisions</strong>
                  <span>A request is recorded, then the policy engine records allow, block, or require approval.</span>
                </article>
                <article className="is-info">
                  <Icon name="agents" size={18} />
                  <strong>Human approvals</strong>
                  <span>A person’s approval or rejection is recorded. That decision does not execute the action.</span>
                </article>
                <article className="is-info">
                  <Icon name="activity" size={18} />
                  <strong>Execution events</strong>
                  <span>Claim, success, failure, prevention, replay, deferral, an uncertain outcome, and recovery are recorded separately.</span>
                </article>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
