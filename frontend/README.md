# AgentShield frontend

The dashboard is a React application built with Vite. It reads and changes data through the existing AgentShield HTTP API; it does not ship mock records. The browser calls the same-origin `/api` route. It does not call the API host directly.

## Local development

1. Install Node.js 22.12 or newer for local builds. Vite 8.4.1 accepts `^20.19.0 || >=22.12.0`. The intended Vercel runtime is Node.js 24.x, set in `package.json` `engines.node`. Tests on this machine may run on a newer local Node.js and do not by themselves prove the Node.js 24 runtime.
2. From this directory, run `npm ci`.
3. Start the local backend on `http://127.0.0.1:8000`. To use another local port, set `AGENTSHIELD_DEV_API_ORIGIN` in the shell or in `.env.local`. The development proxy rejects any host other than `localhost` or `127.0.0.1`.
4. Run `npm run dev`, then open the URL printed by Vite.

`npm test` runs the Node.js test runner. `npm run build` creates the production bundle in `dist/` relative to this frontend directory. From the repository root, that generated path is `frontend/dist`.

The Vite development server and `vite preview` forward `/api/*` to the local backend and remove the `/api` prefix. Backend CORS settings stay unchanged because the browser sees only the frontend origin.

## Production proxy

Deploy this directory as the Vercel project root. If that root is `frontend`, set the output directory to `dist`. Do not set it to `frontend/dist` in that configuration. Set the server-only variable `AGENTSHIELD_API_ORIGIN` to an `https` API origin. Do not prefix it with `VITE_`. The value is not included in the browser bundle. An `http` origin is rejected in production, including a loopback address. Do not point a preview deployment at production data. Do not deploy this V2 frontend before the compatible V2 backend returns `/ready`.

`frontend/api/index.js` exports the documented Web Handler, `export default { fetch(request) }`. `vercel.json` selects that function for `/api/<route>` and adds `__agentshield_route` before the SPA fallback. The source excludes `index`, so the function destination is not rewritten again. Static `/assets` paths stay files. Vercel’s project configuration says a top-level rewrite selects the service while that service receives the original path, and a destination query is combined with the caller’s query. The handler therefore accepts a public `/api/...` path when every reserved value repeats that same path. A reserved value that names a different endpoint is rejected. The internal `/api/index` entry still requires exactly one reserved value. Encoded traversal, a repeated conflicting value, and an unknown route are rejected. The local development proxy uses the original `/api/...` pathname. Local tests model these URL shapes. They do not execute Vercel’s platform.

The proxy allows GET, POST, PATCH, and DELETE, preserves repeated query parameters, and rejects encoded or parent-directory paths. It forwards `Cookie`, `Authorization`, `Content-Type`, and `X-CSRF-Token`, returns each `Set-Cookie` separately, and removes a `Domain` attribute so the browser stores the cookies for the frontend host. `HttpOnly`, `Secure`, `SameSite`, `Path`, and expiry attributes are preserved. Pagination and `Retry-After` headers are preserved. Responses use `Cache-Control: no-store`. Redirects are not followed, and a failed request is not sent again. The upstream wait is 90 seconds. The browser waits 100 seconds so it can receive that response. The function `maxDuration` is 120 seconds, inside the documented 300-second Hobby limit. A longer cold start is reported as uncertain. A warm-up failure means nothing was submitted. An uncertain mutation asks the user to check the current record before deciding again. There is no background keep-alive. A health response is only a read-only warm-up and does not prove the database is ready.

## Dashboard behavior

- Overview reads `/dashboard`, pending `/approvals`, agent names, and individual human action records. Approval records do not include `agent_id`; the page reads that field from the associated action and checks that the action id matches `action_request_id`. Approval status, policy decision, and execution status stay separate. Approve and Deny stay disabled when the action record is missing, malformed, mismatched, expired, or already decided. Check again reloads that record. An in-progress decision cannot be submitted a second time.
- Agents reads paged `/agents` results and a short policy preview. Manage opens the agent, its credentials, and its policies. Add agent, pause, and resume use the existing agent routes.
- Credentials use `/agents/{id}/credentials`. A new key is shown once and cleared when the dialog closes. Creating a key does not revoke older keys. Revocation asks for confirmation.
- Policies use `/policies`. Name and description are create-only because `PolicyUpdate` does not include them. Blank, `*`, and `any` are wildcards. Lower numeric priority wins.
- Approvals, actions, and audit logs are separate pages. Approving an action does not execute it. Explanations use `POST /actions/{id}/explain` with an empty body and are requested only by the user.
- Security evaluation reads a static snapshot of corrected report `71ac6d44-3e79-4bf4-b45b-7b5d08dff390`. Historical PostgreSQL performance failures stay separate.
- SDK explains the repository install. The package is not published on PyPI.
- Audit logs read the sanitized `/audit-logs` endpoint and can filter by decision, event type, and agent.
- Settings switches between Light, Dark, and System appearance. Theme and notification display preferences are stored in the browser.
- Sign-in and registration use the backend session-cookie endpoints. A read-only health request runs once before those mutations. Invalid credentials remain distinct from a service that is still waking. Human mutations send the CSRF token from the login response or the readable CSRF cookie. The HttpOnly session cookie is never copied into JavaScript storage. After a refresh, the current API cannot restore the person's name, so Settings shows "Your account" until the next sign-in. No `/auth/me` endpoint is added here.
- The backend does not provide notification delivery settings or a configurable global default rule. Notification switches are browser-local; the no-match policy behavior is shown as read-only and follows the backend's BLOCK default.
- Agent API keys are shown only once after agent creation and are never persisted by the dashboard.
- Registration requires at least 8 characters. HTTP 422 field messages are shown without the rejected value. A timed-out mutation stays uncertain and is not described as a confirmed failure or success.

The frontend expects the backend described in `../docs/frontend-api-contract.md`. Production CORS and `COOKIE_SAMESITE=lax` stay as configured on the backend.
