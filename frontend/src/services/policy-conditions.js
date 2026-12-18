/** Client-side checks for the policy form. The backend remains the authority. */

export const MAX_CONDITIONS = 8;
export const MAX_MEMBERS = 16;
export const MAX_POLICIES = 100;

export const POLICY_REASON_LABELS = {
  legacy_match: "Legacy policy matched.",
  conditional_match: "Conditional policy matched.",
  restrictive_precedence: "Restrictive policy took precedence.",
  argument_rejected: "Request arguments rejected.",
  invalid_policy: "Invalid policy definition.",
  no_match: "No applicable authorization policy.",
};

const INTEGER_OPERATORS = ["eq", "ne", "lt", "lte", "gt", "gte"];
const MEMBER_OPERATORS = ["eq", "ne", "in", "not_in"];

export const TOOL_CONTRACTS = {
  payments: {
    label: "Payments",
    action: "charge",
    actionLabel: "Charge",
    fields: {
      amount: {
        label: "Amount",
        kind: "integer",
        operators: INTEGER_OPERATORS,
        hint: "Simulated integer units from 1 to 1000000. This is not a dollar amount or a minor currency unit.",
      },
      currency: {
        label: "Currency code",
        kind: "currency",
        operators: MEMBER_OPERATORS,
        hint: "Three uppercase letters, compared exactly.",
      },
      recipient: {
        label: "Recipient label",
        kind: "recipient",
        operators: MEMBER_OPERATORS,
        hint: "Simulated application label, 1 to 64 letters, digits, period, underscore, or hyphen. Comparison keeps case. This is not a verified bank beneficiary.",
      },
    },
  },
  email: {
    label: "Email",
    action: "send",
    actionLabel: "Send",
    fields: {
      to: {
        label: "Recipient address",
        kind: "email",
        operators: [...MEMBER_OPERATORS, "email_domain"],
        hint: "Exact address comparison keeps the local-part case. Domain matching is separate and compares ASCII domain labels.",
      },
    },
  },
  files: {
    label: "Files",
    action: "delete",
    actionLabel: "Delete",
    fields: {
      path: {
        label: "Path",
        kind: "path",
        operators: [...MEMBER_OPERATORS, "path_prefix"],
        hint: "A simulated relative path. Prefix matching is lexical. It is not a filesystem sandbox.",
      },
    },
  },
  database: {
    label: "Database",
    action: "read",
    actionLabel: "Read",
    fields: {
      table: {
        label: "Table",
        kind: "table",
        operators: MEMBER_OPERATORS,
        hint: "Only customers or orders. This does not run SQL.",
      },
      limit: {
        label: "Row limit",
        kind: "integer",
        operators: INTEGER_OPERATORS,
        hint: "Simulated integer. The tool accepts 1 to 5.",
      },
    },
  },
};

const OPERATOR_LABELS = {
  eq: "equals",
  ne: "does not equal",
  in: "is one of",
  not_in: "is not one of",
  lt: "is less than",
  lte: "is at most",
  gt: "is greater than",
  gte: "is at least",
  email_domain: "domain is",
  path_prefix: "path prefix",
};

export function operatorLabel(operator) {
  return OPERATOR_LABELS[operator] || operator;
}

export function contractFor(tool) {
  return TOOL_CONTRACTS[tool] || null;
}

export function emptyCondition(tool) {
  const contract = contractFor(tool);
  const field = contract ? Object.keys(contract.fields)[0] : "";
  const operator = field ? contract.fields[field].operators[0] : "eq";
  return { field, operator, value: blankValue(contract?.fields[field], operator) };
}

function blankValue(field, operator) {
  if (!field) return "";
  if (operator === "in" || operator === "not_in") return [""];
  if (operator === "email_domain") return { domain: "", include_subdomains: false };
  if (field.kind === "table") return "customers";
  return "";
}

export function conditionFromStored(item) {
  if (!item || typeof item !== "object") return { field: "", operator: "eq", value: "" };
  return {
    field: item.field || "",
    operator: item.operator || "eq",
    value: item.value === undefined ? "" : structuredClone(item.value),
  };
}

export function summarizeCondition(condition) {
  if (!condition?.field || !condition.operator) return "Incomplete condition";
  const value = formatValue(condition.value, condition.operator);
  return `${condition.field} ${operatorLabel(condition.operator)} ${value}`;
}

function formatValue(value, operator) {
  if (operator === "email_domain" && value && typeof value === "object") {
    return `${value.domain || "…"}${value.include_subdomains ? " including subdomains" : ""}`;
  }
  if (Array.isArray(value)) return value.filter(Boolean).join(", ") || "…";
  if (value === "" || value == null) return "…";
  return String(value);
}

export function summarizePolicy(policy) {
  const version = Number(policy?.semantics_version) === 2 ? 2 : 1;
  const conditions = Array.isArray(policy?.conditions) ? policy.conditions : [];
  if (version === 1 || conditions.length === 0) {
    return version === 2 ? "Unconditional argument-aware rule" : "Legacy tool and action rule";
  }
  return conditions.map(summarizeCondition).join("; ");
}

