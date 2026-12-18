import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  CODE_EXAMPLES,
  GITHUB_SDK_URL,
  INSTALL_CODE,
  METHODS,
  OPERATIONS,
  PYTHON_REQUIREMENT,
  SDK_VERSION,
  highlightedText,
} from "../src/app/sdk-docs.js";

const page = readFileSync(new URL("../src/app/developers.jsx", import.meta.url), "utf8");

test("SDK documentation matches the repository package and does not call the network", () => {
  assert.equal(SDK_VERSION, "0.1.0");
  assert.equal(PYTHON_REQUIREMENT, "Python 3.11 or newer");
  assert.equal(GITHUB_SDK_URL, "https://github.com/jeetvaraiya25-eng/agentshield/tree/main/sdk");
  assert.match(INSTALL_CODE, /python3 -m venv \.venv/);
  assert.match(INSTALL_CODE, /pip install -e \./);
  assert.deepEqual(OPERATIONS.map((item) => item.operation), ["email/send", "files/delete", "payments/charge", "database/read"]);
  assert.match(METHODS.find((row) => row[0] === "resume()")[1], /never submits or executes/);
  assert.match(METHODS.find((row) => row[0] === "run()")[1], /poll status/);
  assert.match(METHODS.find((row) => row[0] === "run()")[1], /does not approve/);
  assert.deepEqual(CODE_EXAMPLES.map((item) => item.tab), ["Initialize", "Submit & status", "Execute", "Blocked action", "Human approval", "Uncertain outcome", "Resume", "Argument-aware"]);
  assert.equal(page.includes("fetch("), false);
  assert.equal(page.includes("services/api"), false);
  assert.equal(page.includes("Run code"), false);
});

test("code examples stay complete and highlighting does not change the text", () => {
  const joined = CODE_EXAMPLES.map((item) => item.code).join("\n");
  for (const example of CODE_EXAMPLES) {
    assert.equal(highlightedText(example.code, example.language), example.code);
    assert.ok(example.context.length > 0);
  }
  assert.match(joined, /client\.submit\(/);
  assert.match(joined, /client\.status\(/);
  assert.match(joined, /client\.execute\(/);
  assert.match(joined, /client\.run\(/);
  assert.match(joined, /client\.resume\(/);
  assert.match(joined, /PolicyDenied/);
  assert.match(joined, /ApprovalTimeout/);
  assert.match(joined, /UncertainSubmission/);
  assert.match(joined, /UncertainExecution/);
  assert.equal(joined.includes("sk-"), false);
  assert.match(joined, /os\.environ\["AGENTSHIELD_API_KEY"\]/);
});
