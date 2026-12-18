import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import test from "node:test";
import handler from "../api/index.js";
import { backendPath, cookieForFrontend, productionOrigin, proxyRequest } from "../server/proxy.mjs";
import { echoedPublicUrl, emulateIncomingRoute } from "../server/routing.mjs";
import { FUNCTION_MAX_DURATION_SECONDS } from "../server/timeouts.mjs";

test("unsafe paths and destinations are rejected", () => {
  assert.throws(() => backendPath("http://browser.example/api/%2e%2e/secret"));
  assert.throws(() => backendPath("http://browser.example/api/../secret"));
  assert.equal(backendPath("http://browser.example/api/approvals?status=pending&limit=50"), "/approvals?status=pending&limit=50");
  assert.throws(() => productionOrigin("http://evil.example"));
  assert.throws(() => productionOrigin("http://127.0.0.1:8000"));
  assert.throws(() => productionOrigin("https://user:password@example.com"));
  assert.equal(productionOrigin("https://api.example.com"), "https://api.example.com");
  assert.equal(
    backendPath("http://browser.example/api/approvals?status=pending&status=closed&limit=50"),
    "/approvals?status=pending&status=closed&limit=50",
  );
  assert.equal(backendPath("http://browser.example/api/auth/login"), "/auth/login");
  assert.equal(backendPath("http://browser.example/api/approvals/approval-1/decision"), "/approvals/approval-1/decision");
  assert.equal(backendPath("http://browser.example/api/actions/action-1/explain"), "/actions/action-1/explain");
  assert.throws(() => backendPath("http://browser.example/api/index?path=/auth/login"));
  assert.throws(() => backendPath("http://browser.example/api"));
});

