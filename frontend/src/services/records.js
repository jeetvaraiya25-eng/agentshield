const DECISIONS = new Set(["ALLOW", "BLOCK", "REQUIRE_APPROVAL"]);
const ACTION_STATUSES = new Set(["allowed", "blocked", "pending_approval", "approved", "rejected"]);
const APPROVAL_STATUSES = new Set(["pending", "approved", "rejected"]);
const EXECUTION_STATUSES = new Set(["not_started", "executing", "succeeded", "failed", "prevented", "unknown"]);

const ARGUMENT_LABELS = {
  amount: "Simulated amount",
  currency: "Currency code",
  recipient: "Recipient label",
  to: "Email recipient",
  subject: "Subject",
  body: "Body",
  path: "Simulated path",
  table: "Table",
  limit: "Row limit",
};

export function argumentRows(values) {
  if (!values || typeof values !== "object" || Array.isArray(values)) return [];
  return Object.entries(values).map(([key, value]) => ({
    key,
    label: ARGUMENT_LABELS[key] || key,
    value: value == null || value === "" ? "Not stored" : String(value),
  }));
}

export function humanize(value) {
  if (!value) return "";
  return String(value)
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function known(value, allowed) {
  return typeof value === "string" && allowed.has(value) ? value : "unrecognized";
}

export function executionCopy(status) {
  const value = known(status, EXECUTION_STATUSES);
  const copy = {
    not_started: "Not started. The simulator has not run.",
    executing: "Executing. A claim is stored and the outcome is not finished.",
    succeeded: "Succeeded. The backend stored a simulated result.",
    failed: "Failed. The simulator reported a failure.",
    prevented: "Prevented. The backend stopped execution before the simulator ran.",
    unknown: "Unknown. The stored outcome is uncertain. Inspect this record before deciding what to do next.",
    unrecognized: "Unrecognized stored execution status.",
  };
  return copy[value];
}

export function actionStateView(action) {
  return {
    decision: known(action?.decision, DECISIONS),
    lifecycle: known(action?.status, ACTION_STATUSES),
    approval: action?.approval_status == null ? "none" : known(action.approval_status, APPROVAL_STATUSES),
    execution: known(action?.execution_status, EXECUTION_STATUSES),
    approvalExpired: action?.approval_effectively_expired === true,
  };
}

export function safeJson(value) {
  try {
    return JSON.stringify(value ?? null, null, 2);
  } catch {
    return "The stored value could not be displayed.";
  }
}

function shortId(value) {
  return value ? String(value).slice(0, 8) : "—";
}

export function recentDecisionView(summary) {
  if (Array.isArray(summary?.recent_actions)) {
    return {
      title: "Recent decisions",
      note: "Each row is one stored action and its current execution state.",
      rows: summary.recent_actions.slice(0, 8).map((item) => ({
        id: item.id,
        agentLabel: item.agent_name || `Agent ${shortId(item.agent_id)}`,
        operation: `${item.tool}/${item.action}`,
        decision: item.decision,
        execution: item.execution_status,
      })),
    };
  }
  return {
    title: "Recent audit events",
    note: "Each row is one recorded event. It is not the action's current state.",
    rows: (summary?.recent_activity || []).slice(0, 8).map((item) => ({
      id: item.id,
      agentId: item.agent_id,
      operation: `${item.tool}/${item.action}`,
      decision: item.decision,
      execution: item.execution_status,
    })),
  };
}

export function explanationSourceLabel(source) {
  if (source === "gemini") {
    return "Gemini-assisted. The statement words are the server's fixed sentence. Gemini did not authorize or execute the action.";
  }
  if (source === "deterministic_fallback") {
    return "Deterministic fallback. This explanation was not produced by Gemini.";
  }
  return "Unrecognized explanation source.";
}
