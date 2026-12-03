import React, { useEffect, useRef, useState } from "react";
import { navPage } from "../services/navigation.js";
import BrandLogo from "./BrandLogo.jsx";
import { getErrorMessage, Icon } from "./Ui.jsx";

const navItems = [
  { id: "overview", label: "Overview", icon: "overview", group: "Platform" },
  { id: "agents", label: "Agents", icon: "agents", group: "Platform" },
  { id: "approvals", label: "Approvals", icon: "approvals", group: "Platform" },
  { id: "policies", label: "Policies", icon: "policies", group: "Governance" },
  { id: "actions", label: "Actions", icon: "activity", group: "Governance" },
  { id: "audit", label: "Audit logs", icon: "activity", group: "Record" },
  { id: "evaluation", label: "Security evaluation", icon: "shield", group: "Record" },
  { id: "developers", label: "SDK", icon: "code", group: "Record" },
  { id: "settings", label: "Settings", icon: "settings", group: "Record" },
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
  onLogout,
  onOpenSettings,
}) {
  const selectedPage = navPage(activePage);
  const primaryNav = navItems.filter((item) => item.id !== "settings");
  const settingsItem = navItems.find((item) => item.id === "settings");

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
          className="sidebar-brand"
          onClick={() => onNavigate("overview")}
          type="button"
        >
          <BrandLogo size={30} />
        </button>

        <nav aria-label="Main navigation" className="side-nav">
          {primaryNav.map((item, index) => (
            <React.Fragment key={item.id}>
              {(index === 0 || primaryNav[index - 1].group !== item.group) && (
                <div className="nav-group">{item.group}</div>
              )}
            <button
              aria-current={selectedPage === item.id ? "page" : undefined}
              className={`nav-item ${selectedPage === item.id ? "nav-item-active" : ""}`}
              onClick={() => {
                onNavigate(item.id);
                if (mobileMenuOpen) onToggleMenu();
              }}
              type="button"
            >
              <Icon name={item.icon} size={17} />
              <span>{item.label}</span>
            </button>
            </React.Fragment>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <button
            aria-current={selectedPage === settingsItem.id ? "page" : undefined}
            className={`nav-item ${selectedPage === settingsItem.id ? "nav-item-active" : ""}`}
            onClick={() => {
              onNavigate(settingsItem.id);
              if (mobileMenuOpen) onToggleMenu();
            }}
            type="button"
          >
            <Icon name={settingsItem.icon} size={17} />
            <span>{settingsItem.label}</span>
          </button>
          <SidebarAccount
            onLogout={onLogout}
            onOpenSettings={onOpenSettings}
            onNavigate={() => {
              if (mobileMenuOpen) onToggleMenu();
            }}
          />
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

function SidebarAccount({ onLogout, onOpenSettings, onNavigate }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const rootRef = useRef(null);
  const buttonRef = useRef(null);
  const itemRefs = useRef([]);

  useEffect(() => {
    if (!open) return undefined;
    itemRefs.current[0]?.focus();
    function onKey(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    function onPointer(event) {
      if (!rootRef.current?.contains(event.target)) setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open]);

  function onMenuKey(event) {
    const items = itemRefs.current.filter(Boolean);
    const index = items.indexOf(document.activeElement);
    if (event.key === "ArrowDown") {
      event.preventDefault();
      items[(index + 1) % items.length]?.focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      items[(index - 1 + items.length) % items.length]?.focus();
    } else if (event.key === "Home") {
      event.preventDefault();
      items[0]?.focus();
    } else if (event.key === "End") {
      event.preventDefault();
      items[items.length - 1]?.focus();
    }
  }

  function openSection(section) {
    setOpen(false);
    onNavigate();
    onOpenSettings(section);
  }

  async function signOut() {
    setError("");
    setBusy(true);
    try {
      await onLogout();
      setOpen(false);
    } catch (signOutError) {
      setError(getErrorMessage(signOutError));
      setBusy(false);
    }
  }

  return (
    <div className="sidebar-account" ref={rootRef}>
      {open && (
        <div aria-label="Account" className="sidebar-account-menu" id="sidebar-account-menu" onKeyDown={onMenuKey} role="menu">
          <button onClick={() => openSection("settings-account")} ref={(node) => { itemRefs.current[0] = node; }} role="menuitem" type="button">Account settings</button>
          <button onClick={() => openSection("settings-appearance")} ref={(node) => { itemRefs.current[1] = node; }} role="menuitem" type="button">Appearance</button>
          <button className="is-signout" disabled={busy} onClick={signOut} ref={(node) => { itemRefs.current[2] = node; }} role="menuitem" type="button">{busy ? "Signing out…" : "Sign out"}</button>
          {error && <p className="sidebar-account-error" role="alert">{error}</p>}
        </div>
      )}
      <button
        aria-controls="sidebar-account-menu"
        aria-expanded={open}
        aria-haspopup="menu"
        className="sidebar-account-button"
        onClick={() => setOpen((current) => !current)}
        ref={buttonRef}
        type="button"
      >
        <span aria-hidden="true" className="sidebar-account-avatar">
          <svg fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeWidth="1.7" viewBox="0 0 24 24" width="16">
            <circle cx="12" cy="8" r="3.2" />
            <path d="M5.5 19.2c1.2-2.6 3.4-3.8 6.5-3.8s5.3 1.2 6.5 3.8" />
          </svg>
        </span>
        <span className="sidebar-account-copy">
          <strong>Your account</strong>
          <small><i className="sidebar-session-dot" />Signed in</small>
        </span>
        <Icon className="sidebar-account-chevron" name="chevron" size={16} />
      </button>
    </div>
  );
}
