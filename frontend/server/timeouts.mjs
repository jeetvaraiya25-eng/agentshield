// Hobby functions can run for at most 300 seconds. These values stay inside that
// limit while leaving the function time to return its own timeout response.
export const PROXY_TIMEOUT_MS = 90_000;
export const BROWSER_TIMEOUT_MS = 100_000;
export const FUNCTION_MAX_DURATION_SECONDS = 120;
