import React from "react";
import { Wordmark } from "./BrandMark.jsx";
import { GitHubMark } from "./LineMarks.jsx";

export default function SiteFooter({ onNavigate }) {
  return (
    <footer className="site-footer" id="enter">
      <div className="footer-close">
        <p className="eyebrow">The future of trusted AI</p>
        <h2>Build autonomous AI.<br />Stay in control.</h2>
        <p className="spread-note">Give your agents the freedom to act within the boundaries you define.</p>
        <div className="hero-actions">
          <button className="as-button as-button-primary" onClick={() => onNavigate({ page: "register" })} type="button">
            Get started
          </button>
          <button className="as-button as-button-quiet" onClick={() => onNavigate({ page: "login" })} type="button">
            Sign in
          </button>
        </div>
      </div>
      <div className="footer-bar">
        <Wordmark onClick={() => onNavigate({ page: "home" })} />
        <nav aria-label="Footer">
          <button onClick={() => onNavigate({ page: "home", section: "product" })} type="button">Platform</button>
          <button onClick={() => onNavigate({ page: "home", section: "evidence" })} type="button">Benchmarks</button>
          <button onClick={() => onNavigate({ page: "home", section: "developers" })} type="button">Documentation</button>
          <button onClick={() => window.open("https://github.com/jeetvaraiya25-eng/agentshield", "_blank", "noopener,noreferrer")} type="button"><GitHubMark /> GitHub</button>
        </nav>
      </div>
      <p className="footer-note">Autonomy. Under control. Local evaluation figures stay labeled as local evaluation. No certification is claimed.</p>
    </footer>
  );
}
