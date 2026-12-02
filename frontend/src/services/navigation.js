const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const APP_PAGES = [
  "overview",
  "agents",
  "policies",
  "approvals",
  "actions",
  "audit",
  "evaluation",
  "developers",
  "settings",
];

const PAGE_SET = new Set(APP_PAGES);

function uuidOrEmpty(value) {
  return UUID.test(value || "") ? value : "";
}

export function parseAppHash(hash = "") {
  const raw = String(hash || "").replace(/^#/, "");
  const path = raw.startsWith("/") ? raw : `/${raw}`;
  let url;
  try {
    url = new URL(path, "http://agentshield.local");
  } catch {
    return { page: "overview", agentId: "", actionId: "" };
  }
  const parts = url.pathname.split("/").filter(Boolean);
  const head = parts[0] || "overview";
  if (head === "activity") return { page: "audit", agentId: "", actionId: "" };
  if (!PAGE_SET.has(head)) return { page: "overview", agentId: "", actionId: "" };
  const id = uuidOrEmpty(parts[1] || "");
  const agentId = uuidOrEmpty(url.searchParams.get("agent") || "");
  if (head === "agents") return { page: id ? "agent-detail" : "agents", agentId: id, actionId: "" };
  if (head === "actions") return { page: id ? "action-detail" : "actions", agentId, actionId: id };
  return { page: head, agentId, actionId: "" };
}

export function formatAppHash(route) {
  if (route.page === "agent-detail" && route.agentId) return `#/agents/${route.agentId}`;
  if (route.page === "action-detail" && route.actionId) return `#/actions/${route.actionId}`;
  if ((route.page === "policies" || route.page === "actions") && route.agentId) {
    return `#/${route.page}?agent=${encodeURIComponent(route.agentId)}`;
  }
  const page = route.page === "agent-detail" ? "agents" : route.page === "action-detail" ? "actions" : route.page;
  return `#/${PAGE_SET.has(page) ? page : "overview"}`;
}

export function navPage(page) {
  if (page === "agent-detail") return "agents";
  if (page === "action-detail") return "actions";
  return page;
}
