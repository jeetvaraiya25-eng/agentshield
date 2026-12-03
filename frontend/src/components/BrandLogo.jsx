import React from "react";
import shield from "../assets/brand/shield.webp";

export default function BrandLogo({ glow = false, labelled = true, size = 28 }) {
  return (
    <span className={`brand-logo${glow ? " has-glow" : ""}`}>
      <span className="brand-logo-emblem">
        <img
          alt={labelled ? "" : "AgentShield"}
          className="brand-logo-mark"
          draggable="false"
          height={size}
          src={shield}
          width={size}
        />
      </span>
      {labelled ? <span className="brand-logo-name">AgentShield</span> : null}
    </span>
  );
}
