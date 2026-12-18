import React, { useRef, useState } from "react";
import { Button, EmptyState, ErrorState, formatDate, getErrorMessage, LoadingState, PageHeading, Panel } from "../components/Ui.jsx";
import { approvalPresentation, decisionSubmissionAllowed, resolveApprovalIdentities, validateApprovalList } from "../services/approvals.js";
import { api } from "../services/api.js";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import { actionStateView, argumentRows, executionCopy, humanize, safeJson } from "../services/records.js";
import { usePagedList } from "./paging.jsx";

const FILTERS = [
  { id: "pending", label: "Pending", tone: "pending" },
  { id: "approved", label: "Approved", tone: "approved" },
  { id: "rejected", label: "Rejected", tone: "rejected" },
];

const EMPTY_COPY = {
  pending: ["You're all caught up", "No pending approvals. Requests requiring your review will appear here.", "is-caught-up", "shield"],
  approved: ["No approved requests", "Approved requests will appear here.", "", "checkCircle"],
  rejected: ["No rejected requests", "Rejected requests will appear here.", "", "xCircle"],
};

export function ApprovalsPage({ revision = 0, onOpenAction }) {
  const [status, setStatus] = useState("pending");
  const [comment, setComment] = useState("");
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");
  const deciding = useRef(false);
  const knownAgents = useRef(new Map());
  const lookupGeneration = useRef(0);
  const remote = usePagedList(`${status}:${revision}`, async (cursor) => {
    const generation = cursor ? lookupGeneration.current : ++lookupGeneration.current;
    if (!cursor) knownAgents.current = new Map();
    const page = await api.listApprovals({ status }, { limit: PAGE_SIZE, cursor: cursor || undefined });
    const approvals = validateApprovalList(page.items);
    const detailed = await Promise.all(approvals.map(async (approval) => {
      try {
        const action = await api.action(approval.action_request_id);
        const matches = typeof action?.id === "string" && action.id === approval.action_request_id && typeof action.agent_id === "string" && action.agent_id;
        return { ...approval, action: matches ? action : null };
      } catch {
        return { ...approval, action: null };
      }
    }));
    const resolved = await resolveApprovalIdentities({
      rows: detailed,
      known: knownAgents.current,
      fetchAgent: (agentId) => api.agent(agentId),
    });
    if (generation === lookupGeneration.current) {
      for (const row of resolved) {
        if (row.identityVerified) knownAgents.current.set(row.agentId, { id: row.agentId, name: row.agentName });
      }
    }
    return { items: resolved, page: page.page };
  });

  async function decide(approval, decision) {
    if (deciding.current) return;
    if (!decisionSubmissionAllowed({ approval, action: approval.action, identityVerified: approval.identityVerified, busy: false })) {
      setError(approval.action ? "This approval can no longer be decided." : "This approval cannot be decided until its action details are verified.");
      return;
    }
    deciding.current = true;
    setBusyId(approval.id);
    setError("");
    try {
      const body = { status: decision };
      if (comment.trim()) body.comment = comment.trim();
      await api.decideApproval(approval.id, body);
      setComment("");
      remote.refresh();
    } catch (requestError) {
      if (requestError?.status === 409) remote.refresh();
      setError(requestError?.status === 409
        ? `${getErrorMessage(requestError)} The approval was not recorded as approved. The current record was refreshed and was not submitted again.`
        : getErrorMessage(requestError));
    } finally {
      deciding.current = false;
      setBusyId("");
    }
  }

  return (
    <div className="page-content">
      <PageHeading
        description="Review sensitive actions before they proceed. Approving a request does not execute it. Execution is a separate request."
        title="Approvals"
      />
      <div aria-label="Approval status" className="approval-tabs" role="group">
        {FILTERS.map((item) => (
          <button aria-pressed={status === item.id} className={`is-${item.tone}`} key={item.id} onClick={() => setStatus(item.id)} type="button">{item.label}</button>
        ))}
      </div>
      {error && <div className="inline-error page-error" role="alert">{error}</div>}
      {status === "pending" && remote.items.length > 0 && (
        <label className="field">
          <span>Optional comment for the next decision</span>
          <input maxLength={2048} onChange={(event) => setComment(event.target.value)} value={comment} />
        </label>
      )}
      {remote.loading ? <LoadingState label="Loading approvals…" /> : remote.error && !remote.items.length ? (
        <ErrorState error={remote.error} onRetry={remote.refresh} />
      ) : (
        <Panel className="approval-board">
          {remote.items.length ? remote.items.map((approval) => (
            <ApprovalCard
              approval={approval}
              busy={busyId === approval.id}
              key={approval.id}
              onDecide={decide}
              onOpenAction={onOpenAction}
              onRetry={remote.refresh}
            />
          )) : (
            <EmptyState
              className={EMPTY_COPY[status][2]}
              description={EMPTY_COPY[status][1]}
              icon={EMPTY_COPY[status][3]}
              title={EMPTY_COPY[status][0]}
            />
          )}
          {remote.items.length > 0 && (
            <div className="table-footer">
              <span>{pageSummary(remote.items.length, remote.page?.total)}</span>
              {remote.page?.nextCursor && <Button disabled={remote.loadingMore} onClick={remote.more} size="sm" type="button" variant="secondary">Load more</Button>}
            </div>
          )}
        </Panel>
      )}
      <p className="metric-disclaimer">Approval authorizes a request. It does not execute it. Expired requests stay in Pending and cannot be approved.</p>
    </div>
  );
}

