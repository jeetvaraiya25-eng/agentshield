import assert from "node:assert/strict";
import test from "node:test";
import { recentDecisionView } from "../src/services/records.js";
import { api, clearSessionReads, rememberCsrf, sendRequest } from "../src/services/api.js";

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function deferred() {
  let release;
  const promise = new Promise((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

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

test("a previous session cannot refill the agent list after logout", async () => {
  clearSessionReads();
  const first = deferred();
  const names = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const path = String(url);
    if (path.endsWith("/agents?limit=20")) {
      const attempt = names.length + 1;
      names.push(attempt);
      if (attempt === 1) await first.promise;
      return jsonResponse([{ id: attempt === 1 ? "agent-a" : "agent-b", name: attempt === 1 ? "A" : "B" }]);
    }
    return jsonResponse({ status: "ok" });
  };
  try {
    const pending = api.listAgents({ limit: 20 });
    clearSessionReads();
    first.release();
    await pending;
    const next = await api.listAgents({ limit: 20 });
    assert.deepEqual(next.items.map((item) => item.id), ["agent-b"]);
    assert.equal(names.length, 2);
  } finally {
    globalThis.fetch = original;
    clearSessionReads();
  }
});

test("a slower agent list cannot replace a newer list", async () => {
  clearSessionReads();
  rememberCsrf("csrf-token");
  const older = deferred();
  const lists = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url) => {
    if (String(url).endsWith("/agents?limit=20")) {
      const attempt = lists.length + 1;
      lists.push(attempt);
      if (attempt === 1) await older.promise;
      return jsonResponse([{ id: attempt === 1 ? "stale" : "current", name: "Agent" }]);
    }
    if (String(url).endsWith("/health")) return jsonResponse({ status: "ok" });
    return jsonResponse({ id: "created" }, 201);
  };
  try {
    const first = api.listAgents({ limit: 20 });
    const created = await api.createAgent({ name: "Current" });
    const fresh = await api.listAgents({ limit: 20 });
    older.release();
    await first;
    const cached = await api.listAgents({ limit: 20 });
    assert.equal(created.id, "created");
    assert.equal(fresh.items[0].id, "current");
    assert.equal(cached.items[0].id, "current");
    assert.equal(lists.length, 2);
  } finally {
    globalThis.fetch = original;
    clearSessionReads();
  }
});

test("agent reads do not cache credentials or retry a failed mutation", async () => {
  clearSessionReads();
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options = {}) => {
    calls.push(`${options.method || "GET"} ${url}`);
    if (String(url).includes("/credentials")) return jsonResponse({ api_key: "one-time-key" }, 201);
    if (String(url).endsWith("/agents?limit=20")) return jsonResponse([{ id: "agent", name: "Named" }]);
    if (String(url).endsWith("/health")) return jsonResponse({ status: "ok" });
    return jsonResponse({ detail: "unavailable" }, 500);
  };
  try {
    await sendRequest("/agents/agent-1/credentials", { method: "POST", csrf: true }, { csrfToken: "token" });
    await sendRequest("/agents/agent-1/credentials", { method: "POST", csrf: true }, { csrfToken: "token" });
    const listed = await api.listAgents({ limit: 20 });
    const posts = calls.filter((call) => call.startsWith("POST") && call.includes("/credentials"));
    assert.equal(posts.length, 2);
    assert.deepEqual(listed.items.map((item) => item.id), ["agent"]);
    assert.equal(JSON.stringify(listed).includes("one-time-key"), false);
  } finally {
    globalThis.fetch = original;
    clearSessionReads();
  }
});
