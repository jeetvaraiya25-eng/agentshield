import React from "react";

export default function FluidField({ paused = false }) {
  return (
    <div aria-hidden="true" className={`fluid-field ${paused ? "is-still" : ""}`}>
      <span className="glow glow-a" />
      <span className="glow glow-b" />
    </div>
  );
}
