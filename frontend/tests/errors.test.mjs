import assert from "node:assert/strict";
import test from "node:test";
import { ApiError, clearCsrf, currentCsrf, readCsrfCookie, rememberCsrf, sendRequest } from "../src/services/api.js";
import { messageFromPayload } from "../src/services/errors.js";

test("validation details are summarized without rejected input", () => {
  const message = messageFromPayload({
    detail: [{ loc: ["body", "password"], msg: "The value is too short.", type: "string_too_short", input: "secret-value" }],
  }, 422);
  assert.match(message, /password: The value is too short/);
  assert.equal(message.includes("secret-value"), false);
});

test("rate limits keep Retry-After and mutations are not retried", async () => {
  let healthCalls = 0;
  let mutationCalls = 0;
  const fetchImpl = async (url) => {
    if (String(url).endsWith("/health")) {
      healthCalls += 1;
      return new Response(JSON.stringify({ status: "ok" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    mutationCalls += 1;
    return new Response(JSON.stringify({ detail: "Too many requests. Try again later." }), {
      status: 429,
      headers: { "content-type": "application/json", "retry-after": "7" },
    });
  };
  await assert.rejects(
    () => sendRequest("/agents", { method: "POST", body: { name: "A" }, csrf: true }, { fetchImpl, csrfToken: "csrf-token" }),
    (error) => error instanceof ApiError && error.status === 429 && error.retryAfter === "7" && error.uncertain === false && error.waking === false,
  );
  assert.equal(healthCalls, 1);
  assert.equal(mutationCalls, 1);
});

test("conflicts and uncertain responses stay distinct", async () => {
  const conflict = messageFromPayload({ detail: "This approval has already been decided." }, 409);
  assert.match(conflict, /already been decided/);
  const uncertain = messageFromPayload({ detail: "The database could not complete the request." }, 503);
  assert.match(uncertain, /database could not complete/);
  let mutationCalls = 0;
  await assert.rejects(
    () => sendRequest("/approvals/1/decision", { method: "POST", body: { status: "approved" }, csrf: true }, {
      csrfToken: "csrf-token",
      fetchImpl: async (url) => {
        if (String(url).endsWith("/health")) {
          return new Response(JSON.stringify({ status: "ok" }), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        mutationCalls += 1;
        return new Response(JSON.stringify({ detail: "The execution outcome is uncertain and will not be retried." }), {
          status: 503,
          headers: { "content-type": "application/json" },
        });
      },
    }),
    (error) => error.uncertain === true && error.status === 503 && error.waking === false && /uncertain/.test(error.message) && !/succeeded/.test(error.message),
  );
  assert.equal(mutationCalls, 1);
});

test("a health failure does not submit a mutation and invalid credentials stay distinct", async () => {
  let calls = 0;
  await assert.rejects(
    () => sendRequest("/auth/login", { method: "POST", body: { email: "person@example.com", password: "wrong-password" } }, {
      fetchImpl: async () => {
        calls += 1;
        return new Response(JSON.stringify({ detail: "unavailable" }), {
          status: 503,
          headers: { "content-type": "application/json" },
        });
      },
    }),
    (error) => error.waking === true && error.uncertain === false && /Nothing was submitted/.test(error.message),
  );
  assert.equal(calls, 1);

  let loginCalls = 0;
  await assert.rejects(
    () => sendRequest("/auth/login", { method: "POST", body: { email: "person@example.com", password: "wrong-password" } }, {
      fetchImpl: async (url) => {
        if (String(url).endsWith("/health")) {
          return new Response(JSON.stringify({ status: "ok" }), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        loginCalls += 1;
        return new Response(JSON.stringify({ detail: "Invalid email or password." }), {
          status: 401,
          headers: { "content-type": "application/json" },
        });
      },
    }),
    (error) => error.status === 401 && error.waking === false && error.uncertain === false && !error.message.includes("wrong-password") && !/Nothing was submitted/.test(error.message),
  );
  assert.equal(loginCalls, 1);
});

test("a timed-out read does not become a submitted mutation", async () => {
  let calls = 0;
  await assert.rejects(
    () => sendRequest("/auth/login", { method: "POST", body: { email: "person@example.com", password: "wrong-password" } }, {
      timeoutMs: 20,
      fetchImpl: (_url, init) => {
        calls += 1;
        return new Promise((_resolve, reject) => {
          init.signal.addEventListener("abort", () => reject(init.signal.reason));
        });
      },
    }),
    (error) => error.waking === true && error.uncertain === false && /Nothing was submitted/.test(error.message),
  );
  assert.equal(calls, 1);
});

test("a failed read is not described as a cold start and is not retried", async () => {
  let calls = 0;
  await assert.rejects(
    () => sendRequest("/agents", {}, {
      timeoutMs: 20,
      fetchImpl: (_url, init) => {
        calls += 1;
        return new Promise((_resolve, reject) => {
          init.signal.addEventListener("abort", () => reject(init.signal.reason));
        });
      },
    }),
    (error) => error instanceof ApiError && error.status === 0 && error.waking === false && error.uncertain === false && /timed out/i.test(error.message) && !/waking/i.test(error.message),
  );
  assert.equal(calls, 1);

  await assert.rejects(
    () => sendRequest("/audit", {}, {
      fetchImpl: async () => {
        throw new TypeError("Failed to fetch");
      },
    }),
    (error) => error.waking === false && error.uncertain === false && /could not be reached/i.test(error.message) && !/waking/i.test(error.message),
  );

  await assert.rejects(
    () => sendRequest("/audit", {}, {
      fetchImpl: async () => new Response(null, { status: 401 }),
    }),
    (error) => error.status === 401 && error.waking === false && error.uncertain === false && /session has ended/i.test(error.message) && !/waking/i.test(error.message),
  );

  await assert.rejects(
    () => sendRequest("/audit", {}, {
      fetchImpl: async () => new Response(null, { status: 503 }),
    }),
    (error) => error.status === 503 && error.waking === false && error.uncertain === false && /unavailable/i.test(error.message) && !/waking/i.test(error.message),
  );
});

test("a mutation that may have completed stays uncertain and is not retried", async () => {
  let mutationCalls = 0;
  await assert.rejects(
    () => sendRequest("/approvals/1/decision", { method: "POST", body: { status: "approved" }, csrf: true }, {
      csrfToken: "csrf-token",
      fetchImpl: async (url) => {
        if (String(url).endsWith("/health")) {
          return new Response(JSON.stringify({ status: "ok" }), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        mutationCalls += 1;
        return new Response(null, { status: 503 });
      },
    }),
    (error) => error.uncertain === true && error.waking === false && error.status === 503 && /uncertain/i.test(error.message) && !/succeeded/i.test(error.message),
  );
  assert.equal(mutationCalls, 1);

  const specific = messageFromPayload({ detail: "The database could not complete the request." }, 503, { mutating: true });
  assert.match(specific, /database could not complete/);
  assert.equal(/waking/i.test(messageFromPayload(null, 503)), false);
});

test("csrf is kept in memory or the readable cookie, not local storage", () => {
  clearCsrf();
  assert.equal(readCsrfCookie("agentshield_csrf=from-cookie; other=1"), "from-cookie");
  assert.equal(currentCsrf(), "");
  rememberCsrf("from-login");
  assert.equal(currentCsrf(), "from-login");
  clearCsrf();
  assert.equal(globalThis.localStorage, undefined);
});