export function legacyAllowOverlap(policies, tool, action) {
  return (policies || []).filter((policy) => {
    if (!policy || policy.enabled === false || policy.effect !== "ALLOW") return false;
    if (Number(policy.semantics_version) === 2) return false;
    return fieldOverlaps(policy.tool, tool) && fieldOverlaps(policy.action, action);
  });
}

function fieldOverlaps(stored, requested) {
  const left = normalizeName(stored);
  const right = normalizeName(requested);
  if (!left || !right) return true;
  return left === right;
}

function normalizeName(value) {
  if (value == null) return "";
  const text = String(value).trim().toLowerCase();
  if (!text || text === "*" || text === "any") return "";
  return text;
}

export function validateConditionalPolicy(input) {
  const errors = [];
  const contract = contractFor(input.tool);
  if (!contract) errors.push("Choose a supported tool for an argument-aware policy.");
  if (contract && input.action !== contract.action) errors.push(`The action for ${input.tool} is ${contract.action}.`);
  const conditions = Array.isArray(input.conditions) ? input.conditions : [];
  if (conditions.length > MAX_CONDITIONS) errors.push("A policy has at most 8 conditions.");
  const normalized = [];
  conditions.forEach((condition, index) => {
    const result = normalizeCondition(contract, condition, index);
    errors.push(...result.errors);
    if (result.value) normalized.push(result.value);
  });
  if (input.effect === "ALLOW" && conditions.length === 0 && !input.confirmUnconditional) {
    errors.push("Confirm the unconditional allow before saving. Empty conditions match every request for this tool and action.");
  }
  return { ok: errors.length === 0, errors, conditions: errors.length ? [] : normalized };
}

function normalizeCondition(contract, condition, index) {
  const label = `Condition ${index + 1}`;
  if (!contract) return { errors: [`${label} needs a supported tool.`] };
  const field = contract.fields[condition?.field];
  if (!field) return { errors: [`${label} uses a field this tool does not support.`] };
  if (!field.operators.includes(condition.operator)) {
    return { errors: [`${label} uses an operator that field does not support.`] };
  }
  if (condition.operator === "in" || condition.operator === "not_in") {
    const members = Array.isArray(condition.value) ? condition.value : [];
    if (!members.length || members.length > MAX_MEMBERS) {
      return { errors: [`${label} needs 1 to 16 values.`] };
    }
    const values = [];
    const errors = [];
    members.forEach((member) => {
      const parsed = parseScalar(field, member, label);
      if (parsed.error) errors.push(parsed.error);
      else values.push(parsed.value);
    });
    if (new Set(values.map(String)).size !== values.length) errors.push(`${label} repeats a value.`);
    return errors.length ? { errors } : { errors: [], value: { field: condition.field, operator: condition.operator, value: values } };
  }
  if (condition.operator === "email_domain") {
    const domain = String(condition.value?.domain || "").trim().toLowerCase();
    if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(domain) || domain.includes("..")) {
      return { errors: [`${label} needs an ASCII domain such as example.com.`] };
    }
    return {
      errors: [],
      value: {
        field: "to",
        operator: "email_domain",
        value: { domain, include_subdomains: condition.value?.include_subdomains === true },
      },
    };
  }
  const parsed = parseScalar(field, condition.value, label);
  if (parsed.error) return { errors: [parsed.error] };
  return { errors: [], value: { field: condition.field, operator: condition.operator, value: parsed.value } };
}

function parseScalar(field, value, label) {
  if (field.kind === "integer") {
    if (typeof value === "boolean" || value === "" || value == null) return { error: `${label} needs a whole number.` };
    const number = Number(value);
    if (!Number.isInteger(number)) return { error: `${label} needs a whole number.` };
    return { value: number };
  }
  const text = typeof value === "string" ? value : "";
  if (field.kind === "currency") {
    if (!/^[A-Z]{3}$/.test(text)) return { error: `${label} needs three uppercase letters.` };
    return { value: text };
  }
  if (field.kind === "recipient") {
    if (!/^[A-Za-z0-9._-]{1,64}$/.test(text)) return { error: `${label} needs a simulated recipient label.` };
    return { value: text };
  }
  if (field.kind === "email") {
    if (!/^[^@\s]+@[^@\s]+$/.test(text)) return { error: `${label} needs one email address.` };
    return { value: text };
  }
  if (field.kind === "path") {
    if (!text || text.includes("\\") || text.includes("%") || text.startsWith("/") || text.split("/").includes("..")) {
      return { error: `${label} needs a canonical relative path.` };
    }
    return { value: text };
  }
  if (field.kind === "table") {
    if (text !== "customers" && text !== "orders") return { error: `${label} must be customers or orders.` };
    return { value: text };
  }
  return { error: `${label} is not supported.` };
}

export function policyReasonLabel(code) {
  if (code == null || code === "") return "Historical record. No authorization reason code was stored.";
  return POLICY_REASON_LABELS[code] || "Unrecognized authorization reason code.";
}
