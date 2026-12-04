import React, { useEffect, useRef, useState } from "react";

const iconPaths = {
  overview: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.5" />
    </>
  ),
  agents: (
    <>
      <circle cx="9" cy="8" r="3.5" />
      <path d="M3.5 20v-1.3a5.5 5.5 0 0 1 11 0V20" />
      <path d="M16 4.8a3.5 3.5 0 0 1 0 6.7M17.5 14a5.4 5.4 0 0 1 3 4.7V20" />
    </>
  ),
  approvals: (
    <>
      <path d="M12 3 19 6v5c0 4.4-2.8 8.2-7 10-4.2-1.8-7-5.6-7-10V6l7-3Z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  policies: (
    <>
      <path d="M5 4.5h14M5 9.5h14M5 14.5h8" />
      <path d="M4 3.5h16v17H4z" />
      <path d="m15.5 17 1.5 1.5 3-3" />
    </>
  ),
  activity: (
    <>
      <path d="M3 12h4l2.2-7 4.6 14 2.2-7H21" />
    </>
  ),
  checkCircle: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12 2.5 2.5L16 9" />
    </>
  ),
  alertTriangle: (
    <>
      <path d="M10.3 4.2 2.7 17.4A1.8 1.8 0 0 0 4.3 20h15.4a1.8 1.8 0 0 0 1.6-2.6L13.7 4.2a2 2 0 0 0-3.4 0Z" />
      <path d="M12 9v4m0 3h.01" />
    </>
  ),
  xCircle: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m9 9 6 6m0-6-6 6" />
    </>
  ),
  chevronRight: <path d="m9 18 6-6-6-6" />,
  settings: (
    <>
      <path d="M4 7h16M4 17h16" />
      <circle cx="9" cy="7" r="2" fill="var(--surface)" />
      <circle cx="15" cy="17" r="2" fill="var(--surface)" />
    </>
  ),
  mail: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="m4 7 8 6 8-6" />
    </>
  ),
  calendar: (
    <>
      <rect x="3.5" y="5" width="17" height="16" rx="2" />
      <path d="M7.5 3v4M16.5 3v4M4 9.5h16" />
    </>
  ),
  folder: (
    <path d="M3 6.5a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-11Z" />
  ),
  code: <path d="m8 8-4 4 4 4m8-8 4 4-4 4m-3-10-2 12" />,
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" />
    </>
  ),
  moon: <path d="M20.2 15.1A8.3 8.3 0 0 1 8.9 3.8 8.6 8.6 0 1 0 20.2 15.1Z" />,
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  arrow: <path d="M5 12h14m-6-6 6 6-6 6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  search: (
    <>
      <circle cx="10.8" cy="10.8" r="6.8" />
      <path d="m16 16 4.5 4.5" />
    </>
  ),
  refresh: (
    <>
      <path d="M20 7v5h-5M4 17v-5h5" />
      <path d="M5.5 9a7 7 0 0 1 11.6-2L20 12M4 12l2.9 5a7 7 0 0 0 11.6-2" />
    </>
  ),
  copy: (
    <>
      <rect x="8" y="8" width="12" height="12" rx="2" />
      <path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3" />
    </>
  ),
  logout: (
    <>
      <path d="M10 17l5-5-5-5M15 12H3" />
      <path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  pause: <path d="M9 5v14m6-14v14" />,
  play: <path d="m8 5 11 7-11 7V5Z" />,
  back: <path d="m14 5-7 7 7 7M7 12h14" />,
  check: <path d="m5 12 4 4L19 6" />,
  alert: (
    <>
      <path d="M10.3 4.2 2.7 17.4A1.8 1.8 0 0 0 4.3 20h15.4a1.8 1.8 0 0 0 1.6-2.6L13.7 4.2a2 2 0 0 0-3.4 0Z" />
      <path d="M12 9v4m0 3h.01" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5M12 8h.01" />
    </>
  ),
  shield: (
    <>
      <path d="M12 3 19 6v5c0 4.4-2.8 8.2-7 10-4.2-1.8-7-5.6-7-10V6l7-3Z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  chevron: <path d="m7 10 5 5 5-5" />,
};

export function Icon({ name, size = 20, className = "" }) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {iconPaths[name] || iconPaths.shield}
    </svg>
  );
}

