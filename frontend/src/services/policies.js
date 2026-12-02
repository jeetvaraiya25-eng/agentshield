export const POLICY_EFFECTS = ["ALLOW", "BLOCK", "REQUIRE_APPROVAL"];

export const POLICY_EVALUATION_TEXT =
  "Lower numerical priority wins. Equal priorities choose BLOCK before REQUIRE_APPROVAL, and REQUIRE_APPROVAL before ALLOW. The policy id is the final tie-break. A disabled policy does not match. A blank tool or action, or the text * or any, matches every value, ignoring case. If no enabled policy matches, the result is BLOCK.";

const WILDCARDS = new Set(["", "*", "any"]);

export function isWildcard(value) {
  if (value == null) return true;
  return WILDCARDS.has(String(value).trim().toLowerCase());
}

export function policyFieldLabel(value) {
  return isWildcard(value) ? "any" : String(value);
}

function textLimit(value, max, label, errors) {
  const text = typeof value === "string" ? value : "";
  if (text.length > max) errors.push(`${label} must be ${max} characters or fewer.`);
  return text;
}

export function validatePolicyCreate(input) {
  const errors = [];
  const name = textLimit(input.name, 120, "Name", errors).trim();
  if (!name) errors.push("Name is required.");
  const description = textLimit(input.description || "", 2048, "Description", errors);
  const tool = optionalPattern(input.tool, errors);
  const action = optionalPattern(input.action, errors);
  const effect = effectValue(input.effect, errors);
  const priority = priorityValue(input.priority, errors);
  const enabled = input.enabled !== false;
  return {
    ok: errors.length === 0,
    errors,
    body: errors.length
      ? null
      : {
          agent_id: input.agentId,
          name,
          description,
          tool,
          action,
          effect,
          priority,
          enabled,
        },
  };
}

export function validatePolicyUpdate(input) {
  const errors = [];
  const tool = optionalPattern(input.tool, errors);
  const action = optionalPattern(input.action, errors);
  const effect = effectValue(input.effect, errors);
  const priority = priorityValue(input.priority, errors);
  if (typeof input.enabled !== "boolean") errors.push("Enabled must be true or false.");
  return {
    ok: errors.length === 0,
    errors,
    body: errors.length ? null : { tool, action, effect, priority, enabled: input.enabled },
  };
}

function optionalPattern(value, errors) {
  const text = textLimit(value || "", 80, "Tool and action", errors).trim();
  return text ? text : null;
}

function effectValue(value, errors) {
  if (!POLICY_EFFECTS.includes(value)) {
    errors.push("Effect must be ALLOW, BLOCK, or REQUIRE_APPROVAL.");
    return null;
  }
  return value;
}

function priorityValue(value, errors) {
  if (typeof value === "boolean" || value === "" || value == null) {
    errors.push("Priority must be a whole number from 0 upward.");
    return null;
  }
  const number = Number(value);
  if (!Number.isInteger(number) || number < 0) {
    errors.push("Priority must be a whole number from 0 upward.");
    return null;
  }
  return number;
}
