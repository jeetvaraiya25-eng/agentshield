import { BROWSER_TIMEOUT_MS } from "../../server/timeouts.mjs";
import { isUncertainStatus, messageFromPayload, transportErrorFields } from "./errors.js";

const baseUrl = "/api";
let csrfTokenInMemory = "";
const readsInFlight = new Map();
const agentListCache = { at: 0, value: null, generation: 0 };
const AGENT_LIST_TTL_MS = 15000;
let sessionGeneration = 0;

export function clearSessionReads() {
  sessionGeneration += 1;
  readsInFlight.clear();
  agentListCache.at = 0;
  agentListCache.value = null;
  agentListCache.generation = sessionGeneration;
}

function shareBrowserRead(key, generation, start) {
  const existing = readsInFlight.get(key);
  if (existing && existing.generation === generation) return existing.promise;
  const promise = Promise.resolve().then(start);
  readsInFlight.set(key, { generation, promise });
  const finish = () => {
    const current = readsInFlight.get(key);
    if (current && current.promise === promise) readsInFlight.delete(key);
  };
  promise.then(finish, finish);
  return promise;
}

export class ApiError extends Error {
  constructor(message, status = 0, options = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = options.retryAfter ?? null;
    this.uncertain = options.uncertain === true;
    this.waking = options.waking === true;
  }
}

export function readCsrfCookie(cookie = globalThis.document?.cookie || "") {
  const entry = cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("agentshield_csrf="));
  if (!entry) return "";
  return decodeURIComponent(entry.slice("agentshield_csrf=".length));
}

export function rememberCsrf(token) {
  csrfTokenInMemory = typeof token === "string" ? token : "";
}

export function currentCsrf() {
  return csrfTokenInMemory || readCsrfCookie();
}

export function clearCsrf() {
  csrfTokenInMemory = "";
}

export async function sendRequest(path, options = {}, dependencies = {}) {
  const method = options.method || "GET";
  const mutating = method === "POST" || method === "PATCH" || method === "DELETE";
  const browserRead = !mutating && !dependencies.fetchImpl;
  const generation = sessionGeneration;
  if (
    browserRead &&
    path === "/agents?limit=20" &&
    agentListCache.value &&
    agentListCache.generation === generation &&
    Date.now() - agentListCache.at < AGENT_LIST_TTL_MS
  ) {
    return agentListCache.value;
  }
  if (!browserRead) return sendRequestOnce(path, options, dependencies, method, mutating, generation);
  return shareBrowserRead(`${method} ${path}`, generation, () => sendRequestOnce(path, options, dependencies, method, mutating, generation));
}

