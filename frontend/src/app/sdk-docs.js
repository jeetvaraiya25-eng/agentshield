import { SDK_APPROVAL, SDK_ARGUMENT, SDK_BLOCKED, SDK_EXECUTE, SDK_INSTALL, SDK_UNCERTAIN } from "../services/sdk-guide.js";

export const SDK_VERSION = "0.1.0";
export const PYTHON_REQUIREMENT = "Python 3.11 or newer";
export const GITHUB_SDK_URL = "https://github.com/jeetvaraiya25-eng/agentshield/tree/main/sdk";

export const SDK_SECTIONS = [
  ["quick-start", "Quick start"],
  ["installation", "Installation"],
  ["operations", "Operations"],
  ["examples", "Examples"],
  ["reference", "Method reference"],
  ["security", "Security"],
];

export const INSTALL_CODE = SDK_INSTALL;

export const CLIENT_INIT = `import os
from agentshield import AgentShield

with AgentShield(
    api_key=os.environ["AGENTSHIELD_API_KEY"],
    base_url=os.environ.get("AGENTSHIELD_BASE_URL", "http://127.0.0.1:8000"),
    agent_id=os.environ["AGENTSHIELD_AGENT_ID"],
    timeout=10,
) as client:
    # Later examples belong inside this block.
    # The client closes when the block ends.
    pass`;

export const SUBMIT_STATUS = `submitted = client.submit(
    "email",
    "send",
    {"to": "person@example.com", "subject": "Hello", "body": "A short note"},
)
current = client.status(submitted.id)`;

export const RESUME_EXAMPLE = `from agentshield import ApprovalTimeout

try:
    later = client.resume(action_id, approval_timeout=120, poll_interval=2)
except ApprovalTimeout as error:
    # resume stopped waiting. It did not submit or execute.
    later = client.status(error.action_id)`;

export const CODE_EXAMPLES = [
  {
    id: "init",
    tab: "Initialize",
    label: "Client initialization",
    context: "Standalone. This opens the client. The other examples must run inside this with block, before it ends.",
    language: "python",
    code: CLIENT_INIT,
  },
  {
    id: "submit",
    tab: "Submit & status",
    label: "Submit and read status",
    context: "Requires the open client. submit stores a decision and does not execute. status reads that stored action.",
    language: "python",
    code: SUBMIT_STATUS,
  },
  {
    id: "execute",
    tab: "Execute",
    label: "Execute an eligible action",
    context: "Requires the open client and the submitted and current values from the submit example. execute is a separate request.",
    language: "python",
    code: SDK_EXECUTE,
  },
  {
    id: "blocked",
    tab: "Blocked action",
    label: "Handle a blocked action",
    context: "Requires the open client. run submits once. PolicyDenied means the stored decision blocked the action.",
    language: "python",
    code: SDK_BLOCKED,
  },
  {
    id: "approval",
    tab: "Human approval",
    label: "Handle human approval",
    context: "Requires the open client. run does not approve the action. resume only reads status and never submits or executes.",
    language: "python",
    code: SDK_APPROVAL,
  },
  {
    id: "uncertain",
    tab: "Uncertain outcome",
    label: "Uncertain submission and execution",
    context: "Requires the open client. Do not automatically submit or execute again after either exception.",
    language: "python",
    code: SDK_UNCERTAIN,
  },
  {
    id: "resume",
    tab: "Resume",
    label: "Read-only resume",
    context: "Requires the open client and an existing action_id. resume never submits or executes.",
    language: "python",
    code: RESUME_EXAMPLE,
  },
  {
    id: "argument",
    tab: "Argument-aware",
    label: "Argument-aware simulated tools",
    context: "Requires the open client. The SDK sends these arguments and reads the backend decision. It does not decide the policy.",
    language: "python",
    code: SDK_ARGUMENT,
  },
];

export const OPERATIONS = [
  {
    id: "email",
    icon: "mail",
    title: "Email",
    operation: "email/send",
    description: "Simulated message. Nothing is sent.",
    arguments: "to, subject, body",
    constraints: "to is 3 to 254 characters with one @ and no spaces. subject is 1 to 200 characters. body is 1 to 5,000 characters. Extra fields are rejected.",
  },
  {
    id: "files",
    icon: "folder",
    title: "File management",
    operation: "files/delete",
    description: "Simulated deletion. No file is removed.",
    arguments: "path",
    constraints: "path is 1 to 500 characters, is not blank, and contains no null character. Extra fields are rejected.",
  },
  {
    id: "payments",
    icon: "activity",
    title: "Payments",
    operation: "payments/charge",
    description: "Simulated charge. No money moves.",
    arguments: "amount, currency, recipient",
    constraints: "amount is a simulated integer from 1 to 1,000,000. currency is exactly three uppercase letters. recipient is an optional simulated label of 1 to 64 letters, digits, periods, underscores, or hyphens. It is not a bank account. Extra fields are rejected.",
  },
  {
    id: "database",
    icon: "overview",
    title: "Database",
    operation: "database/read",
    description: "Simulated read. No database is opened.",
    arguments: "table, limit",
    constraints: "table is customers or orders. limit is an integer from 1 to 5. Extra fields are rejected.",
  },
];

export const METHODS = [
  ["submit()", "Store one action decision. This does not execute a tool.", "POST /actions"],
  ["status()", "Read one stored action. A transient read may be tried up to two more times.", "GET /actions/{id}/status"],
  ["execute()", "Ask the backend to execute one stored action. The body is empty and the call is not retried.", "POST /actions/{id}/execute"],
  ["run()", "Submit once. When the stored decision is REQUIRE_APPROVAL, poll status until a human decision or the wait ends, then execute only if that stored state is eligible. Polling does not approve the action. submit and execute are not retried.", "POST /actions, then GET /actions/{id}/status while waiting, then POST /actions/{id}/execute when eligible"],
  ["resume()", "Monitor an existing action. This never submits or executes.", "GET /actions/{id}/status"],
];

const PYTHON_KEYWORDS = new Set([
  "from", "import", "with", "as", "if", "try", "except", "pass", "and", "or", "not", "in", "is", "None", "True", "False",
]);

export function highlightCode(source, language) {
  const tokens = [];
  let index = 0;
  while (index < source.length) {
    const current = source[index];
    if (current === "#") {
      const end = source.indexOf("\n", index);
      const stop = end === -1 ? source.length : end;
      tokens.push({ kind: "comment", text: source.slice(index, stop) });
      index = stop;
      continue;
    }
    if (current === "\"" || current === "'") {
      let cursor = index + 1;
      while (cursor < source.length && source[cursor] !== current) {
        cursor += source[cursor] === "\\" ? 2 : 1;
      }
      if (cursor < source.length) cursor += 1;
      tokens.push({ kind: "string", text: source.slice(index, cursor) });
      index = cursor;
      continue;
    }
    if (/[A-Za-z_]/.test(current)) {
      let cursor = index + 1;
      while (cursor < source.length && /[A-Za-z0-9_]/.test(source[cursor])) cursor += 1;
      const word = source.slice(index, cursor);
      const kind = language === "python" && PYTHON_KEYWORDS.has(word) ? "keyword" : "text";
      tokens.push({ kind, text: word });
      index = cursor;
      continue;
    }
    tokens.push({ kind: "text", text: current });
    index += 1;
  }
  return tokens;
}

export function highlightedText(source, language) {
  return highlightCode(source, language).map((token) => token.text).join("");
}