test("the proxy forwards one request and preserves separate cookies and page headers", async () => {
  let calls = 0;
  const server = createServer((request, response) => {
    calls += 1;
    assert.equal(request.url, "/approvals?status=pending&limit=50");
    assert.equal(request.headers.cookie, "agentshield_session=session");
    assert.equal(request.headers["x-csrf-token"], "csrf-token");
    assert.equal(request.headers.authorization, undefined);
    response.writeHead(200, [
      ["content-type", "application/json"],
      ["set-cookie", "agentshield_session=session; HttpOnly; Secure; Path=/; SameSite=Lax; Max-Age=3600; Domain=api.example.com"],
      ["set-cookie", "agentshield_csrf=csrf-token; Path=/; SameSite=Lax; Expires=Wed, 21 Oct 2026 07:28:00 GMT"],
      ["retry-after", "9"],
      ["x-total-count", "4"],
      ["x-limit", "50"],
      ["x-offset", "0"],
      ["x-next-cursor", "next-page"],
    ]);
    response.end(JSON.stringify([{ id: "approval-1" }]));
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  try {
    const response = await proxyRequest(new Request(`http://browser.example/api/approvals?status=pending&limit=50`, {
      headers: {
        cookie: "agentshield_session=session",
        "x-csrf-token": "csrf-token",
        "x-upstream": "https://evil.example",
      },
    }), { origin: `http://127.0.0.1:${port}` });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.equal(response.headers.get("retry-after"), "9");
    assert.equal(response.headers.get("x-total-count"), "4");
    assert.equal(response.headers.get("x-limit"), "50");
    assert.equal(response.headers.get("x-offset"), "0");
    assert.equal(response.headers.get("x-next-cursor"), "next-page");
    const cookies = response.headers.getSetCookie();
    assert.equal(cookies.length, 2);
    assert.match(cookies[0], /HttpOnly/);
    assert.match(cookies[0], /Secure/);
    assert.match(cookies[0], /SameSite=Lax/);
    assert.match(cookies[0], /Path=\//);
    assert.match(cookies[0], /Max-Age=3600/);
    assert.equal(/domain=/i.test(cookies[0]), false);
    assert.match(cookies[1], /Expires=/);
    assert.equal(cookieForFrontend(cookies[1]).includes("Domain"), false);
    assert.equal(calls, 1);
  } finally {
    await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  }
});

test("redirects are not followed and failed mutations are not retried", async () => {
  let calls = 0;
  const server = createServer((request, response) => {
    calls += 1;
    response.writeHead(302, { location: "https://evil.example/steal" });
    response.end();
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  try {
    const response = await proxyRequest(new Request("http://browser.example/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "person@example.com", password: "not-logged" }),
    }), { origin: `http://127.0.0.1:${port}` });
    assert.equal(response.status, 502);
    assert.equal(response.headers.get("location"), null);
    const payload = await response.json();
    assert.match(payload.detail, /uncertain/);
    assert.equal(calls, 1);
  } finally {
    await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  }
});

test("the documented rewrite keeps the captured API path ahead of the SPA fallback", () => {
  const config = JSON.parse(readFileSync(new URL("../vercel.json", import.meta.url), "utf8"));
  const capture = config.rewrites.find((rule) => String(rule.destination).includes("__agentshield_route"));
  const spaRule = config.rewrites.find((rule) => rule.destination === "/index.html");
  assert.ok(capture);
  assert.equal(capture.destination, "/api/index?__agentshield_route=:route");
  assert.match(capture.source, /index/);
  assert.ok(config.rewrites.indexOf(capture) < config.rewrites.indexOf(spaRule));
  assert.equal(config.functions["api/index.js"].maxDuration, FUNCTION_MAX_DURATION_SECONDS);
  assert.equal(emulateIncomingRoute("/api/auth/login").route, "auth/login");
  assert.equal(emulateIncomingRoute("/api/approvals/approval-1/decision").route, "approvals/approval-1/decision");
  assert.equal(emulateIncomingRoute("/api/actions/action-1/explain").route, "actions/action-1/explain");
  assert.equal(emulateIncomingRoute("/api/index").route, null);
  assert.equal(emulateIncomingRoute("/assets/index-app.js").target, "static");
  assert.equal(emulateIncomingRoute("/settings").target, "spa");
  assert.equal(
    backendPath("http://browser.example/api/index?__agentshield_route=approvals/approval-1/decision&status=pending&status=closed"),
    "/approvals/approval-1/decision?status=pending&status=closed",
  );
  assert.equal(
    backendPath("http://browser.example/api/index?__agentshield_route=actions%2Faction-1%2Fexplain"),
    "/actions/action-1/explain",
  );
  assert.throws(() => backendPath("http://browser.example/api/index?__agentshield_route=auth/login&__agentshield_route=agents"));
  assert.throws(() => backendPath("http://browser.example/api/auth/login?__agentshield_route=agents"));
  assert.throws(() => backendPath("http://browser.example/api/index?__agentshield_route=%2e%2e/secret"));
  assert.throws(() => backendPath("http://browser.example/api/index"));
  const routed = new URL("http://browser.example/api/auth/login?path=/secret");
  assert.equal(emulateIncomingRoute(routed.pathname).route, "auth/login");
  assert.equal(backendPath(routed.href).startsWith("/auth/login?"), true);
  assert.equal(backendPath(routed.href).includes("/secret"), false);
});

test("a public path keeps its endpoint when the rewrite echoes that same path", async () => {
  assert.equal(backendPath(echoedPublicUrl("/api/health")), "/health");
  assert.equal(backendPath(echoedPublicUrl("/api/ready")), "/ready");
  assert.equal(backendPath(echoedPublicUrl("/api/dashboard")), "/dashboard");
  assert.equal(backendPath(echoedPublicUrl("/api/agents")), "/agents");
  assert.equal(backendPath(echoedPublicUrl("/api/approvals")), "/approvals");
  assert.equal(backendPath(echoedPublicUrl("/api/audit-logs")), "/audit-logs");
  assert.equal(
    backendPath(echoedPublicUrl("/api/approvals", "?status=pending&status=closed&limit=50&cursor=abc")),
    "/approvals?status=pending&status=closed&limit=50&cursor=abc",
  );
  assert.equal(backendPath(echoedPublicUrl("/api/actions/action-1/explain")), "/actions/action-1/explain");
  assert.equal(
    backendPath("http://browser.example/api/health?__agentshield_route=health&__agentshield_route=health"),
    "/health",
  );
  assert.throws(() => backendPath(echoedPublicUrl("/api/not-a-route")), (error) => error.status === 404);
  assert.throws(() => backendPath(echoedPublicUrl("/api/health", "?__agentshield_route=dashboard")), (error) => error.status === 400);
  assert.throws(() => backendPath("http://browser.example/api/health?__agentshield_route=health&__agentshield_route=dashboard"));
  assert.throws(() => backendPath("http://browser.example/api/index?__agentshield_route=health&__agentshield_route=health"));
  let calls = 0;
  const response = await proxyRequest(new Request(echoedPublicUrl("/api/actions/action-1/explain"), { method: "POST" }), {
    origin: "https://api.example.com",
    fetchImpl: async (url, init) => {
      calls += 1;
      assert.equal(url, "https://api.example.com/actions/action-1/explain");
      assert.equal(init.method, "POST");
      assert.equal(init.body, undefined);
      return new Response(JSON.stringify({ explanation_source: "deterministic_fallback" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    },
  });
  assert.equal(calls, 1);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  const blocked = await proxyRequest(new Request(echoedPublicUrl("/api/health", "?__agentshield_route=dashboard")), {
    origin: "https://api.example.com",
    fetchImpl: async () => {
      throw new Error("the conflicting route reached the upstream");
    },
  });
  assert.equal(blocked.status, 400);
  const method = await proxyRequest(new Request(echoedPublicUrl("/api/health"), { method: "PUT" }), {
    origin: "https://api.example.com",
    fetchImpl: async () => {
      throw new Error("the unsupported method reached the upstream");
    },
  });
  assert.equal(method.status, 405);
});

test("the handler export forwards nested routes and separate cookies to the fixed origin", async () => {
  const previousOrigin = process.env.AGENTSHIELD_API_ORIGIN;
  const previousFetch = globalThis.fetch;
  let calls = 0;
  const server = createServer((request, response) => {
    calls += 1;
    assert.equal(request.url, "/auth/login?next=dashboard");
    response.writeHead(200, [
      ["content-type", "application/json"],
      ["set-cookie", "agentshield_session=session; HttpOnly; Secure; Path=/; SameSite=Lax; Max-Age=3600; Domain=api.example.com"],
      ["set-cookie", "agentshield_csrf=csrf-token; Path=/; SameSite=Lax; Expires=Wed, 21 Oct 2026 07:28:00 GMT"],
      ["x-total-count", "2"],
    ]);
    response.end(JSON.stringify({ user: { name: "Preview User" } }));
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  process.env.AGENTSHIELD_API_ORIGIN = "https://api.example.com";
  globalThis.fetch = (url, init) => {
    const target = new URL(url);
    assert.equal(target.origin, "https://api.example.com");
    return previousFetch(`http://127.0.0.1:${port}${target.pathname}${target.search}`, init);
  };
  try {
    const response = await handler.fetch(new Request("http://browser.example/api/auth/login?next=dashboard", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        cookie: "agentshield_session=session",
        "x-csrf-token": "csrf-token",
        "x-upstream": "https://evil.example",
      },
      body: JSON.stringify({ email: "person@example.com", password: "not-logged" }),
    }));
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("x-total-count"), "2");
    assert.equal(response.headers.get("cache-control"), "no-store");
    const cookies = response.headers.getSetCookie();
    assert.equal(cookies.length, 2);
    assert.match(cookies[0], /HttpOnly/);
    assert.match(cookies[0], /Secure/);
    assert.match(cookies[0], /SameSite=Lax/);
    assert.match(cookies[0], /Path=\//);
    assert.match(cookies[0], /Max-Age=3600/);
    assert.equal(/domain=/i.test(cookies[0]), false);
    assert.match(cookies[1], /Expires=/);
    assert.equal(calls, 1);
    const entry = await handler.fetch(new Request("http://browser.example/api/index?path=https://evil.example"));
    assert.equal(entry.status, 404);
    const methodRejected = await proxyRequest(new Request("http://browser.example/api/auth/login", { method: "PUT" }), {
      origin: "http://127.0.0.1:9",
      fetchImpl: () => {
        calls += 1;
        return new Response(null, { status: 200 });
      },
    });
    assert.equal(methodRejected.status, 405);
    const typeRejected = await proxyRequest(new Request("http://browser.example/api/auth/login", {
      method: "POST",
      headers: { "content-type": "text/plain" },
      body: "x",
    }), {
      origin: "http://127.0.0.1:9",
      fetchImpl: () => {
        calls += 1;
        return new Response(null, { status: 200 });
      },
    });
    assert.equal(typeRejected.status, 415);
    assert.equal(calls, 1);
    const emptyBody = await proxyRequest(new Request("http://browser.example/api/actions/action-1/explain", { method: "POST" }), {
      origin: "http://127.0.0.1:9",
      fetchImpl: async (_url, init) => {
        calls += 1;
        assert.equal(init.body, undefined);
        return new Response(JSON.stringify({ explanation_source: "deterministic_fallback" }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      },
    });
    assert.equal(emptyBody.status, 200);
    assert.equal(calls, 2);
  } finally {
    if (previousOrigin === undefined) delete process.env.AGENTSHIELD_API_ORIGIN;
    else process.env.AGENTSHIELD_API_ORIGIN = previousOrigin;
    globalThis.fetch = previousFetch;
    await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  }
});

test("empty mutation bodies stay empty and body limits follow the bytes received", async () => {
  let calls = 0;
  const seen = [];
  const fetchImpl = async (_url, init) => {
    calls += 1;
    seen.push(init.body);
    return new Response(JSON.stringify({ ok: true }), { status: 200, headers: { "content-type": "application/json" } });
  };
  const origin = "http://127.0.0.1:9";
  const empty = await proxyRequest(new Request("http://browser.example/api/agents/agent-1/credentials", {
    method: "POST",
    headers: { "content-length": "4096" },
  }), { origin, fetchImpl });
  assert.equal(empty.status, 200);
  assert.equal(seen[0], undefined);
  const malformed = await proxyRequest(new Request("http://browser.example/api/policies", {
    method: "POST",
    headers: { "content-type": "application/json", "content-length": "1" },
    body: "{",
  }), { origin, fetchImpl });
  assert.equal(malformed.status, 200);
  assert.equal(new TextDecoder().decode(seen[1]), "{");
  const unsupported = await proxyRequest(new Request("http://browser.example/api/policies", {
    method: "PATCH",
    headers: { "content-type": "application/xml" },
    body: "<policy/>",
  }), { origin, fetchImpl });
  assert.equal(unsupported.status, 415);
  const oversized = new Uint8Array(64 * 1024 + 1);
  const tooLarge = await proxyRequest(new Request("http://browser.example/api/policies", {
    method: "POST",
    headers: { "content-type": "application/json", "content-length": "2" },
    body: oversized,
  }), { origin, fetchImpl });
  assert.equal(tooLarge.status, 413);
  assert.equal(calls, 2);
});

test("an upstream timeout is returned once and remains uncertain", async () => {
  let calls = 0;
  const response = await proxyRequest(new Request("http://browser.example/api/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: "{}",
  }), {
    origin: "http://127.0.0.1:9",
    timeoutMs: 20,
    fetchImpl: (_url, init) => new Promise((_resolve, reject) => {
      calls += 1;
      init.signal.addEventListener("abort", () => reject(init.signal.reason));
    }),
  });
  assert.equal(response.status, 502);
  assert.match((await response.json()).detail, /uncertain/);
  assert.equal(calls, 1);
});
