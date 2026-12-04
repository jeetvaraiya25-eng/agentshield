import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const policies = readFileSync(new URL("../src/app/policies.jsx", import.meta.url), "utf8");
const actions = readFileSync(new URL("../src/app/actions.jsx", import.meta.url), "utf8");
const audit = readFileSync(new URL("../src/app/audit.jsx", import.meta.url), "utf8");
const evaluation = readFileSync(new URL("../src/app/evaluation.jsx", import.meta.url), "utf8");
const ui = readFileSync(new URL("../src/components/Ui.jsx", import.meta.url), "utf8");
const styles = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");

test("agent and filter menus are labelled controls instead of nested label buttons", () => {
  assert.match(policies, /htmlFor="policy-agent"/);
  assert.match(actions, /htmlFor="action-agent"/);
  assert.match(audit, /htmlFor="audit-decision"/);
  assert.match(evaluation, /htmlFor="evaluation-classification"/);
  assert.equal(policies.includes('<label className="field">\n        <span>Agent</span>'), false);
  assert.equal(audit.includes("function FilterMenu"), false);
  assert.equal(evaluation.includes("function FilterMenu"), false);
});

test("menu selection closes immediately and keeps keyboard selection", () => {
  assert.match(ui, /suppressToggle/);
  assert.match(ui, /event.key === "ArrowDown"/);
  assert.match(ui, /event.key === "Escape"/);
  assert.match(ui, /onPointerUp/);
  assert.match(ui, /role="option"/);
});

test("policy checkbox and effect menu use the shared field metrics", () => {
  assert.match(styles, /\.field input:not\(\[type="checkbox"\]\)/);
  assert.match(styles, /\.field input\[type="checkbox"\] \{[^}]*width: 18px/);
  assert.match(styles, /\.field input\[type="checkbox"\] \{[^}]*height: 18px/);
  assert.match(styles, /\.field input\[type="checkbox"\] \{[^}]*max-width: 18px/);
  assert.match(styles, /appearance: none/);
  assert.match(styles, /\.field-row \{ display: grid; grid-template-columns: repeat\(2, minmax\(0, 1fr\)\); gap: 13px;/);
  assert.match(policies, /type="checkbox"/);
  assert.match(policies, /<select/);
});

test("a Block rule on an agent card uses the danger tone, not the success tone", () => {
  const start = ui.indexOf("{\n", ui.indexOf("export function StatusPill")) + 1;
  const end = ui.indexOf("return <span className={`status-pill");
  const toneOf = new Function("value", `${ui.slice(start, end)} return tone;`);
  assert.equal(toneOf("not allowed"), "danger");
  assert.equal(toneOf("allowed"), "success");
  assert.equal(toneOf("needs permission"), "warning");
  assert.match(styles, /\.status-danger \{ background: var\(--red-soft\); color: var\(--red\); \}/);
});
