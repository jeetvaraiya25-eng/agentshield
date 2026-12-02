import React, { useEffect, useState } from "react";
import Layout from "../components/Layout.jsx";
import { api, ApiError } from "../services/api.js";
import { formatAppHash, parseAppHash } from "../services/navigation.js";
import { ActionDetailPage, ActionsPage } from "./actions.jsx";
import { ApprovalsPage } from "./approvals.jsx";
import { AuditPage } from "./audit.jsx";
import { DevelopersPage } from "./developers.jsx";
import { EvaluationPage } from "./evaluation.jsx";
import { PoliciesPage } from "./policies.jsx";
import {
  AgentCreateModal,
  AgentDetailPage,
  AgentsPage,
  DashboardPage,
  SettingsPage,
} from "./pages.jsx";
import { Button, Icon } from "../components/Ui.jsx";

function loadSavedThemeMode() {
  const savedTheme = window.localStorage.getItem("agentshield-theme");
  return ["light", "dark", "system"].includes(savedTheme) ? savedTheme : "light";
}

function LoginPage({ onAuthenticated }) {
  const [mode, setMode] = useState("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "register" && password.length < 8) {
        setError("Password must be at least 8 characters.");
        return;
      }
      const session =
        mode === "login"
          ? await api.login({ email, password })
          : await api.register({ email, name, password });
      onAuthenticated(session.user);
    } catch (requestError) {
      if (requestError?.waking) {
        setError("The service may be waking up. Nothing was submitted. Wait a moment and try again.");
      } else if (requestError?.status === 401) {
        setError("The email or password was not accepted.");
      } else if (requestError?.uncertain) {
        setError("The service did not confirm the result. Check the current record before deciding again. Nothing has been marked successful or failed.");
      } else {
        setError(requestError.message || "Sign in failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-brand">
        <span className="brand-mark"><Icon name="shield" size={20} /></span>
        <span>AgentShield</span>
      </div>
      <div className="auth-card">
        <div className="auth-icon"><Icon name="shield" size={22} /></div>
        <h1>{mode === "login" ? "Welcome back" : "Create your account"}</h1>
        <p className="auth-description">
          {mode === "login"
            ? "Sign in to review what your agents tried to do."
            : "Create a secure workspace for your agents."}
        </p>
        <form className="form-stack" onSubmit={submit}>
          {mode === "register" && (
            <label className="field">
              <span>Your name</span>
              <input autoComplete="name" onChange={(event) => setName(event.target.value)} required value={name} />
            </label>
          )}
          <label className="field">
            <span>Email address</span>
            <input autoComplete="email" onChange={(event) => setEmail(event.target.value)} required type="email" value={email} />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              minLength={mode === "register" ? 8 : 1}
              onChange={(event) => setPassword(event.target.value)}
              required
              type="password"
              value={password}
            />
          </label>
          {error && <div className="inline-error" role="alert">{error}</div>}
          <Button className="auth-submit" disabled={busy} type="submit">
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </Button>
        </form>
        <p className="auth-switch">
          {mode === "login" ? "New to AgentShield?" : "Already have an account?"}{" "}
          <button
            onClick={() => {
              setMode(mode === "login" ? "register" : "login");
              setError("");
            }}
            type="button"
          >
            {mode === "login" ? "Create an account" : "Sign in"}
          </button>
        </p>
      </div>
      <div className="auth-footer"><Icon name="shield" size={14} /> Your session uses secure HttpOnly cookies.</div>
    </div>
  );
}

function ConnectionError({ error, onRetry }) {
  return (
    <div className="connection-page">
      <div className="auth-brand">
        <span className="brand-mark"><Icon name="shield" size={20} /></span>
        <span>AgentShield</span>
      </div>
      <div className="connection-card">
        <div className="error-icon"><Icon name="alert" size={22} /></div>
        <h1>Can’t connect to AgentShield</h1>
        <p>{error?.waking ? "The service may be waking up. Wait a moment and try again." : error?.uncertain ? "The API outcome is uncertain." : error?.message || "The API could not be reached."}</p>
        <p className="connection-url">The dashboard uses the same-origin API route.</p>
        <Button onClick={onRetry}><Icon name="refresh" size={16} /> Try again</Button>
      </div>
    </div>
  );
}

export default function App() {
  const [themeMode, setThemeMode] = useState(loadSavedThemeMode);
  const [systemPrefersDark, setSystemPrefersDark] = useState(
    () => window.matchMedia("(prefers-color-scheme: dark)").matches,
  );
  const [authState, setAuthState] = useState({ status: "checking", user: null, error: null });
  const [agentCount, setAgentCount] = useState(null);
  const initialRoute = parseAppHash(window.location.hash);
  const [activePage, setActivePage] = useState(initialRoute.page);
  const [selectedAgentId, setSelectedAgentId] = useState(initialRoute.agentId);
  const [selectedActionId, setSelectedActionId] = useState(initialRoute.actionId);
  const [addAgentOpen, setAddAgentOpen] = useState(false);
  const [dataRevision, setDataRevision] = useState(0);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [checkCount, setCheckCount] = useState(0);

  const theme = themeMode === "system" ? (systemPrefersDark ? "dark" : "light") : themeMode;

  useEffect(() => {
    let active = true;
    setAuthState((current) => ({ ...current, status: "checking" }));
    api.dashboard().then(
      (data) => {
        if (active) {
          setAgentCount(data?.agents?.total ?? null);
          setAuthState({ status: "authenticated", user: null, error: null });
        }
      },
      (error) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) {
          setAuthState({ status: "anonymous", user: null, error: null });
        } else {
          setAuthState({ status: "unavailable", user: null, error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [checkCount]);

  useEffect(() => {
    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const updateSystemTheme = (event) => setSystemPrefersDark(event.matches);
    setSystemPrefersDark(mediaQuery.matches);
    mediaQuery.addEventListener("change", updateSystemTheme);
    return () => mediaQuery.removeEventListener("change", updateSystemTheme);
  }, []);

  useEffect(() => {
    window.localStorage.setItem("agentshield-theme", themeMode);
  }, [themeMode]);

  function openRoute(route, replace = false) {
    const next = {
      page: route.page,
      agentId: route.agentId || "",
      actionId: route.actionId || "",
    };
    setActivePage(next.page);
    setSelectedAgentId(next.agentId);
    setSelectedActionId(next.actionId);
    const hash = formatAppHash(next);
    if (window.location.hash !== hash) {
      if (replace) window.history.replaceState(null, "", hash);
      else window.history.pushState(null, "", hash);
    }
  }

  useEffect(() => {
    function sync() {
      const route = parseAppHash(window.location.hash);
      setActivePage(route.page);
      setSelectedAgentId(route.agentId);
      setSelectedActionId(route.actionId);
    }
    window.addEventListener("hashchange", sync);
    window.addEventListener("popstate", sync);
    if (!window.location.hash) openRoute({ page: "overview" }, true);
    return () => {
      window.removeEventListener("hashchange", sync);
      window.removeEventListener("popstate", sync);
    };
  }, []);

  function handleAuthenticated(user) {
    setAuthState({ status: "authenticated", user, error: null });
    setAgentCount(null);
  }

  async function handleLogout() {
    await api.logout();
    setAuthState({ status: "anonymous", user: null, error: null });
    openRoute({ page: "overview" });
  }

  if (authState.status === "checking") {
    return <div className="boot-screen"><span className="brand-mark"><Icon name="shield" size={20} /></span> Connecting securely…</div>;
  }
  if (authState.status === "unavailable") {
    return <ConnectionError error={authState.error} onRetry={() => setCheckCount((value) => value + 1)} />;
  }
  if (authState.status === "anonymous") {
    return <LoginPage onAuthenticated={handleAuthenticated} />;
  }

  const headerActions =
    activePage === "overview" || activePage === "agents" || activePage === "agent-detail" ? (
      <Button onClick={() => setAddAgentOpen(true)} size="sm">
        <Icon name="plus" size={15} />
        Add agent
      </Button>
    ) : null;

  let page;
  if (activePage === "agents") {
    page = (
      <AgentsPage
        key={`agents-${dataRevision}`}
        onManageAgent={(agentId) => openRoute({ page: "agent-detail", agentId })}
        onAgentCount={setAgentCount}
        revision={dataRevision}
      />
    );
  } else if (activePage === "agent-detail") {
    page = (
      <AgentDetailPage
        agentId={selectedAgentId}
        onBack={() => openRoute({ page: "agents" })}
        onChanged={() => setDataRevision((value) => value + 1)}
        onOpenPolicies={() => openRoute({ page: "policies", agentId: selectedAgentId })}
        revision={dataRevision}
      />
    );
  } else if (activePage === "policies") {
    page = (
      <PoliciesPage
        agentId={selectedAgentId}
        onSelectAgent={(agentId) => openRoute({ page: "policies", agentId })}
        revision={dataRevision}
      />
    );
  } else if (activePage === "approvals") {
    page = <ApprovalsPage onOpenAction={(actionId) => openRoute({ page: "action-detail", actionId })} revision={dataRevision} />;
  } else if (activePage === "actions") {
    page = (
      <ActionsPage
        agentId={selectedAgentId}
        onOpenAction={(actionId) => openRoute({ page: "action-detail", actionId })}
        onSelectAgent={(agentId) => openRoute({ page: "actions", agentId })}
        revision={dataRevision}
      />
    );
  } else if (activePage === "action-detail") {
    page = <ActionDetailPage actionId={selectedActionId} onBack={() => openRoute({ page: "actions", agentId: selectedAgentId })} />;
  } else if (activePage === "audit") {
    page = <AuditPage onOpenAction={(actionId) => openRoute({ page: "action-detail", actionId })} revision={dataRevision} />;
  } else if (activePage === "evaluation") {
    page = <EvaluationPage />;
  } else if (activePage === "developers") {
    page = <DevelopersPage />;
  } else if (activePage === "settings") {
    page = (
      <SettingsPage
        onLogout={handleLogout}
        onThemeChange={setThemeMode}
        themeMode={themeMode}
        user={authState.user}
      />
    );
  } else {
    page = (
      <DashboardPage
        key={`overview-${dataRevision}`}
        onAgentCount={setAgentCount}
        onViewActivity={() => openRoute({ page: "audit" })}
        revision={dataRevision}
      />
    );
  }

  return (
    <div className="app-root" data-theme={theme}>
      <Layout
        activePage={activePage}
        agentCount={agentCount}
        headerActions={headerActions}
        mobileMenuOpen={mobileMenuOpen}
        onNavigate={(page) => openRoute({ page })}
        onToggleMenu={() => setMobileMenuOpen((open) => !open)}
        onToggleTheme={() => setThemeMode(theme === "light" ? "dark" : "light")}
        theme={theme}
      >
        {page}
      </Layout>
      {addAgentOpen && (
        <AgentCreateModal
          onClose={() => setAddAgentOpen(false)}
          onCreated={() => {
            setDataRevision((value) => value + 1);
            setAgentCount((value) => (Number.isInteger(value) ? value + 1 : value));
          }}
        />
      )}
    </div>
  );
}
