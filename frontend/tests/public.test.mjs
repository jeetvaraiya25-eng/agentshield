import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { formatAppHash, parseAppHash, publicRouteSkipsSession } from "../src/services/navigation.js";
import { DEMO_CASES, DEMO_LABEL, autoplayAfterManualSelection, nextDemoIndex } from "../src/public/demonstration.js";
import { publicEvidence } from "../src/public/evidence.js";

test("public routes stay separate from the console hash", () => {
  assert.equal(parseAppHash("").page, "home");
  assert.equal(parseAppHash("#/").page, "home");
  assert.equal(parseAppHash("#/home").page, "home");
  assert.equal(parseAppHash("#/home?section=evidence").section, "evidence");
  assert.equal(parseAppHash("#/home?section=not-real").section, "");
  assert.equal(parseAppHash("#/login").page, "login");
  assert.equal(parseAppHash("#/register").page, "register");
  assert.equal(parseAppHash("#/not-a-page").page, "overview");
  assert.equal(formatAppHash({ page: "home", section: "developers" }), "#/home?section=developers");
  assert.equal(formatAppHash({ page: "login" }).includes("token"), false);
  assert.equal(publicRouteSkipsSession("home"), true);
  assert.equal(publicRouteSkipsSession("overview"), false);
});

test("the demonstration is a labeled local sequence and does not call the network", () => {
  assert.equal(DEMO_CASES.map((item) => item.id).join(","), "ALLOW,BLOCK,REQUIRE_APPROVAL");
  assert.match(DEMO_CASES[0].summary, /not execution/i);
  assert.match(DEMO_CASES[1].summary, /does not run/i);
  assert.match(DEMO_CASES[2].summary, /does not execute/i);
  assert.equal(nextDemoIndex(2), 0);
  assert.equal(autoplayAfterManualSelection(), false);
  assert.match(DEMO_LABEL, /not live activity/i);
  const source = readFileSync(new URL("../src/public/EnforcementDemo.jsx", import.meta.url), "utf8");
  assert.equal(source.includes("fetch("), false);
  assert.equal(source.includes("services/api"), false);
});

test("the public phone menu is a fixed header control and a full-width panel", () => {
  const nav = readFileSync(new URL("../src/public/PublicNav.jsx", import.meta.url), "utf8");
  const css = readFileSync(new URL("../src/public/public.css", import.meta.url), "utf8");
  assert.match(nav, /aria-label=\{open \? "Close menu" : "Open menu"\}/);
  assert.equal(nav.includes(">Open menu<"), false);
  assert.equal(nav.includes(">Close menu<"), false);
  const mobile = css.slice(css.lastIndexOf("@media (max-width: 768px)"));
  assert.match(mobile, /\.public-menu-button \{[^}]*width: 44px/);
  assert.match(mobile, /\.public-nav nav \{[^}]*width: calc\(100% - 24px\)/);
  assert.match(mobile, /justify-self: stretch/);
  assert.match(mobile, /text-align: left/);
});

test("the public page reads recorded evidence and does not request private data", () => {
  const snapshot = JSON.parse(readFileSync(new URL("../src/data/security-evaluation-snapshot.json", import.meta.url), "utf8"));
  const evidence = publicEvidence(snapshot);
  assert.equal(evidence.passed, 100);
  assert.equal(evidence.planned, 100);
  assert.equal(evidence.trialsPassed, 60);
  assert.equal(evidence.authorized, 11);
  assert.equal(evidence.unauthorized, 40);
  assert.equal(evidence.conditional, 13);
  assert.equal(evidence.integrity, 36);
  assert.equal(evidence.history.attempted, 300);
  assert.equal(evidence.history.http_200, 46);
  assert.equal(evidence.history.http_500, 4);
  assert.equal(evidence.history.http_503, 250);
  for (const name of ["LandingPage.jsx", "Hero.jsx", "LandingStory.jsx", "FluidField.jsx", "PublicNav.jsx"]) {
    const source = readFileSync(new URL(`../src/public/${name}`, import.meta.url), "utf8");
    assert.equal(source.includes("services/api"), false, name);
    assert.equal(source.includes("api.dashboard"), false, name);
  }
});
