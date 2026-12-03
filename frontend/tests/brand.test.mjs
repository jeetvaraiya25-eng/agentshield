import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../", import.meta.url);
const read = (path) => readFileSync(new URL(path, root), "utf8");
const layout = read("src/components/Layout.jsx");
const logo = read("src/components/BrandLogo.jsx");
const html = read("index.html");

test("the sidebar uses the shield lockup and a session account menu", () => {
  assert.match(layout, /<BrandLogo size=\{30\} \/>/);
  assert.equal(layout.includes("AgentShield workspace"), false);
  assert.match(layout, /Your account/);
  assert.match(layout, /Signed in/);
  assert.match(layout, /Account settings/);
  assert.match(layout, /Appearance/);
  assert.match(layout, /await onLogout\(\)/);
  assert.equal(layout.includes("localStorage"), false);
  assert.match(logo, /shield\.webp/);
  assert.equal(logo.includes("http"), false);
});

test("browser branding points at the compact shield", () => {
  assert.match(html, /favicon\.ico/);
  assert.match(html, /favicon\.svg/);
  assert.match(html, /favicon-32\.png/);
  assert.match(html, /favicon-16\.png/);
  const icon = read("public/favicon.svg");
  assert.equal(icon.includes("#3DDC97"), false);
  assert.equal(icon.includes("#F0B429"), false);
  assert.equal(icon.includes("#FF5D6C"), false);
  assert.equal(html.includes("<title>AgentShield</title>"), true);
  for (const path of [
    "public/favicon.ico",
    "public/favicon.svg",
    "public/favicon-16.png",
    "public/favicon-32.png",
    "src/assets/brand/shield.webp",
    "src/assets/brand/shield.png",
    "src/assets/brand/logo-full.webp",
    "src/assets/brand/logo-horizontal.webp",
    "src/assets/brand/source/agentshield-logo-source.png",
  ]) {
    assert.equal(existsSync(new URL(path, root)), true, path);
  }
});
