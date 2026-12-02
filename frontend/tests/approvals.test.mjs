import assert from "node:assert/strict";
import test from "node:test";
import { actionMatchesApproval, approvalPresentation, decisionSubmissionAllowed, isActionable, resolveApprovalIdentities, validateApproval, validateApprovalList } from "../src/services/approvals.js";

const pending = {
  id: "approval-1",
  action_request_id: "action-1",
  status: "pending",
  created_at: "2026-12-03T00:00:00Z",
  effectively_expired: false,
};

test("approval responses do not require agent_id", () => {
  const parsed = validateApproval(pending);
  assert.equal(parsed.action_request_id, "action-1");
  assert.equal("agent_id" in parsed, false);
  assert.equal(validateApprovalList([pending]).length, 1);
});

test("pending approvals can be decided and expired approvals cannot", () => {
  assert.equal(isActionable(validateApproval(pending)), true);
  const expired = validateApproval({ ...pending, effectively_expired: true });
  assert.equal(isActionable(expired), false);
  assert.equal(isActionable(validateApproval({ ...pending, status: "approved" })), false);
  assert.equal(isActionable(validateApproval({ ...pending, status: "rejected" })), false);
});

test("presentation keeps approval, decision, and execution separate", () => {
  const names = new Map([["agent-1", "Mail agent"]]);
  const view = approvalPresentation(validateApproval(pending), {
    id: "action-1",
    agent_id: "agent-1",
    decision: "REQUIRE_APPROVAL",
    execution_status: "not_started",
  }, names);
  assert.equal(view.agentName, "Mail agent");
  assert.equal(view.approvalStatus, "pending");
  assert.equal(view.decision, "REQUIRE_APPROVAL");
  assert.equal(view.executionStatus, "not_started");
  assert.equal(view.actionable, true);
});

test("a missing action record does not invent an agent or allow a decision", () => {
  const view = approvalPresentation(validateApproval(pending), null, new Map());
  assert.equal(view.detailFailed, true);
  assert.equal(view.agentId, "");
  assert.equal(view.agentName, "");
  assert.equal(view.actionable, false);
  assert.equal(decisionSubmissionAllowed({ approval: validateApproval(pending), action: null, busy: false }), false);
});

test("malformed or mismatched action details disable decisions", () => {
  const approval = validateApproval(pending);
  const verified = { id: "action-1", agent_id: "agent-1", decision: "REQUIRE_APPROVAL", execution_status: "not_started" };
  assert.equal(actionMatchesApproval(approval, verified), true);
  assert.equal(actionMatchesApproval(approval, { ...verified, id: "other-action" }), false);
  assert.equal(actionMatchesApproval(approval, { ...verified, agent_id: "" }), false);
  assert.equal(actionMatchesApproval(approval, { id: "action-1", agent_id: 12 }), false);
  assert.equal(decisionSubmissionAllowed({ approval, action: { ...verified, id: "other-action" } }), false);
  assert.equal(decisionSubmissionAllowed({ approval, action: verified, identityVerified: true, busy: true }), false);
  assert.equal(decisionSubmissionAllowed({ approval, action: verified, identityVerified: true, busy: false }), true);
  assert.equal(decisionSubmissionAllowed({ approval, action: verified, identityVerified: false, busy: false }), false);
});

test("an approval outside the loaded agent page is resolved by agent id", async () => {
  const listed = "11111111-1111-4111-8111-111111111111";
  const outside = "22222222-2222-4222-8222-222222222222";
  const actionId = "33333333-3333-4333-8333-333333333333";
  const calls = [];
  const [row] = await resolveApprovalIdentities({
    rows: [{
      ...pending,
      action_request_id: actionId,
      action: { id: actionId, agent_id: outside, decision: "REQUIRE_APPROVAL", execution_status: "not_started" },
    }],
    known: new Map([[listed, { id: listed, name: "Mail Agent" }]]),
    fetchAgent: async (agentId) => {
      calls.push(agentId);
      return { id: agentId, name: "Payment Agent" };
    },
  });
  assert.deepEqual(calls, [outside]);
  assert.equal(row.agentName, "Payment Agent");
  assert.equal(row.agentId, outside);
  assert.equal(row.agentId === actionId, false);
  assert.equal(row.identityVerified, true);
  assert.equal(row.actionable, true);
});

test("a failed agent lookup does not invent a name or disable another approval", async () => {
  const first = "22222222-2222-4222-8222-222222222222";
  const second = "44444444-4444-4444-8444-444444444444";
  const mismatched = "66666666-6666-4666-8666-666666666666";
  const actionA = "33333333-3333-4333-8333-333333333333";
  const actionB = "55555555-5555-4555-8555-555555555555";
  const actionC = "77777777-7777-4777-8777-777777777777";
  const rows = await resolveApprovalIdentities({
    rows: [
      { ...pending, action_request_id: actionA, action: { id: actionA, agent_id: first } },
      { ...pending, id: "approval-2", action_request_id: actionB, action: { id: actionB, agent_id: second } },
      { ...pending, id: "approval-3", action_request_id: actionC, action: { id: actionC, agent_id: mismatched } },
    ],
    known: new Map(),
    fetchAgent: async (agentId) => {
      if (agentId === first) throw new Error("not found");
      if (agentId === mismatched) return { id: actionC, name: "Wrong record" };
      return { id: agentId, name: "Database Agent" };
    },
  });
  assert.equal(rows[0].identityVerified, false);
  assert.equal(rows[0].agentName, "");
  assert.equal(rows[0].actionable, false);
  assert.equal(rows[1].identityVerified, true);
  assert.equal(rows[1].agentName, "Database Agent");
  assert.equal(rows[1].actionable, true);
  assert.equal(rows[2].identityVerified, false);
  assert.equal(rows[2].agentId, "");
  assert.equal(rows[2].agentName, "");
  const [reused] = await resolveApprovalIdentities({
    rows: [{ ...pending, action_request_id: actionB, action: { id: actionB, agent_id: second } }],
    known: new Map([[second, { id: second, name: "Database Agent" }]]),
    fetchAgent: async () => {
      throw new Error("should reuse the verified agent");
    },
  });
  assert.equal(reused.agentName, "Database Agent");
  assert.equal(reused.agentId, second);
});
