import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { developmentOrigin, proxyRequest } from "./server/proxy.mjs";

function apiProxy() {
  const env = loadEnv(process.env.NODE_ENV === "production" ? "production" : "development", process.cwd(), "AGENTSHIELD_");
  const origin = developmentOrigin(env.AGENTSHIELD_DEV_API_ORIGIN || process.env.AGENTSHIELD_DEV_API_ORIGIN);
  return {
    name: "agentshield-api-proxy",
    configureServer(server) {
      server.middlewares.use(async (request, response, next) => {
        if (!request.url?.startsWith("/api")) return next();
        await writeProxy(request, response, origin);
      });
    },
    configurePreviewServer(server) {
      server.middlewares.use(async (request, response, next) => {
        if (!request.url?.startsWith("/api")) return next();
        await writeProxy(request, response, origin);
      });
    },
  };
}

async function writeProxy(request, response, origin) {
  const host = request.headers.host || "127.0.0.1";
  const url = new URL(request.url, `http://${host}`);
  const method = request.method || "GET";
  const headers = new Headers();
  for (const name of ["cookie", "authorization", "content-type", "x-csrf-token"]) {
    const value = request.headers[name];
    if (typeof value === "string") headers.set(name, value);
  }
  let body;
  if (method === "POST" || method === "PATCH") body = await readBody(request);
  let upstream;
  try {
    upstream = await proxyRequest(new Request(url, { method, headers, body, duplex: body ? "half" : undefined }), { origin });
  } catch {
    response.statusCode = 413;
    response.setHeader("content-type", "application/json");
    response.setHeader("cache-control", "no-store");
    response.end(JSON.stringify({ detail: "The request is too large." }));
    return;
  }
  response.statusCode = upstream.status;
  const cookies = upstream.headers.getSetCookie?.() || [];
  if (cookies.length) response.setHeader("set-cookie", cookies);
  upstream.headers.forEach((value, key) => {
    if (key !== "set-cookie") response.setHeader(key, value);
  });
  response.end(Buffer.from(await upstream.arrayBuffer()));
}

function readBody(request) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    request.on("data", (chunk) => {
      size += chunk.length;
      if (size > 64 * 1024) {
        reject(new Error("body_limit"));
        request.destroy();
        return;
      }
      chunks.push(chunk);
    });
    request.on("end", () => resolve(Buffer.concat(chunks)));
    request.on("error", reject);
  });
}

export default defineConfig({
  plugins: [react(), apiProxy()],
});
