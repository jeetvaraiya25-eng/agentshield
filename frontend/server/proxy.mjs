import { PROXY_TIMEOUT_MS } from "./timeouts.mjs";

const METHODS = new Set(["GET", "POST", "PATCH", "DELETE"]);
const SEGMENT = /^[A-Za-z0-9_-]{1,80}$/;
const ROOTS = new Set(["health", "ready", "auth", "dashboard", "agents", "policies", "actions", "approvals", "audit-logs"]);
const FUNCTION_ENTRY = new Set(["/api", "/api/", "/api/index", "/api/index/"]);
const ROUTE_PARAM = "__agentshield_route";
const BODY_LIMIT = 64 * 1024;
const RESPONSE_LIMIT = 1024 * 1024;
const SAFE_TYPES = new Set(["application/json", "text/plain"]);
const PASSTHROUGH = ["retry-after", "x-total-count", "x-limit", "x-offset", "x-next-cursor"];

export class ProxyError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export function parseFixedOrigin(value) {
  if (typeof value !== "string" || !value || value.trim() !== value) {
    throw new ProxyError(500, "The API origin is not configured.");
  }
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new ProxyError(500, "The API origin is not configured.");
  }
  if (url.username || url.password || url.search || url.hash || (url.pathname !== "/" && url.pathname !== "")) {
    throw new ProxyError(500, "The API origin is not configured.");
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new ProxyError(500, "The API origin is not configured.");
  }
  return url.origin;
}

export function developmentOrigin(value = process.env.AGENTSHIELD_DEV_API_ORIGIN || "http://127.0.0.1:8000") {
  const origin = parseFixedOrigin(value);
  const host = new URL(origin).hostname;
  if (host !== "127.0.0.1" && host !== "localhost") {
    throw new ProxyError(500, "The development API proxy only accepts a local backend.");
  }
  return origin;
}

export function productionOrigin(value = process.env.AGENTSHIELD_API_ORIGIN) {
  const origin = parseFixedOrigin(value);
  if (new URL(origin).protocol !== "https:") {
    throw new ProxyError(500, "The API origin is not configured.");
  }
  return origin;
}

function reservedRoutes(url) {
  const raw = url.search.startsWith("?") ? url.search.slice(1) : "";
  if (!raw) return [];
  const values = [];
  for (const part of raw.split("&").filter(Boolean)) {
    const separator = part.indexOf("=");
    const keyText = separator === -1 ? part : part.slice(0, separator);
    const valueText = separator === -1 ? "" : part.slice(separator + 1);
    let key;
    try {
      key = decodeURIComponent(keyText.replace(/\+/g, " "));
    } catch {
      throw new ProxyError(400, "The API route was rejected.");
    }
    if (key !== ROUTE_PARAM) continue;
    if (/%(?!2f)/i.test(valueText)) throw new ProxyError(400, "The API route was rejected.");
    try {
      values.push(decodeURIComponent(valueText.replace(/\+/g, " ")));
    } catch {
      throw new ProxyError(400, "The API route was rejected.");
    }
  }
  return values;
}

function validatedSegments(route) {
  if (!route || route.startsWith("/") || route.endsWith("/") || route.includes("\\") || route.includes("//") || route.includes("..")) {
    throw new ProxyError(400, "The API route was rejected.");
  }
  const segments = route.split("/");
  if (segments.length < 1 || segments.length > 6 || !segments.every((part) => SEGMENT.test(part))) {
    throw new ProxyError(400, "The API route was rejected.");
  }
  if (!ROOTS.has(segments[0])) throw new ProxyError(404, "The API route was not found.");
  return segments;
}

