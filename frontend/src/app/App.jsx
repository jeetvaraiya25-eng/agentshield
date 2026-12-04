import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import Layout from "../components/Layout.jsx";
import { Button, Icon } from "../components/Ui.jsx";
import AuthScreen, { ConnectionScreen } from "../public/AuthScreen.jsx";
import LandingPage from "../public/LandingPage.jsx";
import { ApiError, api } from "../services/api.js";
import { formatAppHash, mobileMenuOpenAfterNavigation, parseAppHash, publicRouteSkipsSession } from "../services/navigation.js";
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

function loadSavedThemeMode() {
  const savedTheme = window.localStorage.getItem("agentshield-theme");
  return ["light", "dark", "system"].includes(savedTheme) ? savedTheme : "dark";
}

export default function App() {
  const [themeMode, setThemeMode] = useState(loadSavedThemeMode);
  const [systemPrefersDark, setSystemPrefersDark] = useState(
    () => window.matchMedia("(prefers-color-scheme: dark)").matches,
  );
  const initialRoute = parseAppHash(window.location.hash);
  const [authState, setAuthState] = useState(() => (
    publicRouteSkipsSession(initialRoute.page)
      ? { status: "public", user: null, error: null }
      : { status: "checking", user: null, error: null }
  ));
  const [agentCount, setAgentCount] = useState(null);
  const [activePage, setActivePage] = useState(initialRoute.page);
  const [section, setSection] = useState(initialRoute.section || "");
  const [selectedAgentId, setSelectedAgentId] = useState(initialRoute.agentId);
  const [selectedActionId, setSelectedActionId] = useState(initialRoute.actionId);
  const [addAgentOpen, setAddAgentOpen] = useState(false);
  const [dataRevision, setDataRevision] = useState(0);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [checkCount, setCheckCount] = useState(0);
  const [settingsTarget, setSettingsTarget] = useState(null);
  const skipProbe = useRef(false);

  const theme = themeMode === "system" ? (systemPrefersDark ? "dark" : "light") : themeMode;
  const needsSession = !publicRouteSkipsSession(activePage);

  useLayoutEffect(() => {
    document.body.dataset.surface = needsSession ? "console" : "public";
    document.body.dataset.theme = theme;
  }, [needsSession, theme]);

  useEffect(() => {
    if (!needsSession) return undefined;
    if (skipProbe.current) {
      skipProbe.current = false;
      return undefined;
    }
    let active = true;
    setAuthState((current) => (
      current.status === "authenticated" ? current : { status: "checking", user: null, error: null }
    ));
    api.dashboard().then(
      (data) => {
        if (!active) return;
        setAgentCount(data?.agents?.total ?? null);
        setAuthState((current) => ({ status: "authenticated", user: current.user, error: null }));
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
  }, [checkCount, needsSession]);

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
      section: route.section || "",
    };
    setActivePage(next.page);
    setSelectedAgentId(next.agentId);
    setSelectedActionId(next.actionId);
    setSection(next.section);
    setMobileMenuOpen(mobileMenuOpenAfterNavigation());
    const hash = formatAppHash(next);
    if (window.location.hash !== hash) {
      if (replace) window.history.replaceState(null, "", hash);
      else window.history.pushState(null, "", hash);
    } else if (next.page === "home") {
      const node = next.section ? document.getElementById(next.section) : null;
      if (!node) {
        window.scrollTo({ top: 0, behavior: "auto" });
      } else {
        const nav = document.querySelector(".public-nav");
        const offset = (nav?.offsetHeight || 76) + 20;
        const top = Math.max(0, node.getBoundingClientRect().top + window.scrollY - offset);
        window.scrollTo({ top, behavior: "auto" });
      }
    }
  }

  useEffect(() => {
    function sync() {
      const route = parseAppHash(window.location.hash);
      setActivePage(route.page);
      setSelectedAgentId(route.agentId);
      setSelectedActionId(route.actionId);
      setSection(route.section || "");
    }
    window.addEventListener("hashchange", sync);
    window.addEventListener("popstate", sync);
    if (!window.location.hash) openRoute({ page: "home" }, true);
    return () => {
      window.removeEventListener("hashchange", sync);
      window.removeEventListener("popstate", sync);
    };
  }, []);

  function handleAuthenticated(user) {
    const route = parseAppHash(window.location.hash);
    if (publicRouteSkipsSession(route.page)) skipProbe.current = true;
    setAuthState({ status: "authenticated", user, error: null });
    if (publicRouteSkipsSession(route.page)) openRoute({ page: "overview" });
  }

  async function handleLogout() {
    await api.logout();
    setAuthState({ status: "public", user: null, error: null });
    openRoute({ page: "home" });
  }

  function toggleTheme() {
    setThemeMode(theme === "light" ? "dark" : "light");
  }

  if (activePage === "home") {
    return (
      <div className="public-site" data-theme={theme}>
        <LandingPage onNavigate={openRoute} onToggleTheme={toggleTheme} section={section} theme={theme} />
      </div>
    );
  }

  if (activePage === "login" || activePage === "register") {
    return (
      <AuthScreen
        initialMode={activePage}
        onAuthenticated={handleAuthenticated}
        onNavigate={openRoute}
        onToggleTheme={toggleTheme}
        theme={theme}
      />
    );
  }

  if (authState.status === "checking" || authState.status === "public") {
    return <div className="boot-screen" data-theme={theme}>Checking the session…</div>;
  }
  if (authState.status === "unavailable") {
    return <ConnectionScreen error={authState.error} onNavigate={openRoute} onRetry={() => setCheckCount((value) => value + 1)} theme={theme} />;
  }
  if (authState.status === "anonymous") {
    return (
      <AuthScreen
        initialMode="login"
        onAuthenticated={handleAuthenticated}
        onNavigate={openRoute}
        onToggleTheme={toggleTheme}
        theme={theme}
      />
    );
  }

  const headerActions =
    activePage === "agents" || activePage === "agent-detail" ? (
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
        onAddAgent={() => setAddAgentOpen(true)}
        onAgentCount={setAgentCount}
        onManageAgent={(agentId) => openRoute({ page: "agent-detail", agentId })}
        onOpenPolicies={() => openRoute({ page: "policies" })}
        onOpenSdk={() => openRoute({ page: "developers" })}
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
        onOpenAgents={() => openRoute({ page: "agents" })}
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
        onOpenAgents={() => openRoute({ page: "agents" })}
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
    page = <DevelopersPage onOpenAgents={() => openRoute({ page: "agents" })} />;
  } else if (activePage === "settings") {
    page = (
      <SettingsPage
        focusTarget={settingsTarget}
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
        onAddAgent={() => setAddAgentOpen(true)}
        onAgentCount={setAgentCount}
        onOpenAgents={() => openRoute({ page: "agents" })}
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
        onLogout={handleLogout}
        onOpenSettings={(section) => {
          openRoute({ page: "settings" });
          setSettingsTarget({ section, nonce: Date.now() });
        }}
        onToggleMenu={() => setMobileMenuOpen((open) => !open)}
        onToggleTheme={toggleTheme}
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
