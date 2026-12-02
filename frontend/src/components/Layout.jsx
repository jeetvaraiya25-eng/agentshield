import React from "react";
import { navPage } from "../services/navigation.js";
import { Icon } from "./Ui.jsx";

const navItems = [
  { id: "overview", label: "Overview", icon: "overview" },
  { id: "agents", label: "Agents", icon: "agents" },
  { id: "policies", label: "Policies", icon: "policies" },
  { id: "approvals", label: "Approvals", icon: "approvals" },
  { id: "actions", label: "Actions", icon: "activity" },
  { id: "audit", label: "Audit logs", icon: "activity" },
  { id: "evaluation", label: "Security evaluation", icon: "shield" },
  { id: "developers", label: "SDK", icon: "code" },
  { id: "settings", label: "Settings", icon: "settings" },
];

export default function Layout({
  activePage,
  onNavigate,
  theme,
  onToggleTheme,
  headerActions,
  children,
  mobileMenuOpen,
  onToggleMenu,
  agentCount,
}) {
  const selectedPage = navPage(activePage);

  return (
    <div className="app-shell">
      {mobileMenuOpen && (
        <button
          aria-label="Close navigation"
          className="mobile-scrim"
          onClick={onToggleMenu}
          type="button"
        />
      )}
      <aside className={`sidebar ${mobileMenuOpen ? "sidebar-open" : ""}`}>
        <button
          aria-label="Go to overview"
          className="brand brand-button"
          onClick={() => onNavigate("overview")}
          type="button"
        >
          <span className="brand-mark"><Icon name="shield" size={20} /></span>
          <span>AgentShield</span>
        </button>

        <nav aria-label="Main navigation" className="side-nav">
          {navItems.map((item) => (
            <button
              aria-current={selectedPage === item.id ? "page" : undefined}
              className={`nav-item ${selectedPage === item.id ? "nav-item-active" : ""}`}
              key={item.id}
              onClick={() => {
                onNavigate(item.id);
                if (mobileMenuOpen) onToggleMenu();
              }}
              type="button"
            >
              <Icon name={item.icon} size={17} />
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-status">
            <span className="status-dot" />
            <div>
              <strong>AgentShield is on</strong>
              <span>
                {Number.isInteger(agentCount)
                  ? `${agentCount} agent${agentCount === 1 ? "" : "s"} protected`
                  : "Connected to your workspace"}
              </span>
            </div>
          </div>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-left">
            <button
              aria-label={mobileMenuOpen ? "Close menu" : "Open menu"}
              className="icon-button menu-button"
              onClick={onToggleMenu}
              type="button"
            >
              <Icon name={mobileMenuOpen ? "close" : "menu"} size={19} />
            </button>
          </div>
          <div className="topbar-actions">
            {headerActions}
            <button
              aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
              className="icon-button theme-toggle"
              onClick={onToggleTheme}
              type="button"
            >
              <Icon name={theme === "light" ? "moon" : "sun"} size={18} />
            </button>
          </div>
        </header>
        <main className="main-content">{children}</main>
      </div>
    </div>
  );
}
