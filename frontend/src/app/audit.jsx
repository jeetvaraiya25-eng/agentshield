import React, { useState } from "react";
import { Button, EmptyState, ErrorState, formatDate, LoadingState, PageHeading, Panel } from "../components/Ui.jsx";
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

  return (
    <div className="page-content">
      <PageHeading description="Audit events are written by the backend. This page does not invent events from clicks in the dashboard." title="Audit logs" />
      <div className="field-row">
        <label className="field">
          <span>Decision</span>
          <select onChange={(event) => setDecision(event.target.value)} value={decision}>
            {DECISIONS.map((item) => <option key={item.id || "all"} value={item.id}>{item.label}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Event</span>
          <select onChange={(event) => setEventType(event.target.value)} value={eventType}>
            {EVENT_TYPES.map((item) => <option key={item || "all"} value={item}>{item ? humanize(item) : "All events"}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Agent</span>
          <select onChange={(event) => setAgentId(event.target.value)} value={agentId}>
            <option value="">All owned agents</option>
            {agents.items.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
          </select>
        </label>
      </div>
      {agents.page?.nextCursor && <Button onClick={agents.more} size="sm" type="button" variant="secondary">Load more agents</Button>}
      {logs.loading ? <LoadingState label="Loading audit events…" /> : logs.error && !logs.items.length ? <ErrorState error={logs.error} onRetry={logs.refresh} /> : (
        <Panel title="Sanitized events">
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
          ) : <EmptyState description="No audit events matched these filters." icon="activity" title="No events" />}
        </Panel>
      )}
    </div>
  );
}