export function OptionMenu({ buttonId, labelledBy, options, value, onChange, icon = false }) {
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const root = useRef(null);
  const triggerRef = useRef(null);
  const optionRefs = useRef([]);
  const suppressToggle = useRef(false);
  const optionsRef = useRef(options);
  const valueRef = useRef(value);
  optionsRef.current = options;
  valueRef.current = value;
  const selected = options.find((item) => item.id === value) || options[0];
  const valueId = `${buttonId}-value`;
  const listId = `${buttonId}-list`;

  useEffect(() => {
    if (!open) return undefined;
    const index = Math.max(0, optionsRef.current.findIndex((item) => item.id === valueRef.current));
    setActiveIndex(index);
    const frame = requestAnimationFrame(() => optionRefs.current[index]?.focus());
    function onPointerDown(event) {
      if (!root.current?.contains(event.target)) setOpen(false);
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  function choose(next) {
    suppressToggle.current = Date.now();
    onChange(next);
    setOpen(false);
    triggerRef.current?.focus();
  }

  function move(event, direction) {
    event.preventDefault();
    event.stopPropagation();
    const count = options.length;
    if (!count) return;
    const next = direction === "home"
      ? 0
      : direction === "end"
        ? count - 1
        : (activeIndex + direction + count) % count;
    setActiveIndex(next);
    optionRefs.current[next]?.focus();
  }

  function onKeyDown(event) {
    if (!open && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      setOpen(true);
      return;
    }
    if (!open) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      triggerRef.current?.focus();
    } else if (event.key === "ArrowDown") move(event, 1);
    else if (event.key === "ArrowUp") move(event, -1);
    else if (event.key === "Home") move(event, "home");
    else if (event.key === "End") move(event, "end");
    else if ((event.key === "Enter" || event.key === " ") && event.target !== triggerRef.current) {
      event.preventDefault();
      event.stopPropagation();
      const option = options[activeIndex];
      if (option) choose(option.id);
    }
  }

  return (
    <div className={`agent-picker${open ? " is-open" : ""}`} onKeyDown={onKeyDown} ref={root}>
      <button
        aria-controls={open ? listId : undefined}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-labelledby={labelledBy ? `${labelledBy} ${valueId}` : undefined}
        className="agent-picker-button"
        id={buttonId}
        onClick={(event) => {
          event.preventDefault();
          event.stopPropagation();
          if (Date.now() - suppressToggle.current < 350) return;
          setOpen((current) => !current);
        }}
        ref={triggerRef}
        type="button"
      >
        {icon && <Icon name="agents" size={16} />}
        <span id={valueId}>{selected?.label || "Select an agent"}</span>
      </button>
      {open && (
        <ul aria-labelledby={labelledBy || undefined} className="agent-picker-menu" id={listId} role="listbox">
          {options.map((item, index) => (
            <li key={item.id || "empty"} role="presentation">
              <button
                aria-selected={item.id === value}
                onClick={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  if (event.currentTarget.dataset.picked === "1") {
                    delete event.currentTarget.dataset.picked;
                    return;
                  }
                  choose(item.id);
                }}
                onMouseDown={(event) => {
                  if (event.button !== 0) return;
                  event.preventDefault();
                  event.stopPropagation();
                }}
                onPointerUp={(event) => {
                  if (event.pointerType === "mouse") return;
                  event.preventDefault();
                  event.stopPropagation();
                  event.currentTarget.dataset.picked = "1";
                  choose(item.id);
                }}
                ref={(node) => { optionRefs.current[index] = node; }}
                role="option"
                tabIndex={index === activeIndex ? 0 : -1}
                type="button"
              >
                {item.label}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function AgentPicker({ agents, buttonId = "agent-picker", labelledBy, value, onChange }) {
  const options = [
    { id: "", label: "Select an agent" },
    ...agents.map((agent) => ({ id: agent.id, label: agent.name })),
  ];
  return <OptionMenu buttonId={buttonId} icon labelledBy={labelledBy} onChange={onChange} options={options} value={value || ""} />;
}

export function Button({ children, variant = "primary", size = "md", className = "", ...props }) {
  return (
    <button className={`button button-${variant} button-${size} ${className}`} {...props}>
      {children}
    </button>
  );
}

export function PageHeading({ eyebrow, title, description, actions }) {
  return (
    <div className="page-heading">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}

export function Panel({ title, description, actions, children, className = "", headingId }) {
  return (
    <section className={`panel ${className}`}>
      {(title || actions) && (
        <div className="panel-heading" id={headingId}>
          <div>
            {title && <h2>{title}</h2>}
            {description && <p>{description}</p>}
          </div>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function StatusPill({ value }) {
  const normalized = String(value || "unknown").toLowerCase().replaceAll("_", " ");
  const tone =
    (normalized.includes("allow") && normalized !== "not allowed") ||
    normalized.includes("succeed") ||
    normalized === "active" ||
    normalized === "approved"
      ? "success"
      : normalized.includes("pending") ||
          normalized.includes("require approval") ||
          normalized.includes("needs permission")
        ? "warning"
        : normalized.includes("block") ||
            normalized.includes("reject") ||
            normalized.includes("fail") ||
            normalized === "inactive" ||
            normalized === "not allowed"
          ? "danger"
          : "neutral";

  return <span className={`status-pill status-${tone}`}>{normalized}</span>;
}

export function StatCard({ label, value, detail, icon, tone = "blue" }) {
  return (
    <article className="stat-card">
      <div className={`stat-icon stat-icon-${tone}`}>
        <Icon name={icon} size={19} />
      </div>
      <div className="stat-copy">
        <div className="stat-label">{label}</div>
        <div className="stat-value">{value}</div>
        <div className="stat-detail">{detail}</div>
      </div>
    </article>
  );
}

export function EmptyState({ icon = "search", title, description, action, className = "" }) {
  return (
    <div className={`empty-state ${className}`}>
      <div className="empty-icon">
        <Icon name={icon} size={23} />
      </div>
      <h3>{title}</h3>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}

export function LoadingState({ label = "Loading data…" }) {
  return (
    <div className="loading-state" role="status">
      <span className="spinner" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorState({ error, onRetry }) {
  return (
    <div className="error-state" role="alert">
      <div className="error-icon">
        <Icon name="alert" size={20} />
      </div>
      <div className="error-copy">
        <strong>We couldn’t load this data</strong>
        <span>{error?.message || "The request failed. Try again."}</span>
        {error?.status === 429 && error.retryAfter && (
          <span>Rate limited. Retry after {error.retryAfter} seconds.</span>
        )}
      </div>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          <Icon name="refresh" size={15} />
          Retry
        </Button>
      )}
    </div>
  );
}

export function Modal({ title, description, onClose, children, wide = false }) {
  useEffect(() => {
    function onKey(event) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section
        aria-labelledby="modal-title"
        aria-modal="true"
        className={`modal ${wide ? "modal-wide" : ""}`}
        role="dialog"
      >
        <div className="modal-heading">
          <div>
            <h2 id="modal-title">{title}</h2>
            {description && <p>{description}</p>}
          </div>
          <button aria-label="Close dialog" className="icon-button" onClick={onClose} type="button">
            <Icon name="close" size={18} />
          </button>
        </div>
        {children}
      </section>
    </div>
  );
}

export function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function getErrorMessage(error) {
  if (error?.status === 429) return "Too many requests. Try again later.";
  return error?.message || "Something went wrong. Please try again.";
}
