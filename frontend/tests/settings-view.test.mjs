import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  NOTIFICATION_PREFERENCES,
  THEME_MODES,
  accountPresentation,
  nextThemeMode,
} from "../src/app/settings-view.js";

const page = readFileSync(new URL("../src/app/pages.jsx", import.meta.url), "utf8");
const settings = page.slice(page.indexOf("function SignOutDialog"));

test("theme choices stay the three persisted modes", () => {
  assert.deepEqual(THEME_MODES.map((mode) => mode.id), ["light", "dark", "system"]);
  assert.equal(nextThemeMode("light", "ArrowRight"), "dark");
  assert.equal(nextThemeMode("light", "ArrowLeft"), "system");
  assert.equal(nextThemeMode("dark", "End"), "system");
  assert.equal(nextThemeMode("system", "Home"), "light");
  assert.equal(nextThemeMode("dark", "Enter"), null);
});

test("account details are shown only when the session actually has them", () => {
  assert.deepEqual(accountPresentation(null), {
    title: "Signed in",
    detail: "This session is active.",
    initials: "",
    hasIdentity: false,
  });
  assert.equal(accountPresentation({ name: "  ", email: "" }).title, "Signed in");
  assert.equal(accountPresentation({ name: "Ada Lovelace", email: "ada@example.com" }).title, "Ada Lovelace");
  assert.equal(accountPresentation({ name: "Ada Lovelace", email: "ada@example.com" }).detail, "ada@example.com");
  assert.equal(accountPresentation({ name: "Ada Lovelace" }).initials, "AL");
});

test("notification preferences stay local and the default policy stays read-only", () => {
  assert.deepEqual(NOTIFICATION_PREFERENCES.map((item) => item[1]), ["Approval requests", "Blocked actions", "Daily summary"]);
  assert.deepEqual(NOTIFICATION_PREFERENCES.map((item) => item[0]), ["permission", "blocked", "summary"]);
  assert.match(settings, /Notification preferences/);
  assert.match(settings, /Manage your browser-local preferences/);
  assert.match(settings, /Preferences are saved locally in this browser\. Email, push notifications and daily summary delivery are not currently supported\./);
  assert.match(settings, /Manage your current session\./);
  assert.match(settings, /Block by default/);
  assert.equal(settings.includes("no profile endpoint"), false);
  assert.equal(settings.includes("default-rule-segmented"), false);
  assert.equal(settings.includes("Sign out?"), true);
  assert.match(settings, /onConfirm=\{confirmSignOut\}/);
  assert.match(settings, /await onLogout\(\)/);
  assert.match(settings, /onCancel=\{cancelSignOut\}/);
});
