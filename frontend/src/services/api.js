const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const baseUrl = configuredBaseUrl.replace(/\/+$/, "");
let csrfTokenInMemory = "";

export class ApiError extends Error {
  constructor(message, status = 0, retryAfter = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

function readCsrfCookie() {
  const entry = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("agentshield_csrf="));

  if (!entry) return "";
  return decodeURIComponent(entry.slice("agentshield_csrf=".length));
}

async function request(path, options = {}) {
  const { method = "GET", body, csrf = false } = options;
  const headers = new Headers();

  if (body !== undefined) headers.set("Content-Type", "application/json");
  if (csrf) {
    const token = csrfTokenInMemory || readCsrfCookie();
    if (!token) throw new ApiError("Your security token is missing. Sign in again.", 403);
    headers.set("X-CSRF-Token", token);
  }

  let response;
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      headers,
      credentials: "include",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(`Could not reach the AgentShield API at ${baseUrl}.`);
  }

  if (response.status === 204) return null;

  const contentType = response.headers.get("content-type") || "";
  let payload = null;
  if (contentType.includes("application/json")) {
    try {
      payload = await response.json();
    } catch {
      throw new ApiError("The API returned an unreadable response.", response.status);
    }
  }

  if (!response.ok) {
    const message =
      typeof payload?.detail === "string"
        ? payload.detail
        : `The API request failed with status ${response.status}.`;
    throw new ApiError(message, response.status, response.headers.get("Retry-After"));
  }

  return payload;
}

function withQuery(path, values) {
  const query = new URLSearchParams(values);
  return `${path}?${query.toString()}`;
}

export const api = {
  get baseUrl() {
    return baseUrl;
  },
  dashboard: () => request("/dashboard"),
  login: async (credentials) => {
    const session = await request("/auth/login", { method: "POST", body: credentials });
    csrfTokenInMemory = session.csrf_token || "";
    return session;
  },
  register: async (details) => {
    const session = await request("/auth/register", { method: "POST", body: details });
    csrfTokenInMemory = session.csrf_token || "";
    return session;
  },
  logout: async () => {
    await request("/auth/logout", { method: "POST", csrf: true });
    csrfTokenInMemory = "";
  },
  agents: () => request("/agents"),
  agent: (agentId) => request(`/agents/${encodeURIComponent(agentId)}`),
  createAgent: (details) => request("/agents", { method: "POST", body: details, csrf: true }),
  updateAgent: (agentId, details) =>
    request(`/agents/${encodeURIComponent(agentId)}`, {
      method: "PATCH",
      body: details,
      csrf: true,
    }),
  policies: (agentId) => request(`/policies/${encodeURIComponent(agentId)}`),
  createPolicy: (details) => request("/policies", { method: "POST", body: details, csrf: true }),
  updatePolicy: (policyId, details) =>
    request(`/policies/${encodeURIComponent(policyId)}`, {
      method: "PATCH",
      body: details,
      csrf: true,
    }),
  deletePolicy: (policyId) =>
    request(`/policies/${encodeURIComponent(policyId)}`, { method: "DELETE", csrf: true }),
  approvals: (status = "pending", limit = 50) =>
    request(withQuery("/approvals", { status, limit: String(limit), offset: "0" })),
  action: (actionId) => request(`/actions/${encodeURIComponent(actionId)}`),
  agentActions: (agentId) =>
    request(`/actions/agent/${encodeURIComponent(agentId)}?limit=10&offset=0`),
  decideApproval: (approvalId, details) =>
    request(`/approvals/${encodeURIComponent(approvalId)}/decision`, {
      method: "POST",
      body: details,
      csrf: true,
    }),
  auditLogs: (limit = 50, offset = 0, filters = {}) =>
    request(
      withQuery("/audit-logs", {
        limit: String(limit),
        offset: String(offset),
        ...Object.fromEntries(
          Object.entries(filters).filter(([, value]) => value !== undefined && value !== ""),
        ),
      }),
    ),
};
