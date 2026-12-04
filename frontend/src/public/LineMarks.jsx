import React from "react";

const SHAPES = {
  "shield-check": (
    <>
      <path d="M12 3 5 6v6c0 4 2.6 6.8 7 8 4.4-1.2 7-4 7-8V6l-7-3Z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  "shield-x": (
    <>
      <path d="M12 3 5 6v6c0 4 2.6 6.8 7 8 4.4-1.2 7-4 7-8V6l-7-3Z" />
      <path d="m9.5 9.5 5 5M14.5 9.5l-5 5" />
    </>
  ),
  "user-check": (
    <>
      <circle cx="10" cy="8" r="3" />
      <path d="M4.5 19c.7-2.6 2.8-4 5.5-4 1.2 0 2.3.3 3.2.8" />
      <path d="m15 16 1.6 1.6L20 14" />
    </>
  ),
  link: (
    <>
      <path d="M10 14a4 4 0 0 0 5.7.4l1.6-1.6a4 4 0 0 0-5.7-5.6L10 8.8" />
      <path d="M14 10a4 4 0 0 0-5.7-.4L6.7 11.2a4 4 0 0 0 5.7 5.6L14 15.2" />
    </>
  ),
  document: (
    <>
      <path d="M7 3h7l5 5v13H7V3Z" />
      <path d="M14 3v5h5M9 13h6M9 17h4" />
    </>
  ),
  check: <path d="m5 12 4.2 4.2L19 7" />,
  mail: (
    <>
      <rect x="3" y="6" width="18" height="12" rx="2" />
      <path d="m4 7 8 6 8-6" />
    </>
  ),
  folder: (
    <>
      <path d="M3 7h6l2 2h10v10H3V7Z" />
      <rect x="14" y="12" width="5" height="4" rx="0.6" />
      <path d="M15.2 12v-1a1.8 1.8 0 0 1 3.6 0v1" />
    </>
  ),
  card: (
    <>
      <rect x="3" y="6" width="18" height="12" rx="2" />
      <path d="M3 10h18" />
    </>
  ),
  database: (
    <>
      <ellipse cx="12" cy="6" rx="7" ry="2.5" />
      <path d="M5 6v12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5V6" />
      <path d="M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5" />
    </>
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4" />
    </>
  ),
  moon: <path d="M16 3.2A7.5 7.5 0 1 0 20.8 14 6.2 6.2 0 0 1 16 3.2Z" />,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
};

export function LineMark({ name }) {
  return (
    <span className="line-mark" aria-hidden="true">
      <svg fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.6" viewBox="0 0 24 24">
        {SHAPES[name]}
      </svg>
    </span>
  );
}

export function GitHubMark() {
  return (
    <svg aria-hidden="true" className="github-mark" fill="currentColor" height="16" viewBox="0 0 16 16" width="16">
      <path d="M8 0a8 8 0 0 0-2.53 15.59c.4.07.55-.17.55-.39v-1.36c-2.23.48-2.7-1.07-2.7-1.07-.36-.93-.89-1.18-.89-1.18-.73-.5.06-.49.06-.49.8.06 1.23.83 1.23.83.72 1.23 1.88.87 2.34.67.07-.52.28-.87.5-1.07-1.78-.2-3.65-.89-3.65-3.96 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.03 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.28.82 2.15 0 3.08-1.87 3.75-3.66 3.95.29.25.54.73.54 1.48v2.19c0 .22.15.47.55.39A8 8 0 0 0 8 0Z" />
    </svg>
  );
}
