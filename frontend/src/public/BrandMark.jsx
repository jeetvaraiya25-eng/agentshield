import React from "react";
import BrandLogo from "../components/BrandLogo.jsx";

export default function BrandMark({ size = 28, title }) {
  const labeled = Boolean(title);
  return (
    <svg
      aria-hidden={labeled ? undefined : true}
      aria-label={labeled ? title : undefined}
      className="brand-symbol"
      height={size}
      role={labeled ? "img" : undefined}
      viewBox="0 0 32 32"
      width={size}
    >
      <polygon fill="none" points="16,2.5 29.5,16 16,29.5 2.5,16" stroke="currentColor" strokeWidth="1.4" />
      <polygon className="mark-allow" points="16,5 24.4,12.2 7.6,12.2" />
      <polygon className="mark-ask" points="7.6,13.1 24.4,13.1 28.6,16 24.4,18.9 7.6,18.9 3.4,16" />
      <polygon className="mark-block" points="7.6,19.8 24.4,19.8 16,27" />
    </svg>
  );
}

export function Wordmark({ onClick, href = "#/home" }) {
  const logo = <BrandLogo size={22} />;
  if (onClick) {
    return (
      <button className="wordmark" onClick={onClick} type="button">
        {logo}
      </button>
    );
  }
  return (
    <a className="wordmark" href={href}>
      {logo}
    </a>
  );
}
