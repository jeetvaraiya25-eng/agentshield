import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  agentCountLabel,
  agentRuleSummary,
  beginPolicyPreview,
  presentPolicyPreview,
  settlePolicyPreview,
} from "../src/services/agent-view.js";
import { formatAppHash, mobileMenuOpenAfterNavigation, mobileMenuOpenAfterToggle, otherAuthPage, parseAppHash } from "../src/services/navigation.js";

const authSource = readFileSync(new URL("../src/public/AuthScreen.jsx", import.meta.url), "utf8");
const layoutSource = readFileSync(new URL("../src/components/Layout.jsx", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../src/app/App.jsx", import.meta.url), "utf8");
const pageSource = readFileSync(new URL("../src/app/pages.jsx", import.meta.url), "utf8");
const styleSource = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");

test("authentication mode switches navigate to the matching hash", () => {
  assert.equal(otherAuthPage("login"), "register");
  assert.equal(otherAuthPage("register"), "login");
  assert.equal(formatAppHash({ page: otherAuthPage("login") }), "#/register");
  assert.equal(formatAppHash({ page: otherAuthPage("register") }), "#/login");
  assert.equal(parseAppHash("#/register").page, "register");
  assert.equal(parseAppHash("#/login").page, "login");
  assert.match(authSource, /onNavigate\(\{ page: next \}\)/);
  assert.equal(authSource.includes("lockMode"), false);
  assert.equal(authSource.includes("with GitHub"), false);
  assert.equal(authSource.includes("with Google"), false);
  assert.equal(authSource.includes("auth-or"), false);
  assert.equal(appSource.includes("lockMode"), false);
});

test("navigation closes the mobile drawer without toggling it back open", () => {
  assert.equal(mobileMenuOpenAfterNavigation(), false);
  assert.equal(mobileMenuOpenAfterToggle(true), false);
  assert.equal(mobileMenuOpenAfterToggle(false), true);
  const reopen = [mobileMenuOpenAfterNavigation(), mobileMenuOpenAfterToggle].reduce(
    (open, update) => (typeof update === "function" ? update(open) : update),
    true,
  );
  assert.equal(reopen, true);
  assert.equal(layoutSource.includes("if (mobileMenuOpen) onToggleMenu()"), false);
  assert.match(layoutSource, /onClick=\{onToggleMenu\}/);
  assert.match(layoutSource, /aria-label=\{mobileMenuOpen \? "Close menu" : "Open menu"\}/);
  assert.match(layoutSource, /aria-label="Close navigation"/);
  assert.match(appSource, /setMobileMenuOpen\(mobileMenuOpenAfterNavigation\(\)\)/);
  const closeAt = appSource.indexOf("setMobileMenuOpen(mobileMenuOpenAfterNavigation())");
  const hashAt = appSource.indexOf("if (window.location.hash !== hash)");
  assert.equal(closeAt > 0 && closeAt < hashAt, true);
});

test("the mobile close control stays above the drawer", () => {
  const mobile = styleSource.slice(styleSource.indexOf("@media (max-width: 720px)"));
  const narrow = styleSource.slice(styleSource.indexOf("@media (max-width: 540px)"));
  assert.match(mobile, /\.sidebar \{[^}]*top: 76px/);
  assert.match(mobile, /\.topbar \{[^}]*z-index: 50/);
  assert.match(mobile, /\.menu-button \{ display: inline-grid; \}/);
  assert.match(narrow, /\.sidebar \{ top: 55px; \}/);
  assert.match(layoutSource, /Close menu/);
  assert.equal(mobile.includes("pointer-events: none"), false);
});

test("agent counts use the singular only for one agent", () => {
  assert.equal(agentCountLabel(0), "0 agents connected");
  assert.equal(agentCountLabel(1), "1 agent connected");
  assert.equal(agentCountLabel(2), "2 agents connected");
  assert.equal(agentCountLabel(null), "— agents connected");
  assert.match(pageSource, /agentCountLabel\(agentsPage\.page\?\.total\)/);
  assert.equal(pageSource.includes("agents connected. You decide"), false);
});

test("policy preview distinguishes loading, empty, ready, failed, and stale results", () => {
  const requested = "agent-b";
  assert.equal(presentPolicyPreview(beginPolicyPreview(requested), "agent-b", requested).status, "loading");
  assert.equal(agentRuleSummary("", { status: "loading" }), "Loading rules");

  const empty = settlePolicyPreview(beginPolicyPreview(requested), {
    active: true,
    identity: requested,
    pages: new Map([["agent-b", { items: [], page: { total: 0 } }]]),
  });
  assert.equal(presentPolicyPreview(empty, "agent-b", requested).status, "empty");
  assert.equal(agentRuleSummary("", presentPolicyPreview(empty, "agent-b", requested)), "No rules configured");

  const ready = settlePolicyPreview(beginPolicyPreview(requested), {
    active: true,
    identity: requested,
    pages: new Map([["agent-b", {
      items: [
        { id: "1", name: "Charge" },
        { id: "2", name: "Delete" },
        { id: "3", name: "Send" },
        { id: "4", name: "Hidden" },
      ],
      page: { total: 4 },
    }]]),
  });
  const populated = presentPolicyPreview(ready, "agent-b", requested);
  assert.equal(populated.status, "ready");
  assert.deepEqual(populated.items.map((item) => item.name), ["Charge", "Delete", "Send"]);
  assert.equal(populated.total, 4);

  const failed = settlePolicyPreview(ready, { active: true, identity: requested, error: new Error("offline") });
  assert.equal(presentPolicyPreview(failed, "agent-b", requested).status, "failed");
  assert.equal(agentRuleSummary("Billing assistant", populated), "Billing assistant");

  const stale = settlePolicyPreview(beginPolicyPreview("agent-b"), {
    active: true,
    identity: "agent-a",
    pages: new Map([["agent-a", { items: [{ id: "other", name: "Foreign" }], page: { total: 1 } }]]),
  });
  assert.equal(stale.identity, "agent-b");
  assert.equal(stale.status, "loading");
  assert.equal(presentPolicyPreview(stale, "agent-b", "agent-b").status, "loading");
  const inactive = settlePolicyPreview(beginPolicyPreview("agent-b"), {
    active: false,
    identity: "agent-b",
    pages: new Map([["agent-b", { items: [{ id: "late", name: "Late" }], page: { total: 1 } }]]),
  });
  assert.equal(presentPolicyPreview(inactive, "agent-b", "agent-b").status, "loading");
  assert.match(pageSource, /api\.listPolicies\(agent\.id, \{ limit: 3 \}\)/);
  assert.match(pageSource, /Rules are unavailable/);
  assert.match(pageSource, /No rules configured\. Unmatched requests are blocked\./);
});
