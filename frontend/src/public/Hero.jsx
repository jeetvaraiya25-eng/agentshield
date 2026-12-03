import React from "react";
import FluidField from "./FluidField.jsx";

const WORDS = ["Allow", "Block", "Ask"];

export default function Hero({ onNavigate }) {
  return (
    <section className="hero" id="hero">
      <FluidField paused={false} />
      <div className="hero-copy">
        <h1 className="hero-title">
          <span className="hero-sans hero-line">The decision for</span>
          <span className="hero-rotator hero-line" aria-hidden="true">
            <span className="hero-rotator-track">
              {WORDS.map((word) => (
                <span key={word}>{word}</span>
              ))}
              <span>{WORDS[0]}</span>
            </span>
          </span>
          <span className="sr-only">Allow, block, or ask.</span>
        </h1>
        <p className="hero-support hero-line">
          A protected tool call is allowed, blocked, or held for a person. A call that never reaches AgentShield is outside this layer.
        </p>
        <div className="hero-actions hero-line">
          <button className="as-button as-button-primary" onClick={() => onNavigate({ page: "register" })} type="button">
            Get started
          </button>
          <button className="as-button as-button-quiet" onClick={() => onNavigate({ page: "login" })} type="button">
            Sign in
          </button>
        </div>
      </div>
      <div className="trust-row">
        <p>Four simulators. Not production integrations.</p>
        <ul>
          <li>Mail</li>
          <li>Files</li>
          <li>Payments</li>
          <li>Database</li>
        </ul>
      </div>
    </section>
  );
}
