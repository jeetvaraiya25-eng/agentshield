import React, { useEffect } from "react";
import Hero from "./Hero.jsx";
import LandingStory from "./LandingStory.jsx";
import PublicNav from "./PublicNav.jsx";
import SiteFooter from "./SiteFooter.jsx";

export default function LandingPage({ onNavigate, section, theme, onToggleTheme }) {
  useEffect(() => {
    if (!section) {
      if (window.location.hash === "#/home" || window.location.hash === "") {
        window.scrollTo({ top: 0, behavior: "auto" });
      }
      return undefined;
    }
    const node = document.getElementById(section);
    if (!node) return undefined;
    const nav = document.querySelector(".public-nav");
    const offset = (nav?.offsetHeight || 76) + 20;
    const top = Math.max(0, node.getBoundingClientRect().top + window.scrollY - offset);
    window.scrollTo({ top, behavior: "auto" });
    return undefined;
  }, [section]);

  return (
    <>
      <div aria-hidden="true" className="page-grades">
        <div className="grade grade-top-right" />
        <div className="grade grade-left" />
        <div className="grade grade-right" />
        <div className="grade grade-bottom" />
      </div>
      <a className="skip-link" href="#hero">Skip to content</a>
      <PublicNav onNavigate={onNavigate} onToggleTheme={onToggleTheme} section={section} theme={theme} />
      <main id="content">
        <Hero onNavigate={onNavigate} />
        <LandingStory onNavigate={onNavigate} />
      </main>
      <SiteFooter onNavigate={onNavigate} />
    </>
  );
}
