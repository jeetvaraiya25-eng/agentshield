export const THEME_MODES = [
  { id: "light", label: "Light", icon: "sun" },
  { id: "dark", label: "Dark", icon: "moon" },
  { id: "system", label: "System", icon: "system" },
];

export const NOTIFICATION_STORAGE_KEY = "agentshield-notifications";

export const NOTIFICATION_DEFAULTS = {
  permission: true,
  blocked: true,
  summary: false,
};

export const NOTIFICATION_PREFERENCES = [
  ["permission", "Approval requests", "Your preference for approval requests."],
  ["blocked", "Blocked actions", "Your preference for blocked actions."],
  ["summary", "Daily summary", "Your preference for a daily summary."],
];

export function accountPresentation(user) {
  const name = typeof user?.name === "string" ? user.name.trim() : "";
  const email = typeof user?.email === "string" ? user.email.trim() : "";
  const initials = name
    ? name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase()
    : "";
  return {
    title: name || "Signed in",
    detail: email || "This session is active.",
    initials,
    hasIdentity: Boolean(name || email),
  };
}

export function nextThemeMode(current, key) {
  const order = THEME_MODES.map((mode) => mode.id);
  const index = Math.max(0, order.indexOf(current));
  if (key === "ArrowRight" || key === "ArrowDown") return order[(index + 1) % order.length];
  if (key === "ArrowLeft" || key === "ArrowUp") return order[(index - 1 + order.length) % order.length];
  if (key === "Home") return order[0];
  if (key === "End") return order[order.length - 1];
  return null;
}
