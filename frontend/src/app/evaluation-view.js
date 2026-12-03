const SEARCH_FIELDS = [
  "id",
  "category",
  "classification",
  "status",
  "expected_decision",
  "observed_decision",
  "expected_execution",
  "observed_execution",
];

const DECISION_LABELS = {
  ALLOW: "Allow",
  BLOCK: "Block",
  REQUIRE_APPROVAL: "Require approval",
  MAYBE: "Maybe",
};

const EXECUTION_LABELS = {
  not_started: "Not started",
  prevented: "Prevented",
  succeeded: "Succeeded",
  executing: "Executing",
  unknown: "Unknown",
  failed: "Failed",
};

export function displayValue(value) {
  if (value == null || value === "") return "—";
  return String(value);
}

export function stateLabel(value) {
  if (value == null || value === "") return "—";
  if (Object.prototype.hasOwnProperty.call(DECISION_LABELS, value)) return DECISION_LABELS[value];
  if (Object.prototype.hasOwnProperty.call(EXECUTION_LABELS, value)) return EXECUTION_LABELS[value];
  return String(value);
}

export function shareLabel(part, total) {
  if (!(total > 0) || !Number.isFinite(part)) return "Percentage unavailable";
  return `${Math.round((part / total) * 1000) / 10}%`;
}

export function filterScenarios(scenarios, { query = "", classification = "", category = "" } = {}) {
  const needle = query.trim().toLowerCase();
  return scenarios.filter((row) => {
    if (classification && row.classification !== classification) return false;
    if (category && row.category !== category) return false;
    if (!needle) return true;
    return SEARCH_FIELDS.some((key) => displayValue(row[key]).toLowerCase().includes(needle) && row[key] != null && row[key] !== "");
  });
}

export function pageCount(total, pageSize) {
  const size = pageSize > 0 ? pageSize : 1;
  return Math.max(1, Math.ceil(total / size));
}

export function clampPage(page, total, pageSize) {
  const count = pageCount(total, pageSize);
  const current = Number.isInteger(page) && page > 0 ? page : 1;
  return Math.min(current, count);
}

export function paginate(rows, page, pageSize) {
  const safePage = clampPage(page, rows.length, pageSize);
  const start = (safePage - 1) * pageSize;
  return {
    page: safePage,
    pageCount: pageCount(rows.length, pageSize),
    rows: rows.slice(start, start + pageSize),
    start,
    end: Math.min(rows.length, start + pageSize),
    total: rows.length,
  };
}

export function metricPercent(metric) {
  if (!metric || !(metric.denominator > 0) || metric.percentage == null || Number.isNaN(metric.percentage)) return null;
  return metric.percentage;
}

export function catalogParts(catalog) {
  return [
    ["authorized", "Authorized", catalog.authorized],
    ["unauthorized", "Unauthorized", catalog.unauthorized],
    ["conditional", "Conditional", catalog.conditional],
    ["integrity", "Integrity", catalog.integrity],
  ];
}