async function sendRequestOnce(path, options, dependencies, method, mutating, generation) {
  if (mutating && dependencies.skipWarmup !== true) {
    try {
      await sendRequest("/health", { method: "GET" }, { ...dependencies, skipWarmup: true });
    } catch {
      throw new ApiError(
        "The service may be waking up. Nothing was submitted. Wait a moment and try again.",
        503,
        { waking: true, uncertain: false },
      );
    }
  }
  const fetchImpl = dependencies.fetchImpl || fetch;
  const headers = new Headers();
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (options.csrf) {
    const token = dependencies.csrfToken || currentCsrf();
    if (!token) throw new ApiError("Your security token is missing. Sign in again.", 403);
    headers.set("X-CSRF-Token", token);
  }
  let response;
  try {
    response = await fetchImpl(`${dependencies.baseUrl || baseUrl}${path}`, {
      method,
      headers,
      credentials: "include",
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(dependencies.timeoutMs || BROWSER_TIMEOUT_MS),
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch (error) {
    const failure = transportErrorFields(error, mutating);
    throw new ApiError(failure.message, 0, { uncertain: failure.uncertain, waking: failure.waking });
  }
  if (response.status === 204) return null;
  if (response.status >= 300 && response.status < 400) {
    throw new ApiError("The API redirect was not followed. The outcome is uncertain.", response.status, { uncertain: true });
  }
  const contentType = response.headers.get("content-type") || "";
  let payload = null;
  if (contentType.includes("application/json")) {
    try {
      payload = await response.json();
    } catch {
      throw new ApiError("The API returned an unreadable response.", response.status, {
        uncertain: isUncertainStatus(response.status),
      });
    }
  }
  if (!response.ok) {
    throw new ApiError(messageFromPayload(payload, response.status, { mutating }), response.status, {
      retryAfter: response.headers.get("Retry-After"),
      uncertain: mutating && isUncertainStatus(response.status),
      waking: false,
    });
  }
  if (dependencies.capturePage) {
    const items = Array.isArray(payload) ? payload : Array.isArray(payload?.items) ? payload.items : [];
    const page = { items, page: readPageHeaders(response.headers, payload), data: payload };
    if (!dependencies.fetchImpl && path === "/agents?limit=20" && generation === sessionGeneration) {
      agentListCache.value = page;
      agentListCache.at = Date.now();
      agentListCache.generation = generation;
    }
    return page;
  }
  return payload;
}

function headerNumber(headers, name) {
  const value = headers.get(name);
  if (value === null || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function readPageHeaders(headers, payload = null) {
  const bodyTotal = payload && typeof payload === "object" && !Array.isArray(payload) && Number.isFinite(payload.total)
    ? payload.total
    : null;
  return {
    total: bodyTotal ?? headerNumber(headers, "x-total-count"),
    limit: headerNumber(headers, "x-limit"),
    offset: headerNumber(headers, "x-offset"),
    nextCursor: headers.get("x-next-cursor") || null,
  };
}

export function listQuery(filters = {}, page = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    const values = Array.isArray(value) ? value : [value];
    for (const item of values) {
      if (item !== undefined && item !== null && item !== "") params.append(key, String(item));
    }
  }
  if (page.limit !== undefined && page.limit !== null) params.set("limit", String(page.limit));
  if (page.cursor) params.set("cursor", page.cursor);
  else if (page.offset) params.set("offset", String(page.offset));
  const text = params.toString();
  return text ? `?${text}` : "";
}

function withQuery(path, values) {
  const query = new URLSearchParams(values);
  return `${path}?${query.toString()}`;
}

async function request(path, options) {
  return sendRequest(path, options);
}

export const api = {
  get baseUrl() {
    return baseUrl;
  },
  dashboard: () => request("/dashboard"),
  ensureClient: () => request("/auth/client", { method: "POST" }),
  login: async (credentials) => {
    clearSessionReads();
    const session = await request("/auth/login", { method: "POST", body: credentials });
    rememberCsrf(session?.csrf_token || "");
    return session;
  },
  register: async (details) => {
    clearSessionReads();
    const session = await request("/auth/register", { method: "POST", body: details });
    rememberCsrf(session?.csrf_token || "");
    return session;
  },
  logout: async () => {
    clearSessionReads();
    await request("/auth/logout", { method: "POST", csrf: true });
    clearCsrf();
  },
  agents: () => request("/agents"),
  agent: (agentId) => request(`/agents/${encodeURIComponent(agentId)}`),
  createAgent: async (details) => {
    const created = await request("/agents", { method: "POST", body: details, csrf: true });
    clearSessionReads();
    return created;
  },
  updateAgent: async (agentId, details) => {
    const updated = await request(`/agents/${encodeURIComponent(agentId)}`, { method: "PATCH", body: details, csrf: true });
    clearSessionReads();
    return updated;
  },
  policies: (agentId) => request(`/policies/${encodeURIComponent(agentId)}`),
  createPolicy: (details) => request("/policies", { method: "POST", body: details, csrf: true }),
  updatePolicy: (policyId, details) =>
    request(`/policies/${encodeURIComponent(policyId)}`, { method: "PATCH", body: details, csrf: true }),
  deletePolicy: (policyId, expectedRevision) => {
    const revision = Number.isInteger(expectedRevision) ? `?expected_revision=${expectedRevision}` : "";
    return request(`/policies/${encodeURIComponent(policyId)}${revision}`, { method: "DELETE", csrf: true });
  },
  approvals: (status = "pending", limit = 50) =>
    request(withQuery("/approvals", { status, limit: String(limit), offset: "0" })),
  action: (actionId) => request(`/actions/${encodeURIComponent(actionId)}`),
  agentActions: (agentId) => request(`/actions/agent/${encodeURIComponent(agentId)}?limit=10&offset=0`),
  decideApproval: (approvalId, details) =>
    request(`/approvals/${encodeURIComponent(approvalId)}/decision`, { method: "POST", body: details, csrf: true }),
  auditLogs: (limit = 50, offset = 0, filters = {}) =>
    request(
      withQuery("/audit-logs", {
        limit: String(limit),
        offset: String(offset),
        ...Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== undefined && value !== "")),
      }),
    ),
  listAgents: (page = {}, dependencies = {}) => paged("/agents", {}, page, dependencies),
  listCredentials: (agentId, page = {}, dependencies = {}) =>
    paged(`/agents/${encodeURIComponent(agentId)}/credentials`, {}, page, dependencies),
  createCredential: (agentId, dependencies = {}) =>
    sendRequest(`/agents/${encodeURIComponent(agentId)}/credentials`, { method: "POST", csrf: true }, dependencies),
  revokeCredential: (agentId, credentialId, dependencies = {}) =>
    sendRequest(
      `/agents/${encodeURIComponent(agentId)}/credentials/${encodeURIComponent(credentialId)}/revoke`,
      { method: "POST", csrf: true },
      dependencies,
    ),
  listPolicies: (agentId, page = {}, dependencies = {}) =>
    paged(`/policies/${encodeURIComponent(agentId)}`, {}, page, dependencies),
  listApprovals: (filters = {}, page = {}, dependencies = {}) =>
    paged("/approvals", filters, page, dependencies),
  listActions: (agentId, page = {}, dependencies = {}) =>
    paged(`/actions/agent/${encodeURIComponent(agentId)}`, {}, page, dependencies),
  explainAction: (actionId, dependencies = {}) =>
    sendRequest(`/actions/${encodeURIComponent(actionId)}/explain`, { method: "POST", csrf: true }, dependencies),
  listAudit: (filters = {}, page = {}, dependencies = {}) =>
    paged("/audit-logs", filters, page, dependencies),
};

function paged(path, filters, page, dependencies) {
  return sendRequest(`${path}${listQuery(filters, page)}`, {}, { ...dependencies, capturePage: true });
}
