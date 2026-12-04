import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { api, listQuery, sendRequest } from "../src/services/api.js";
import { appendUnique, pageForIdentity } from "../src/services/pagination.js";
import { additionalCredentialKeepsOlderKeys, credentialCanAuthorize, presentCredential, releaseOneTimeSecret } from "../src/services/credentials.js";
import { isWildcard, validatePolicyCreate, validatePolicyUpdate } from "../src/services/policies.js";
import { formatAppHash, parseAppHash } from "../src/services/navigation.js";
import { actionStateView, explanationSourceLabel, executionCopy } from "../src/services/records.js";
import { SDK_FACTS, SDK_INSTALL, SIMULATED_OPERATIONS } from "../src/services/sdk-guide.js";

test("pagination keeps the cursor and offset apart and preserves repeated values", () => {
  const cursorQuery = listQuery({ status: "pending" }, { limit: 20, cursor: "abc", offset: 40 });
  const params = new URLSearchParams(cursorQuery.slice(1));
  assert.equal(params.get("cursor"), "abc");
  assert.equal(params.has("offset"), false);
  const repeated = listQuery({ status: ["pending", "pending"] }, { limit: 20, offset: 20 });
  assert.equal(new URLSearchParams(repeated.slice(1)).getAll("status").length, 2);
  assert.deepEqual(appendUnique([{ id: "a" }], [{ id: "a" }, { id: "b" }]).map((item) => item.id), ["a", "b"]);
  const previous = { loadedIdentity: "agent-a", items: [{ id: "policy-a" }], page: { total: 1 }, loading: false, loadingMore: false, error: null };
  assert.deepEqual(pageForIdentity("agent-b", previous).items, []);
  assert.equal(pageForIdentity("agent-b", previous).loading, true);
  assert.equal(pageForIdentity("agent-a", previous).items[0].id, "policy-a");
});

test("one-time credentials are cleared and do not imply older keys were revoked", () => {
  assert.equal(additionalCredentialKeepsOlderKeys(), true);
  assert.equal(releaseOneTimeSecret({ apiKey: "secret-value" }).apiKey, "");
  assert.equal(credentialCanAuthorize("active"), true);
  assert.equal(credentialCanAuthorize(presentCredential({ status: "revoked", revoked_at: "2026-01-01" }).status), false);
});

test("credential generation is one request and does not retry", async () => {
  let calls = 0;
  const result = await api.createCredential("agent-1", {
    skipWarmup: true,
    csrfToken: "csrf",
    fetchImpl: async () => {
      calls += 1;
      return new Response(JSON.stringify({ api_key: "once", id: "cred-1", status: "active" }), {
        status: 201,
        headers: { "content-type": "application/json" },
      });
    },
  });
  assert.equal(calls, 1);
  assert.equal(result.api_key, "once");
  await assert.rejects(() => sendRequest("/agents/agent-1/credentials/cred-1/revoke", { method: "POST", csrf: true }, {
    skipWarmup: true,
    csrfToken: "csrf",
    fetchImpl: async () => new Response(JSON.stringify({ detail: "This credential is already revoked." }), { status: 409, headers: { "content-type": "application/json" } }),
  }));
});

test("policy validation accepts wildcards and rejects unsupported fields on update", () => {
  const created = validatePolicyCreate({
    agentId: "agent-1",
    name: "Files",
    description: "",
    tool: "*",
    action: "",
    effect: "BLOCK",
    priority: "10",
    enabled: false,
  });
  assert.equal(created.ok, true);
  assert.equal(created.body.tool, "*");
  assert.equal(created.body.action, null);
  assert.equal(created.body.priority, 10);
  assert.equal(isWildcard("any"), true);
  const updated = validatePolicyUpdate({ tool: "", action: "delete", effect: "ALLOW", priority: 0, enabled: true });
  assert.equal(updated.ok, true);
  assert.equal("name" in updated.body, false);
  assert.equal(validatePolicyUpdate({ tool: "", action: "", effect: "MAYBE", priority: -1, enabled: true }).ok, false);
});

