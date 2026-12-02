# AgentShield frontend

The dashboard is a React application built with Vite. It reads and changes data through the existing AgentShield HTTP API; it does not ship mock records.

## Local development

1. Install Node.js 20.19+ or 22.12+.
2. From this directory, run `npm install`.
3. Copy `.env.example` to `.env.local` and set `VITE_API_BASE_URL` to the backend URL (the default local API is `http://localhost:8000`).
4. Run `npm run dev`, then open the URL printed by Vite.

Run `npm run build` to create the production bundle in `dist/`.

## Dashboard behavior

- Overview reads `/dashboard`, pending `/approvals`, agent names, and individual human action records; it allows a human to approve or deny a pending request.
- Agents reads `/agents` and per-agent `/policies`, and supports agent creation, pause/resume, and policy decisions.
- Agent detail opens from Manage, shows recent action records, and lets the user update the matched policy effect.
- Activity reads the sanitized `/audit-logs` endpoint and filters by decision.
- Settings switches between Light, Dark, and System appearance. Theme and notification display preferences are stored in the browser.
- Sign-in and registration use the backend session-cookie endpoints. Human mutations send the CSRF token from the login response or readable CSRF cookie; the HttpOnly session cookie is never copied into JavaScript storage.
- The backend does not provide notification delivery settings or a configurable global default rule. Notification switches are browser-local; the no-match policy behavior is shown as read-only and follows the backend's BLOCK default.
- Agent API keys are shown only once after agent creation and are never persisted by the dashboard.

The frontend expects the backend described in `../docs/frontend-api-contract.md`. Direct cross-origin API calls are intended for local development; production hosting should follow that contract's recommended same-origin server proxy and separately forward each `Set-Cookie` header.
