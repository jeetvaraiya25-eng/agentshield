import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  catalogParts,
  clampPage,
  displayValue,
  filterScenarios,
  metricPercent,
  paginate,
  shareLabel,
  stateLabel,
} from "../src/app/evaluation-view.js";

const snapshot = JSON.parse(readFileSync(new URL("../src/data/security-evaluation-snapshot.json", import.meta.url), "utf8"));

test("scenario filtering keeps the recorded outcome and searches existing fields", () => {
  assert.equal(filterScenarios(snapshot.scenarios).length, 100);
  const byId = filterScenarios(snapshot.scenarios, { query: "pol-allow-email" });
  assert.deepEqual(byId.map((row) => row.id), ["POL-ALLOW-EMAIL"]);
  assert.equal(byId[0].status, "PASS");
  const maybe = filterScenarios(snapshot.scenarios, { query: "MAYBE" });
  assert.ok(maybe.some((row) => row.id === "EXE-INVALID-DECISION"));
  assert.equal(maybe.find((row) => row.id === "EXE-INVALID-DECISION").observed_decision, "MAYBE");
  const conditional = filterScenarios(snapshot.scenarios, { classification: "conditional", category: "policy" });
  assert.ok(conditional.every((row) => row.classification === "conditional" && row.category === "policy"));
  assert.equal(filterScenarios(snapshot.scenarios, { query: "not-a-scenario" }).length, 0);
  assert.equal(displayValue(null), "—");
  assert.equal(displayValue("MAYBE"), "MAYBE");
});

test("pagination covers every filtered scenario and clamps the page", () => {
  const all = filterScenarios(snapshot.scenarios);
  const first = paginate(all, 1, 10);
  const last = paginate(all, 10, 10);
  assert.equal(first.rows.length, 10);
  assert.equal(last.page, 10);
  assert.equal(first.rows[0].id, all[0].id);
  assert.equal(last.rows.at(-1).id, all.at(-1).id);
  const seen = new Set();
  for (let page = 1; page <= 10; page += 1) {
    for (const row of paginate(all, page, 10).rows) seen.add(row.id);
  }
  assert.equal(seen.size, 100);
  assert.equal(paginate(all, 3, 25).rows.length, 25);
  assert.equal(paginate(all, 4, 25).rows.length, 25);
  assert.equal(paginate(all, 99, 50).page, 2);
  assert.equal(clampPage(0, 0, 10), 1);
  assert.equal(paginate([], 4, 10).rows.length, 0);
  const narrow = filterScenarios(snapshot.scenarios, { classification: "authorized" });
  assert.equal(paginate(narrow, 8, 10).page, 2);
  assert.equal(paginate(narrow, 8, 10).total, snapshot.catalog.authorized);
});

test("displayed evaluation figures come from the snapshot and keep history separate", () => {
  const parts = catalogParts(snapshot.catalog);
  assert.deepEqual(parts.map((part) => part[2]), [11, 40, 13, 36]);
  assert.equal(parts.reduce((sum, part) => sum + part[2], 0), snapshot.catalog.scenarios);
  assert.equal(snapshot.metrics.overall_scenario_pass_rate.numerator, 100);
  assert.equal(snapshot.metrics.unauthorized_execution_prevention.numerator, 28);
  assert.equal(snapshot.metrics.policy_decision_accuracy.numerator, 18);
  assert.equal(snapshot.counts.concurrency_trials_passed, 60);
  assert.equal(snapshot.counts.concurrency_trials_planned, 60);
  assert.equal(metricPercent(snapshot.metrics.policy_false_positive), 0);
  assert.equal(metricPercent({ numerator: 0, denominator: 0, percentage: null }), null);
  assert.equal(snapshot.historical_performance_failures.unresolved, true);
  assert.equal(snapshot.historical_performance_failures.separate_from_security_evaluation, true);
  const history = snapshot.historical_performance_failures;
  assert.equal(shareLabel(history.http_200, history.attempted), "15.3%");
  assert.equal(shareLabel(history.http_500, history.attempted), "1.3%");
  assert.equal(shareLabel(history.http_503, history.attempted), "83.3%");
  assert.equal(shareLabel(1, 0), "Percentage unavailable");
  assert.equal(stateLabel("REQUIRE_APPROVAL"), "Require approval");
  assert.equal(stateLabel("MAYBE"), "Maybe");
  assert.equal(stateLabel("not_started"), "Not started");
  assert.equal(stateLabel(null), "—");
  assert.equal(displayValue("MAYBE"), "MAYBE");
});
