import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  MAX_CONDITIONS,
  MAX_MEMBERS,
  TOOL_CONTRACTS,
  legacyAllowOverlap,
  policyReasonLabel,
  summarizePolicy,
  validateConditionalPolicy,
} from "../src/services/policy-conditions.js";

const policies = readFileSync(new URL("../src/app/policies.jsx", import.meta.url), "utf8");
const approvals = readFileSync(new URL("../src/app/approvals.jsx", import.meta.url), "utf8");
const actions = readFileSync(new URL("../src/app/actions.jsx", import.meta.url), "utf8");

test("argument-aware validation accepts each supported tool field", () => {
  const samples = [
    ["payments", "charge", "ALLOW", [{ field: "amount", operator: "lte", value: "100" }]],
    ["payments", "charge", "BLOCK", [{ field: "currency", operator: "in", value: ["USD", "EUR"] }]],
    ["payments", "charge", "BLOCK", [{ field: "recipient", operator: "eq", value: "Shop_1" }]],
    ["email", "send", "ALLOW", [{ field: "to", operator: "eq", value: "Person@example.com" }]],
    ["email", "send", "ALLOW", [{ field: "to", operator: "email_domain", value: { domain: "Example.com", include_subdomains: true } }]],
    ["files", "delete", "ALLOW", [{ field: "path", operator: "path_prefix", value: "reports" }]],
    ["database", "read", "ALLOW", [{ field: "table", operator: "eq", value: "customers" }, { field: "limit", operator: "lte", value: "2" }]],
  ];
  for (const [tool, action, effect, conditions] of samples) {
    const result = validateConditionalPolicy({ tool, action, effect, conditions, confirmUnconditional: false });
    assert.equal(result.ok, true, result.errors.join("; "));
  }
  const domain = validateConditionalPolicy({
    tool: "email",
    action: "send",
    effect: "ALLOW",
    conditions: [{ field: "to", operator: "email_domain", value: { domain: "Example.com", include_subdomains: false } }],
  });
  assert.equal(domain.conditions[0].value.domain, "example.com");
  assert.equal(domain.conditions[0].value.include_subdomains, false);
});

test("operators stay inside the tool contract and unsupported fields are rejected", () => {
  assert.deepEqual(TOOL_CONTRACTS.payments.fields.recipient.operators, ["eq", "ne", "in", "not_in"]);
  assert.equal(TOOL_CONTRACTS.payments.fields.amount.operators.includes("email_domain"), false);
  const wrong = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "BLOCK",
    conditions: [{ field: "path", operator: "eq", value: "reports" }],
  });
  assert.equal(wrong.ok, false);
  const operator = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "BLOCK",
    conditions: [{ field: "amount", operator: "path_prefix", value: "1" }],
  });
  assert.match(operator.errors.join(" "), /operator/);
});

test("condition count, membership, numbers, recipient, and path limits fail closed in the form", () => {
  const tooMany = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "BLOCK",
    conditions: Array.from({ length: MAX_CONDITIONS + 1 }, () => ({ field: "amount", operator: "eq", value: "1" })),
  });
  assert.match(tooMany.errors.join(" "), /8/);
  const members = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "BLOCK",
    conditions: [{ field: "recipient", operator: "in", value: Array.from({ length: MAX_MEMBERS + 1 }, (_, index) => `Shop_${index}`) }],
  });
  assert.match(members.errors.join(" "), /16/);
  const number = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "BLOCK",
    conditions: [{ field: "amount", operator: "gt", value: "1.5" }],
  });
  assert.match(number.errors.join(" "), /whole number/);
  const recipient = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "BLOCK",
    conditions: [{ field: "recipient", operator: "eq", value: "shop 1" }],
  });
  assert.match(recipient.errors.join(" "), /recipient/);
  const path = validateConditionalPolicy({
    tool: "files",
    action: "delete",
    effect: "BLOCK",
    conditions: [{ field: "path", operator: "eq", value: "/etc/passwd" }],
  });
  assert.match(path.errors.join(" "), /relative path/);
});

test("an unconditional allow and a legacy overlap are visible and are not treated as proof of safety", () => {
  const unconditional = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "ALLOW",
    conditions: [],
    confirmUnconditional: false,
  });
  assert.match(unconditional.errors.join(" "), /unconditional allow/i);
  const confirmed = validateConditionalPolicy({
    tool: "payments",
    action: "charge",
    effect: "ALLOW",
    conditions: [],
    confirmUnconditional: true,
  });
  assert.equal(confirmed.ok, true);
  const overlap = legacyAllowOverlap(
    [
      { name: "broad", enabled: true, effect: "ALLOW", semantics_version: 1, tool: "payments", action: "charge" },
      { name: "conditional", enabled: true, effect: "ALLOW", semantics_version: 2, tool: "payments", action: "charge" },
      { name: "off", enabled: false, effect: "ALLOW", semantics_version: 1, tool: "*", action: "*" },
    ],
    "payments",
    "charge",
  );
  assert.deepEqual(overlap.map((item) => item.name), ["broad"]);
  assert.match(policies, /does not prove the set is safe/);
  assert.match(policies, /unconditional Allow matches every request/);
  assert.match(policies, /Switch to a legacy policy and remove the stored argument conditions/);
});

test("editing keeps the loaded revision and does not send null conditions or retry a conflict", () => {
  assert.match(policies, /expected_revision: policy\.revision/);
  assert.match(policies, /deletePolicy\(removeTarget\.id, revision\)/);
  assert.match(policies, /This delete was not submitted again/);
  assert.equal(policies.includes("conditions: null"), false);
  assert.equal(policies.includes("semantics_version: null"), false);
  assert.match(policies, /Close this form and edit the reloaded policy/);
  assert.match(policies, /disabled=\{busy \|\| conflict\}/);
  assert.match(approvals, /was not recorded as approved/);
  assert.match(approvals, /was not submitted again/);
  assert.match(actions, /policyReasonLabel\(reasonCode\)/);
  assert.equal(policyReasonLabel(null), "Historical record. No authorization reason code was stored.");
  assert.equal(policyReasonLabel("legacy_match"), "Legacy policy matched.");
  assert.equal(
    summarizePolicy({ semantics_version: 2, conditions: [{ field: "recipient", operator: "eq", value: "Shop_1" }] }),
    "recipient equals Shop_1",
  );
});
