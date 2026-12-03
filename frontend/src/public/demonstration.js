export const DEMO_LABEL = "Interactive demonstration — not live activity.";

export const DEMO_CASES = [
  {
    id: "ALLOW",
    short: "Allow",
    agent: "Mail Agent",
    operation: "email/send",
    policy: "ALLOW",
    approval: "Not required",
    execution: "Not started",
    summary: "The policy authorizes this request. Authorization is not execution, so the simulator has not run.",
  },
  {
    id: "BLOCK",
    short: "Block",
    agent: "File Management Agent",
    operation: "files/delete",
    policy: "BLOCK",
    approval: "Not requested",
    execution: "Prevented",
    summary: "The policy blocks this request. The protected execution does not run.",
  },
  {
    id: "REQUIRE_APPROVAL",
    short: "Require approval",
    agent: "Payment Agent",
    operation: "payments/charge",
    policy: "REQUIRE_APPROVAL",
    approval: "Pending",
    execution: "Not started",
    summary: "A person must decide. Approving the request does not execute it.",
  },
];

export const DEMO_TRAVEL_MS = 1600;
export const DEMO_HOLD_MS = 1900;

export function demoCase(id) {
  return DEMO_CASES.find((item) => item.id === id) || DEMO_CASES[0];
}

export function nextDemoIndex(index) {
  return (Number(index) + 1) % DEMO_CASES.length;
}

export function autoplayAfterManualSelection() {
  return false;
}