test("navigation stays on known pages and keeps identifiers out of storage keys", () => {
  const agent = "11111111-1111-4111-8111-111111111111";
  assert.equal(parseAppHash("#/agents/" + agent).page, "agent-detail");
  assert.equal(parseAppHash("#/actions?agent=" + agent).page, "actions");
  assert.equal(parseAppHash("#/activity").page, "audit");
  assert.equal(parseAppHash("#/not-a-page").page, "overview");
  assert.equal(formatAppHash({ page: "policies", agentId: agent }), `#/policies?agent=${agent}`);
  assert.equal(formatAppHash({ page: "overview" }).includes("token"), false);
});

test("execution and explanation labels stay distinct", () => {
  const view = actionStateView({
    decision: "ALLOW",
    status: "allowed",
    approval_status: null,
    execution_status: "unknown",
  });
  assert.equal(view.decision, "ALLOW");
  assert.equal(view.execution, "unknown");
  assert.match(executionCopy("unknown"), /uncertain/i);
  assert.match(explanationSourceLabel("deterministic_fallback"), /not produced by Gemini/i);
  assert.match(explanationSourceLabel("gemini"), /did not authorize or execute/i);
  assert.doesNotMatch(explanationSourceLabel("deterministic_fallback"), /Gemini-assisted/);
});

test("the security snapshot matches the corrected report and keeps history separate", () => {
  const snapshot = JSON.parse(readFileSync(new URL("../src/data/security-evaluation-snapshot.json", import.meta.url), "utf8"));
  assert.equal(snapshot.schema_version, "frontend-security-2");
  assert.equal(snapshot.source_report_id, "71ac6d44-3e79-4bf4-b45b-7b5d08dff390");
  assert.equal(snapshot.scenarios.length, 100);
  assert.equal(snapshot.catalog.authorized, 11);
  assert.equal(snapshot.catalog.unauthorized, 40);
  assert.equal(snapshot.catalog.conditional, 13);
  assert.equal(snapshot.catalog.integrity, 36);
  assert.equal(snapshot.metrics.overall_scenario_pass_rate.numerator, 100);
  assert.equal(snapshot.metrics.authorized_execution_success.denominator, 4);
  assert.equal(snapshot.metrics.unauthorized_execution_prevention.numerator, 28);
  assert.equal(snapshot.metrics.policy_false_positive.numerator, 0);
  assert.equal(snapshot.metrics.policy_false_positive.denominator, 7);
  assert.equal(snapshot.metrics.policy_false_negative.denominator, 11);
  assert.equal(snapshot.metrics.approval_enforcement.denominator, 17);
  assert.equal(snapshot.metrics.approval_refusal.denominator, 12);
  assert.equal(snapshot.metrics.replay_prevention.denominator, 7);
  assert.equal(snapshot.metrics.cross_agent_isolation.denominator, 3);
  assert.equal(snapshot.metrics.cross_user_isolation.denominator, 8);
  assert.equal(snapshot.metrics.authentication_enforcement.denominator, 16);
  assert.equal(snapshot.trial_metrics.duplicate_execution_violations.numerator, 0);
  assert.equal(snapshot.trial_metrics.duplicate_execution_violations.denominator, 30);
  assert.equal(snapshot.counts.concurrency_trials_passed, 60);
  assert.equal(snapshot.historical_performance_failures.attempted, 300);
  assert.equal(snapshot.historical_performance_failures.http_200, 46);
  assert.equal(snapshot.historical_performance_failures.http_500, 4);
  assert.equal(snapshot.historical_performance_failures.http_503, 250);
  assert.equal(snapshot.historical_performance_failures.separate_from_security_evaluation, true);
  assert.equal(snapshot.historical_frontend_snapshot.scenarios, 44);
  assert.equal(snapshot.environment.gemini_disabled, true);
});

test("SDK guidance uses the repository install and the four simulators", () => {
  assert.match(SDK_INSTALL, /pip install -e \./);
  assert.match(SDK_FACTS.join(" "), /not published on PyPI/);
  assert.match(SDK_FACTS.join(" "), /not retried/);
  assert.deepEqual(SIMULATED_OPERATIONS.map(([tool, action]) => `${tool}/${action}`), [
    "email/send",
    "files/delete",
    "payments/charge",
    "database/read",
  ]);
});
