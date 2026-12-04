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

export const PUBLIC_SECTIONS = [
  "product",
  "decisions",
  "architecture",
  "approval",
  "simulators",
  "evidence",
  "developers",
  "preview",
  "enter",
  "steps",
];

const PAGE_SET = new Set(APP_PAGES);
const SECTION_SET = new Set(PUBLIC_SECTIONS);

function uuidOrEmpty(value) {
  return UUID.test(value || "") ? value : "";
}

function sectionOrEmpty(value) {
  return SECTION_SET.has(value || "") ? value : "";
}

export function publicRouteSkipsSession(page) {
  return page === "home" || page === "login" || page === "register";
}

export function parseAppHash(hash = "") {
  const raw = String(hash || "").replace(/^#/, "");
  if (!raw || raw === "/") return { page: "home", agentId: "", actionId: "", section: "" };
  let url;
  try {
    const path = raw.startsWith("/") ? raw : `/${raw}`;
    url = new URL(path, "http://agentshield.local");
  } catch {
    return { page: "overview", agentId: "", actionId: "", section: "" };
  }
  const parts = url.pathname.split("/").filter(Boolean);
  const head = parts[0] || "";
  if (!head || head === "home") {
    return { page: "home", agentId: "", actionId: "", section: sectionOrEmpty(url.searchParams.get("section")) };
  }
  if (head === "login" || head === "register") return { page: head, agentId: "", actionId: "", section: "" };
  if (head === "activity") return { page: "audit", agentId: "", actionId: "", section: "" };
  if (!PAGE_SET.has(head)) return { page: "overview", agentId: "", actionId: "", section: "" };
  const id = uuidOrEmpty(parts[1] || "");
  const agentId = uuidOrEmpty(url.searchParams.get("agent") || "");
  if (head === "agents") return { page: id ? "agent-detail" : "agents", agentId: id, actionId: "", section: "" };
  if (head === "actions") return { page: id ? "action-detail" : "actions", agentId, actionId: id, section: "" };
  return { page: head, agentId, actionId: "", section: "" };
}

export function formatAppHash(route) {
  if (route.page === "home") {
    const section = sectionOrEmpty(route.section);
    return section ? `#/home?section=${section}` : "#/home";
  }
  if (route.page === "login") return "#/login";
  if (route.page === "register") return "#/register";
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

export function otherAuthPage(page) {
  return page === "register" ? "login" : "register";
}

export function mobileMenuOpenAfterNavigation() {
  return false;
}

export function mobileMenuOpenAfterToggle(open) {
  return !open;
}
