// Local models of the rewrite file. Neither function executes Vercel's platform.
// emulateIncomingRoute is the destination shape. echoedPublicUrl is the shape
// confirmed in production: the original pathname stays, and the destination
// query is added beside the caller's query.
export function emulateIncomingRoute(pathname) {
  if (pathname === "/api" || pathname === "/api/") {
    return { target: "function", entry: "/api/index", route: "" };
  }
  if (pathname.startsWith("/api/")) {
    const route = pathname.slice("/api/".length);
    if (route === "index" || route.startsWith("index/")) {
      return { target: "function", entry: "/api/index", route: null };
    }
    return { target: "function", entry: "/api/index", route };
  }
  if (pathname === "/assets" || pathname.startsWith("/assets/")) {
    return { target: "static", pathname };
  }
  return { target: "spa", pathname: "/index.html" };
}

export function echoedPublicUrl(pathname, search = "") {
  const url = new URL(pathname, "http://browser.example");
  const incoming = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  for (const [key, value] of incoming) url.searchParams.append(key, value);
  if (pathname.startsWith("/api/")) {
    const route = pathname.slice("/api/".length);
    if (route && route !== "index" && !route.startsWith("index/")) url.searchParams.append("__agentshield_route", route);
  }
  return url.href;
}