function ApprovalCard({ approval, busy, onDecide, onOpenAction, onRetry }) {
  const view = approvalPresentation(approval, approval.action, approval.verifiedAgent);
  const state = approval.action ? actionStateView(approval.action) : null;
  const agentLabel = view.agentName || (view.agentId ? `Agent ${view.agentId}` : "");
  return (
    <article className="request-row">
      <div className="request-copy">
        <strong>
          {view.detailFailed
            ? "Action details are unavailable"
            : view.identityVerified
              ? `${agentLabel} wants to ${humanize(approval.action.action)} ${humanize(approval.action.tool)}`
              : "Agent identity could not be verified"}
        </strong>
        <small>
          {view.detailFailed
            ? "Approve and deny stay disabled until the action record matches this approval."
            : view.identityVerified
              ? `Verified agent ${agentLabel}. Agent id ${view.agentId}. Tool ${approval.action.tool}. Action ${approval.action.action}.`
              : "Approve and deny stay disabled until this agent is verified. The action request identifier is not used as an agent identifier."}
        </small>
        {state && (
          <small>
            Policy decision {humanize(state.decision)}. Lifecycle {humanize(state.lifecycle)}. Approval {humanize(state.approval)}{state.approvalExpired ? ", effectively expired" : ""}. Execution {executionCopy(state.execution)}
          </small>
        )}
        <small>Opened {formatDate(approval.created_at)}{approval.comment ? `. Comment ${approval.comment}` : ""}</small>
        {approval.action?.resource && <small>Resource {approval.action.resource}. Resource is not an authorization input.</small>}
        {approval.action && argumentRows(approval.action.arguments).length > 0 && (
          <dl className="argument-list">
            {argumentRows(approval.action.arguments).map((row) => <div key={row.key}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}
          </dl>
        )}
        <small>Approval applies only to this stored request, including these arguments.</small>
        {state?.decision === "REQUIRE_APPROVAL" && <small>Approving this request does not execute it.</small>}
      </div>
      <div className="request-actions">
        {view.detailFailed && <Button onClick={onRetry} size="sm" type="button" variant="secondary">Check again</Button>}
        {approval.action && <Button onClick={() => onOpenAction(approval.action.id)} size="sm" type="button" variant="secondary">Open action</Button>}
        <Button disabled={busy || !view.actionable} onClick={() => onDecide(approval, "rejected")} size="sm" type="button" variant="deny">Reject</Button>
        <Button disabled={busy || !view.actionable} onClick={() => onDecide(approval, "approved")} size="sm" type="button" variant="approve">Approve</Button>
      </div>
    </article>
  );
}

