import assert from "node:assert/strict";
import test from "node:test";
import { recentDecisionView } from "../src/services/records.js";
import { clearSessionReads } from "../src/services/api.js";

test("recent decisions use one current row per action", () => {
  const view = recentDecisionView({
    recent_actions: [
      { id: "a", agent_id: "agent", agent_name: "Database Agent", tool: "database", action: "read", decision: "ALLOW", execution_status: "succeeded" },
      { id: "b", agent_id: "agent", agent_name: "Payment Agent", tool: "payments", action: "charge", decision: "REQUIRE_APPROVAL", execution_status: "succeeded" },
    ],
    recent_activity: [
      { id: "event-1", agent_id: "agent", tool: "database", action: "read", decision: "ALLOW", execution_status: "executing" },
      { id: "event-2", agent_id: "agent", tool: "database", action: "read", decision: "ALLOW", execution_status: "succeeded" },
    ],
  });
  assert.equal(view.title, "Recent decisions");
  assert.deepEqual(view.rows.map((row) => row.execution), ["succeeded", "succeeded"]);
  assert.equal(view.rows.length, 2);
});

test("an older dashboard without action rows stays an audit feed", () => {
  const view = recentDecisionView({
    recent_activity: [
      { id: "event-1", agent_id: "agent", tool: "database", action: "read", decision: "ALLOW", execution_status: "executing" },
    ],
  });
  assert.equal(view.title, "Recent audit events");
  assert.equal(view.rows[0].id, "event-1");
  assert.equal(view.rows[0].execution, "executing");
});

test("session read cache can be cleared", () => {
  assert.equal(typeof clearSessionReads, "function");
  clearSessionReads();
});
