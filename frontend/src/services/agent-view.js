export function agentCountLabel(total) {
  if (!Number.isFinite(total)) return "— agents connected";
  return `${total} ${total === 1 ? "agent" : "agents"} connected`;
}

export function beginPolicyPreview(identity) {
  return { identity, status: "loading", pages: null };
}

export function settlePolicyPreview(current, update) {
  if (!update || update.active !== true) return current;
  if (!current || current.identity !== update.identity) return current;
  if (update.error) return { identity: update.identity, status: "failed", pages: null };
  if (!(update.pages instanceof Map)) return current;
  return { identity: update.identity, status: "ready", pages: update.pages };
}

export function presentPolicyPreview(view, agentId, requestedIdentity) {
  if (!view || view.identity !== requestedIdentity || view.status === "loading") {
    return { status: "loading" };
  }
  if (view.status === "failed") return { status: "failed" };
  if (view.status !== "ready" || !(view.pages instanceof Map)) return { status: "loading" };
  const page = view.pages.get(agentId);
  const items = Array.isArray(page?.items) ? page.items : [];
  if (items.length === 0) return { status: "empty", items: [] };
  const reported = page.page && Number.isFinite(page.page.total) ? page.page.total : items.length;
  return { status: "ready", items: items.slice(0, 3), total: reported };
}

export function agentRuleSummary(description, preview) {
  if (typeof description === "string" && description.trim()) return description;
  if (preview?.status === "ready") {
    const count = preview.items.length;
    return `${count} ${count === 1 ? "rule" : "rules"} configured`;
  }
  if (preview?.status === "empty") return "No rules configured";
  if (preview?.status === "failed") return "Rules unavailable";
  return "Loading rules";
}
