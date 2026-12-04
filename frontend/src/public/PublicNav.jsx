import React, { useEffect, useState } from "react";
import { Wordmark } from "./BrandMark.jsx";
import { LineMark } from "./LineMarks.jsx";

const LINKS = [
  { id: "product", label: "Platform" },
  { id: "decisions", label: "Security" },
  { id: "steps", label: "How it works" },
  { id: "evidence", label: "Benchmarks" },
  { id: "developers", label: "Developers" },
];

const SECTION_IDS = LINKS.map((link) => link.id);

export default function PublicNav({ onNavigate, section = "", theme, onToggleTheme }) {
  const [open, setOpen] = useState(false);
  const [raised, setRaised] = useState(false);
  const [visible, setVisible] = useState(section);

  useEffect(() => {
    function onScroll() {
      setRaised(window.scrollY > 8);
      const nav = document.querySelector(".public-nav")?.offsetHeight || 76;
      const line = nav + 32;
      let current = "";
      for (const id of SECTION_IDS) {
        const node = document.getElementById(id);
        if (!node) continue;
        if (node.getBoundingClientRect().top <= line) current = id;
      }
      setVisible(current || "product");
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    function onKey(event) {
      if (event.key === "Escape") setOpen(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  function go(section) {
    setOpen(false);
    onNavigate({ page: "home", section });
  }

  return (
    <header className={`public-nav ${raised ? "is-raised" : ""} ${open ? "is-open" : ""}`}>
      <Wordmark onClick={() => onNavigate({ page: "home" })} />
      <nav aria-label="Public" className={open ? "is-open" : ""} id="public-menu">
        {LINKS.map((link) => (
          <button
            aria-current={(visible || section) === link.id ? "true" : undefined}
            className={(visible || section) === link.id ? "is-current" : ""}
            key={link.id}
            onClick={() => go(link.id)}
            type="button"
          >
            {link.label}
          </button>
        ))}
        <button className="nav-signin" onClick={() => onNavigate({ page: "login" })} type="button">
          Sign in
        </button>
      </nav>
      <div className="public-nav-tools">
        <button className="as-button as-button-nav" onClick={() => onNavigate({ page: "register" })} type="button">
          Get started
        </button>
        <button
          aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"}
          className="as-icon-button"
          onClick={onToggleTheme}
          type="button"
        >
          <LineMark name={theme === "dark" ? "sun" : "moon"} />
        </button>
        <button
          aria-controls="public-menu"
          aria-expanded={open}
          aria-label={open ? "Close menu" : "Open menu"}
          className="as-icon-button public-menu-button"
          onClick={() => setOpen((value) => !value)}
          type="button"
        >
          <LineMark name={open ? "close" : "menu"} />
        </button>
      </div>
    </header>
  );
}
