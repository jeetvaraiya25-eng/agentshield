const STATUS_MESSAGES = {
  400: "The request was rejected.",
  401: "Your session has ended. Sign in again.",
  403: "This action was refused.",
  404: "The requested record was not found.",
  409: "This action conflicts with the current state.",
  413: "The request is too large.",
  415: "This request format is not supported.",
  422: "Some fields need to be corrected.",
  429: "Too many requests. Try again later.",
  502: "The service may be waking up. The outcome is uncertain.",
  503: "The service may be waking up. The outcome is uncertain.",
};

const UNCERTAIN_STATUSES = new Set([502, 503]);

export function isUncertainStatus(status) {
  return UNCERTAIN_STATUSES.has(status);
}

export function messageFromPayload(payload, status) {
  const fallback = STATUS_MESSAGES[status] || `The API request failed with status ${status}.`;
  const detail = payload && typeof payload === "object" ? payload.detail : undefined;
  if (typeof detail === "string") return safeText(detail) || fallback;
  if (Array.isArray(detail)) {
    const parts = detail.slice(0, 5).map(validationLine).filter(Boolean);
    return parts.join(" ") || fallback;
  }
  return fallback;
}

function validationLine(item) {
  if (!item || typeof item !== "object") return "";
  const message = safeText(item.msg) || "The value is invalid.";
  const location = Array.isArray(item.loc)
    ? item.loc.filter((part) => part !== "body" && (typeof part === "string" || typeof part === "number")).join(".")
    : "";
  return location ? `${location}: ${message}` : message;
}

function safeText(value) {
  if (typeof value !== "string") return "";
  const text = value.replace(/\s+/g, " ").trim();
  if (!text || text.length > 300) return "";
  if (/traceback|password|secret|token|cookie|postgres:\/\/|sqlite:|api_key/i.test(text)) return "";
  return text;
}
