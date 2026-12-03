import React, { useEffect, useState } from "react";
import BrandMark from "./BrandMark.jsx";
import {
  DEMO_CASES,
  DEMO_HOLD_MS,
  DEMO_LABEL,
  DEMO_TRAVEL_MS,
  autoplayAfterManualSelection,
  nextDemoIndex,
} from "./demonstration.js";
import { prefersReducedMotion } from "./useInView.js";

export default function EnforcementDemo() {
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState("hold");
  const [autoplay, setAutoplay] = useState(false);
  const [reduced, setReduced] = useState(false);
  const current = DEMO_CASES[index];

  useEffect(() => {
    const motion = prefersReducedMotion();
    setReduced(motion);
    setAutoplay(!motion);
    setPhase(motion ? "hold" : "travel");
  }, []);

  useEffect(() => {
    if (!autoplay || reduced) return undefined;
    const delay = phase === "travel" ? DEMO_TRAVEL_MS : DEMO_HOLD_MS;
    const timer = window.setTimeout(() => {
      if (phase === "travel") {
        setPhase("hold");
      } else {
        setIndex((value) => nextDemoIndex(value));
        setPhase("travel");
      }
    }, delay);
    return () => window.clearTimeout(timer);
  }, [autoplay, phase, index, reduced]);

  function choose(nextIndex) {
    setIndex(nextIndex);
    setPhase("hold");
    setAutoplay(autoplayAfterManualSelection());
  }

  return (
    <div className={`demo ${reduced ? "is-reduced" : ""}`} data-decision={current.id} data-phase={phase}>
      <div className="demo-kicker">
        <p className="demo-label">{DEMO_LABEL}</p>
        <button className="as-button as-button-quiet" onClick={() => setAutoplay((value) => !value)} type="button">
          {autoplay ? "Pause demonstration" : "Resume demonstration"}
        </button>
      </div>
      <div className="demo-flow" aria-hidden="true">
        <div>
          <span>AI agent</span>
          <strong>{current.agent}</strong>
        </div>
        <div className="demo-flow-line">
          <span className="demo-packet" />
        </div>
        <div>
          <span>Tool request</span>
          <strong>{current.operation}</strong>
        </div>
        <div className="demo-flow-line">
          <span className="demo-packet demo-packet-late" />
        </div>
        <div className="demo-flow-gate">
          <BrandMark size={36} />
          <span>Policy gate</span>
        </div>
      </div>
      <div aria-label="Choose a demonstration decision" className="demo-controls" role="group">
        {DEMO_CASES.map((item, itemIndex) => (
          <button
            aria-pressed={item.id === current.id}
            className={`demo-choice status-${item.id}`}
            key={item.id}
            onClick={() => choose(itemIndex)}
            type="button"
          >
            <span className={`status-mark status-${item.id}`} aria-hidden="true" />
            <strong>{item.policy}</strong>
            <small>{item.agent}</small>
            <small>{item.operation}</small>
            <em>{item.execution}</em>
          </button>
        ))}
      </div>
      <p className="demo-status" role="status">{current.summary}</p>
      <dl className="demo-facts">
        <div><dt>Policy</dt><dd>{current.policy}</dd></div>
        <div><dt>Approval</dt><dd>{current.approval}</dd></div>
        <div><dt>Execution</dt><dd>{current.execution}</dd></div>
      </dl>
    </div>
  );
}