export function backendPath(requestUrl) {
  const url = new URL(requestUrl);
  const raw = url.pathname;
  const routes = reservedRoutes(url);
  const entry = FUNCTION_ENTRY.has(raw) || raw.startsWith("/api/index/");
  const params = new URLSearchParams(url.search);
  params.delete(ROUTE_PARAM);
  const query = params.toString();
  let segments;
  if (entry) {
    if (routes.length === 0) throw new ProxyError(404, "The API route was not found.");
    if (routes.length !== 1) throw new ProxyError(400, "The API route was rejected.");
    segments = validatedSegments(routes[0]);
  } else {
    if (raw !== "/api" && !raw.startsWith("/api/")) throw new ProxyError(404, "The API route was not found.");
    if (raw.includes("%") || raw.includes("\\") || raw.includes("//")) {
      throw new ProxyError(400, "The API route was rejected.");
    }
    const fromPath = (raw.slice("/api".length) || "/").split("/").filter(Boolean).join("/");
    // A rewrite may leave this pathname in place and also append the same
    // route as a query value. Any different value would select another endpoint.
    if (routes.some((route) => route !== fromPath)) throw new ProxyError(400, "The API route was rejected.");
    segments = validatedSegments(fromPath);
  }
  return `/${segments.join("/")}${query ? `?${query}` : ""}`;
}

export function cookieForFrontend(header) {
  return header
    .split(";")
    .map((part) => part.trim())
    .filter((part) => part && !/^domain=/i.test(part))
    .join("; ");
}

function jsonResponse(status, detail) {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}

function headerValue(request, name, limit) {
  const value = request.headers.get(name);
  if (!value) return "";
  if (value.length > limit) throw new ProxyError(400, "The request headers are invalid.");
  return value;
}

export async function proxyRequest(request, options) {
  const fetchImpl = options.fetchImpl || fetch;
  try {
    const origin = parseFixedOrigin(options.origin);
    if (!METHODS.has(request.method)) return jsonResponse(405, "This method is not supported.");
    const path = backendPath(request.url);
    const headers = new Headers();
    const cookie = headerValue(request, "cookie", 8192);
    const authorization = headerValue(request, "authorization", 4096);
    const csrf = headerValue(request, "x-csrf-token", 512);
    if (cookie) headers.set("cookie", cookie);
    if (authorization) headers.set("authorization", authorization);
    if (csrf) headers.set("x-csrf-token", csrf);
    let body;
    if (request.method === "POST" || request.method === "PATCH") {
      const contentType = headerValue(request, "content-type", 200).split(";")[0].trim().toLowerCase();
      const bytes = new Uint8Array(await request.arrayBuffer());
      if (bytes.byteLength === 0 && !contentType) {
        body = undefined;
      } else if (contentType !== "application/json") {
        return jsonResponse(415, "This request format is not supported.");
      } else {
        if (bytes.byteLength > BODY_LIMIT) return jsonResponse(413, "The request is too large.");
        headers.set("content-type", "application/json");
        body = bytes;
      }
    }
    const upstream = await fetchImpl(`${origin}${path}`, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      signal: AbortSignal.timeout(options.timeoutMs || PROXY_TIMEOUT_MS),
    });
    if (upstream.status >= 300 && upstream.status < 400) {
      return jsonResponse(502, "The API redirect was not followed. The outcome is uncertain.");
    }
    const responseHeaders = new Headers({ "cache-control": "no-store" });
    for (const name of PASSTHROUGH) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    const cookies = typeof upstream.headers.getSetCookie === "function" ? upstream.headers.getSetCookie() : [];
    for (const cookieHeader of cookies) responseHeaders.append("set-cookie", cookieForFrontend(cookieHeader));
    if (upstream.status === 204) return new Response(null, { status: 204, headers: responseHeaders });
    const type = (upstream.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    if (type && !SAFE_TYPES.has(type)) return jsonResponse(502, "The API returned an unsupported response.");
    const payload = new Uint8Array(await upstream.arrayBuffer());
    if (payload.byteLength > RESPONSE_LIMIT) return jsonResponse(502, "The API response was too large.");
    if (type) responseHeaders.set("content-type", type);
    return new Response(payload, { status: upstream.status, headers: responseHeaders });
  } catch (error) {
    if (error instanceof ProxyError) return jsonResponse(error.status, error.message);
    return jsonResponse(502, "The API could not be reached. The outcome is uncertain.");
  }
}
