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

export function decisionSubmissionAllowed({ approval, action, busy = false }) {
  return busy !== true && isActionable(approval) && actionMatchesApproval(approval, action);
}

export function approvalPresentation(approval, action, agentNames) {
  const verified = actionMatchesApproval(approval, action);
  const agentId = verified ? action.agent_id : "";
  const agentName = agentId ? agentNames.get(agentId) : "";
  return {
    agentId,
    agentName: agentName || "",
    actionable: decisionSubmissionAllowed({ approval, action, busy: false }),
    expired: approval.effectively_expired === true,
    approvalStatus: approval.status,
    decision: verified && typeof action.decision === "string" ? action.decision : null,
    executionStatus: verified && typeof action.execution_status === "string" ? action.execution_status : null,
    detailFailed: !verified,
  };
}
