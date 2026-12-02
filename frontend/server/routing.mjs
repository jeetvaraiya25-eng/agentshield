// Local model of the documented Vercel rewrite. The first matching rule is
// applied once. This does not execute Vercel's platform.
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
