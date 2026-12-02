import assert from "node:assert/strict";
import test from "node:test";
import { actionMatchesApproval, approvalPresentation, decisionSubmissionAllowed, isActionable, validateApproval, validateApprovalList } from "../src/services/approvals.js";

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
  assert.equal(decisionSubmissionAllowed({ approval, action: verified, busy: true }), false);
  assert.equal(decisionSubmissionAllowed({ approval, action: verified, busy: false }), true);
});
