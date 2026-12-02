const APPROVAL_STATUSES = new Set(["pending", "approved", "rejected"]);

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function validateApproval(value) {
  if (!isRecord(value)) throw new Error("The API returned an invalid approvals response.");
  for (const field of ["id", "action_request_id", "status", "created_at"]) {
    if (typeof value[field] !== "string" || !value[field]) {
      throw new Error("The API returned an invalid approvals response.");
    }
  }
  if (!APPROVAL_STATUSES.has(value.status)) {
    throw new Error("The API returned an invalid approvals response.");
  }
  if (typeof value.effectively_expired !== "boolean") {
    throw new Error("The API returned an invalid approvals response.");
  }
  if (Object.prototype.hasOwnProperty.call(value, "agent_id") && value.agent_id != null && typeof value.agent_id !== "string") {
    throw new Error("The API returned an invalid approvals response.");
  }
  return {
    id: value.id,
    action_request_id: value.action_request_id,
    status: value.status,
    created_at: value.created_at,
    effectively_expired: value.effectively_expired,
    comment: typeof value.comment === "string" ? value.comment : "",
  };
}

export function validateApprovalList(value) {
  if (!Array.isArray(value)) throw new Error("The API returned an invalid approvals response.");
  return value.map(validateApproval);
}

export function isActionable(approval) {
  return approval?.status === "pending" && approval.effectively_expired === false;
}

export function actionMatchesApproval(approval, action) {
  if (!approval || !action || typeof action !== "object" || Array.isArray(action)) return false;
  if (typeof action.id !== "string" || action.id !== approval.action_request_id) return false;
  return typeof action.agent_id === "string" && action.agent_id.length > 0;
}

const AGENT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function decisionSubmissionAllowed({ approval, action, identityVerified = false, busy = false }) {
  return busy !== true && isActionable(approval) && actionMatchesApproval(approval, action) && identityVerified === true;
}

function agentRecord(value, requestedId) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  if (value instanceof Map) {
    const name = value.get(requestedId);
    return typeof name === "string" && name.trim() ? { id: requestedId, name: name.trim() } : null;
  }
  if (typeof value.id !== "string" || value.id !== requestedId) return null;
  if (typeof value.name !== "string" || !value.name.trim() || value.name.trim().length > 120) return null;
  return { id: value.id, name: value.name.trim() };
}

export function approvalPresentation(approval, action, agentNames) {
  const verified = actionMatchesApproval(approval, action);
  const agentId = verified ? action.agent_id : "";
  const record = agentId ? agentRecord(agentNames, agentId) : null;
  const identityVerified = Boolean(
    record &&
    agentId &&
    record.id === agentId &&
    agentId !== approval.action_request_id &&
    record.name !== approval.action_request_id,
  );
  return {
    agentId: identityVerified ? agentId : "",
    agentName: identityVerified ? record.name : "",
    identityVerified,
    actionable: decisionSubmissionAllowed({ approval, action, identityVerified, busy: false }),
    expired: approval.effectively_expired === true,
    approvalStatus: approval.status,
    decision: verified && typeof action.decision === "string" ? action.decision : null,
    executionStatus: verified && typeof action.execution_status === "string" ? action.execution_status : null,
    detailFailed: !verified,
  };
}

function requestedAgentId(approval) {
  if (!actionMatchesApproval(approval, approval?.action)) return "";
  const agentId = approval.action.agent_id;
  if (!AGENT_ID.test(agentId) || agentId === approval.action_request_id) return "";
  return agentId;
}

export async function resolveApprovalIdentities({ rows, known = new Map(), fetchAgent }) {
  const verified = new Map();
  for (const [id, record] of known) {
    const safe = agentRecord(record, id);
    if (safe && safe.id !== id) continue;
    if (safe) verified.set(id, safe);
  }
  const missing = [];
  for (const row of rows) {
    const agentId = requestedAgentId(row);
    if (!agentId || verified.has(agentId) || missing.includes(agentId)) continue;
    missing.push(agentId);
  }
  await Promise.all(missing.map(async (agentId) => {
    try {
      const safe = agentRecord(await fetchAgent(agentId), agentId);
      verified.set(agentId, safe);
    } catch {
      verified.set(agentId, null);
    }
  }));
  return rows.map((row) => {
    const agentId = requestedAgentId(row);
    const record = agentId ? verified.get(agentId) : null;
    const view = approvalPresentation(row, row?.action, record || null);
    return {
      ...row,
      verifiedAgent: view.identityVerified ? { id: view.agentId, name: view.agentName } : null,
      ...view,
    };
  });
}
