import { useEffect, useState } from "react";
import { Button, Icon, PageHeading, Panel } from "../components/Ui.jsx";
import {
  CODE_EXAMPLES,
  GITHUB_SDK_URL,
  INSTALL_CODE,
  METHODS,
  OPERATIONS,
  PYTHON_REQUIREMENT,
  SDK_SECTIONS,
  SDK_VERSION,
  highlightCode,
} from "./sdk-docs.js";

const STEPS = [
  ["agents", "Create an agent", "Keep the one-time API key. The dashboard shows it once and does not store it for the SDK."],
  ["code", "Install the SDK", "Install from this repository. The package is not published on PyPI."],
  ["settings", "Configure the client", "Pass the API key, agent ID, and backend URL from environment variables."],
  ["shield", "Submit and inspect", "Read the security decision. A decision does not execute the action."],
];

const FLOW = ["AI agent", "AgentShield SDK", "AgentShield API", "Policy evaluation"];

export function DevelopersPage({ onOpenAgents }) {
  const [activeSection, setActiveSection] = useState(SDK_SECTIONS[0][0]);
  useEffect(() => {
    const nodes = SDK_SECTIONS.map(([id]) => document.getElementById(id)).filter(Boolean);
    if (!nodes.length || typeof IntersectionObserver !== "function") return undefined;
    const observer = new IntersectionObserver((entries) => {
      const visible = entries.filter((entry) => entry.isIntersecting).at(-1);
      if (visible?.target?.id) setActiveSection(visible.target.id);
    }, { rootMargin: "-15% 0px -55% 0px", threshold: 0.15 });
    nodes.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, []);
  return (
    <div className="page-content sdk-page">
      <header className="sdk-header">
        <PageHeading description="Securely connect your AI agents to AgentShield." title="SDK & integration" />
        <div className="sdk-header-actions">
          <a className="button button-secondary" href={GITHUB_SDK_URL} rel="noreferrer" target="_blank">View on GitHub</a>
        </div>
      </header>
      <ul className="sdk-labels">
        <li>Python SDK</li>
        <li>Version {SDK_VERSION}</li>
        <li>{PYTHON_REQUIREMENT}</li>
      </ul>
      <p className="sdk-note">Installed from the sdk directory in this repository. It is not a PyPI package.</p>
      <nav aria-label="SDK sections" className="sdk-nav">
        {SDK_SECTIONS.map(([id, label]) => (
          <button aria-current={activeSection === id ? "true" : undefined} className={activeSection === id ? "is-current" : undefined} key={id} onClick={() => { setActiveSection(id); document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" }); }} type="button">{label}</button>
        ))}
      </nav>

      <section className="sdk-section" id="quick-start">
        <h2>Quick start</h2>
        <ol className="sdk-steps">
          {STEPS.map(([icon, title, description], index) => (
            <li key={title}>
              <span className="sdk-step-index">{index + 1}</span>
              <div className="sdk-step-head">
                <Icon name={icon} size={18} />
                <strong>{title}</strong>
              </div>
              <p>{description}</p>
              {index === 0 && <Button onClick={onOpenAgents} type="button" variant="secondary">Go to Agents</Button>}
            </li>
          ))}
        </ol>
      </section>

      <section className="sdk-section" id="installation">
        <h2>Installation and configuration</h2>
        <Panel title="Install from the repository">
          <p className="sdk-note">These commands assume the repository has been cloned and the terminal is at the repository root. They create a virtual environment, then install the local package in editable mode.</p>
          <CodeBlock code={INSTALL_CODE} label="Terminal" language="shell" />
        </Panel>
        <Panel title="Configure the client">
          <p className="sdk-note">Read the API key, agent ID, and backend URL from the environment. Do not hardcode the key. Local development uses http://127.0.0.1:8000. The deployed service uses https://agentshield-five-theta.vercel.app/api. HTTP is accepted only for localhost, 127.0.0.1, and ::1. The client rejects a URL that contains credentials, a query, or a fragment.</p>
          <CodeBlock code={CODE_EXAMPLES[0].code} label="client.py" language="python" />
        </Panel>
      </section>

      <section className="sdk-section" id="operations">
        <h2>Supported simulated operations</h2>
        <p className="sdk-note">All four operations are harmless simulators. They do not send real emails, delete real files, charge real payments, or access an external database. Registering an operation does not allow it. Each agent has its own policies, and you can register more than one agent.</p>
        <div className="sdk-ops">
          {OPERATIONS.map((item) => (
            <article key={item.id}>
              <Icon name={item.icon} size={18} />
              <h3>{item.title}</h3>
              <code>{item.operation}</code>
              <p>{item.description}</p>
              <p><strong>Arguments.</strong> {item.arguments}</p>
              <p>{item.constraints}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="sdk-section" id="examples">
        <h2>Integration examples</h2>
        <p className="sdk-note">These are documentation examples. This page does not run them or submit an action.</p>
        <ExampleTabs />
      </section>

      <section className="sdk-section" id="lifecycle">
        <h2>Request lifecycle</h2>
        <div className="sdk-lifecycle" aria-label="Request path from an AI agent through policy evaluation">
          <ol className="sdk-flow">
            {FLOW.map((label, index) => (
              <li key={label}>
                <strong>{label}</strong>
                {index < FLOW.length - 1 && (
                  <svg aria-hidden="true" className="sdk-join" viewBox="0 0 32 12">
                    <path d="M1 6h22" />
                    <path d="M18 1.5 26.5 6 18 10.5" />
                  </svg>
                )}
              </li>
            ))}
          </ol>
          <div aria-hidden="true" className="sdk-branch">
            <span className="sdk-branch-stem" />
            <span className="sdk-branch-arm" />
          </div>
          <div className="sdk-decisions">
            <article className="is-allow"><h3>ALLOW</h3><p>Authorization only. The stored action is eligible for a separate execution request.</p></article>
            <article className="is-block"><h3>BLOCK</h3><p>Authorization denied. Execution is prevented.</p></article>
            <article className="is-ask"><h3>REQUIRE_APPROVAL</h3><p>Human review is required. After approval, the action may be eligible for a separate execution request. The SDK cannot approve it.</p></article>
          </div>
        </div>
        <p className="sdk-note">Authorization and approval do not themselves execute an action. Execution remains subject to server-side checks. AgentShield does not control a tool the agent calls directly outside this path.</p>
      </section>

      <section className="sdk-section" id="reference">
        <h2>SDK method reference</h2>
        <div className="sdk-table-scroll">
          <table className="sdk-methods">
            <thead><tr><th>Method</th><th>Purpose</th><th>Endpoint</th></tr></thead>
            <tbody>
              {METHODS.map(([method, purpose, endpoint]) => (
                <tr key={method}><td><code>{method}</code></td><td>{purpose}</td><td><code>{endpoint}</code></td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="sdk-note">resume is read-only. A policy decision, a human approval, the action lifecycle, and the execution outcome are separate fields. status can describe them, and only execute asks the backend to run a stored action.</p>
      </section>

      <section className="sdk-section" id="security">
        <h2>Security best practices</h2>
        <div className="sdk-practices">
          <article><h3>API keys</h3><p>Keep the one-time key in a secret store or environment variable. The SDK keeps it only for the Authorization header. It cannot recover a key after the dashboard has shown it.</p></article>
          <article><h3>Transport</h3><p>Use HTTPS. HTTP is allowed only for localhost, 127.0.0.1, and ::1.</p></article>
          <article><h3>No automatic retry</h3><p>submit and execute are not retried. A lost response is uncertain, not a confirmed failure or success.</p></article>
          <article><h3>Uncertain outcomes</h3><p>When an action ID is available, read status. Do not submit or execute again automatically.</p></article>
          <article><h3>Agent policies</h3><p>Each agent has its own policies. Creating another agent does not change the first agent's rules.</p></article>
          <article><h3>Revocation</h3><p>Revoke a credential from the Agents page. That human request is POST /agents/{"{agent_id}"}/credentials/{"{credential_id}"}/revoke. The SDK has no revoke method. Revoking one credential does not revoke the agent's other credentials.</p></article>
          <article className="sdk-notice"><h3>Direct tool calls</h3><p>A tool called outside AgentShield bypasses this enforcement path.</p></article>
        </div>
        <Button onClick={onOpenAgents} type="button" variant="secondary">Manage credentials in Agents</Button>
      </section>
    </div>
  );
}

function ExampleTabs() {
  const [selected, setSelected] = useState(CODE_EXAMPLES[0].id);
  const current = CODE_EXAMPLES.find((item) => item.id === selected) || CODE_EXAMPLES[0];

  function moveTab(event, id) {
    const index = CODE_EXAMPLES.findIndex((item) => item.id === id);
    let next = null;
    if (event.key === "ArrowRight") next = CODE_EXAMPLES[(index + 1) % CODE_EXAMPLES.length];
    if (event.key === "ArrowLeft") next = CODE_EXAMPLES[(index - 1 + CODE_EXAMPLES.length) % CODE_EXAMPLES.length];
    if (event.key === "Home") next = CODE_EXAMPLES[0];
    if (event.key === "End") next = CODE_EXAMPLES[CODE_EXAMPLES.length - 1];
    if (!next) return;
    event.preventDefault();
    setSelected(next.id);
    window.requestAnimationFrame(() => document.getElementById(`sdk-tab-${next.id}`)?.focus());
  }

  return (
    <div className="sdk-tabs">
      <div aria-label="Code examples" role="tablist">
        {CODE_EXAMPLES.map((item) => (
          <button
            aria-controls="sdk-example-panel"
            aria-selected={item.id === current.id}
            id={`sdk-tab-${item.id}`}
            key={item.id}
            onClick={() => setSelected(item.id)}
            onKeyDown={(event) => moveTab(event, item.id)}
            role="tab"
            tabIndex={item.id === current.id ? 0 : -1}
            type="button"
          >
            {item.tab}
          </button>
        ))}
      </div>
      <div aria-labelledby={`sdk-tab-${current.id}`} id="sdk-example-panel" role="tabpanel">
        <p className="sdk-note">{current.context}</p>
        <CodeBlock code={current.code} label={current.label} language={current.language} />
      </div>
    </div>
  );
}

function CodeBlock({ code, label, language }) {
  const [message, setMessage] = useState("");
  useEffect(() => {
    if (!message) return undefined;
    const timer = window.setTimeout(() => setMessage(""), 2000);
    return () => window.clearTimeout(timer);
  }, [message]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setMessage("Copied");
    } catch {
      setMessage("Copy failed");
    }
  }
  const tokens = highlightCode(code, language);
  return (
    <div className="sdk-code">
      <div className="sdk-code-bar">
        <span>{label}</span>
        <button onClick={copy} type="button">{message === "Copied" ? "Copied" : "Copy"}</button>
      </div>
      <pre tabIndex={0}><code>{tokens.map((token, index) => <span className={token.kind === "text" ? undefined : `is-${token.kind}`} key={`${token.kind}-${index}`}>{token.text}</span>)}</code></pre>
      <p aria-live="polite" className="sdk-copy-status">{message}</p>
    </div>
  );
}
