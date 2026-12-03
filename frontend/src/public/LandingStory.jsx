import React, { useState } from "react";
import snapshot from "../data/security-evaluation-snapshot.json";
import { SDK_FACTS, SDK_INSTALL, SDK_SUBMIT } from "../services/sdk-guide.js";
import { publicEvidence } from "./evidence.js";
import { LineMark } from "./LineMarks.jsx";
import { useInView } from "./useInView.js";

const evidence = publicEvidence(snapshot);
const installFact = SDK_FACTS.find((line) => line.includes("not published")) || SDK_FACTS[0];

const SIMULATORS = [
  ["Mail Agent", "Outbound communication", "mail", "mail"],
  ["File Management Agent", "Protected file operations", "file", "folder"],
  ["Payment Agent", "Sensitive transactions", "pay", "card"],
  ["Database Agent", "Controlled data access", "data", "database"],
];

function Spread({ id, children }) {
  const [ref, seen] = useInView(0.12);
  const opened = seen || (typeof window !== "undefined" && window.location.hash.includes(`section=${id}`));
  return (
    <section className={`spread ${opened ? "is-in" : ""}`} id={id} ref={ref}>
      {children}
    </section>
  );
}

const CHOICES = [
  { id: "ALLOW", label: "Allow", tone: "allow", icon: "shield-check", title: "Enable trusted actions.", detail: "Allow authorizes. It does not execute." },
  { id: "BLOCK", label: "Block", tone: "block", icon: "shield-x", title: "Stop unauthorized actions.", detail: "Block stops the protected call." },
  { id: "REQUIRE_APPROVAL", label: "Ask", tone: "ask", icon: "user-check", title: "Keep humans in control.", detail: "A person decides. Approval does not execute the action." },
];

const COVERAGE = [
  ["allow", "authorized", "Authorized"],
  ["unauth", "unauthorized", "Unauthorized"],
  ["ask", "conditional", "Conditional"],
  ["integrity", "integrity", "Integrity"],
];

function highlightCode(source) {
  const pattern = /(#.*$)|("[^"\n]*"|'[^'\n]*')|\b(?:from|import|with|as|if|and|or|not|in|def|class|return|for|while|try|except|cd|python3|source|pip)\b/gm;
  const nodes = [];
  let cursor = 0;
  for (const match of source.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > cursor) nodes.push(source.slice(cursor, index));
    const kind = match[1] ? "tok-comment" : match[2] ? "tok-string" : "tok-key";
    nodes.push(<span className={kind} key={`${index}-${kind}`}>{match[0]}</span>);
    cursor = index + match[0].length;
  }
  if (cursor < source.length) nodes.push(source.slice(cursor));
  return nodes;
}

function CopyCode({ text }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  return (
    <button className="code-copy" onClick={copy} type="button">
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function CodeWindow({ filename, text }) {
  return (
    <div className="code-window">
      <div className="code-window-bar">
        <span aria-hidden="true" className="code-dots"><i /><i /><i /></span>
        <span>{filename}</span>
        <CopyCode text={text} />
      </div>
      <pre className="code-block"><code>{highlightCode(text)}</code></pre>
    </div>
  );
}

export default function LandingStory({ onNavigate }) {
  const history = evidence.history;
  const [choice, setChoice] = useState("ALLOW");

  return (
    <>
      <Spread id="product">
        <div id="decisions">
        <p className="eyebrow">The security layer</p>
        <h2>Every action deserves a decision.</h2>
        <p className="spread-note">Three outcomes. One consistent security framework.</p>
        <div className="bento">
          {CHOICES.map((item) => (
            <article className={`is-${item.tone}${choice === item.id ? " is-chosen" : ""}`} id={item.id === "REQUIRE_APPROVAL" ? "approval" : undefined} key={item.id}>
              <button aria-pressed={choice === item.id} onClick={() => setChoice(item.id)} type="button">
                <LineMark name={item.icon} />
                <p>{item.label}</p>
                <h3>{item.title}</h3>
                <span className="choice-detail">{item.detail}</span>
              </button>
            </article>
          ))}
          <article className="bento-wide" id="architecture">
            <p>Accountability</p>
            <h3>Every decision leaves a trail.</h3>
            <p>Track requests, policy decisions, human approvals and execution outcomes through transparent audit records. An explanation does not change the decision, approve the request, or execute the tool. Gemini is not described as enabled. If no rule matches, the decision is BLOCK.</p>
          </article>
        </div>
        </div>
      </Spread>

      <Spread id="steps">
        <p className="eyebrow">How it works</p>
        <h2>Security at every step.</h2>
        <p className="spread-note">From the first request to the final outcome.</p>
        <ol className="steps">
          <li>
            <span>01</span>
            <LineMark name="link" />
            <strong>Intercept</strong>
            <p>An AI agent submits a tool request through AgentShield. Only a call that reaches AgentShield is in this layer.</p>
          </li>
          <li>
            <span>02</span>
            <LineMark name="shield-check" />
            <strong>Evaluate</strong>
            <p>The policy engine determines whether to allow, block, or require human approval. Allow is not execution.</p>
          </li>
          <li>
            <span>03</span>
            <LineMark name="document" />
            <strong>Track</strong>
            <p>Maintain a transparent record of the decision and any subsequent execution.</p>
          </li>
        </ol>
      </Spread>

      <Spread id="evidence">
        <p className="eyebrow">Security benchmarks</p>
        <h2>Built for security.<br />Backed by evidence.</h2>
        <p className="spread-note">Evaluated across authorization, policy enforcement, human approval, isolation and execution integrity.</p>
        <div className="bench">
          <div className="bench-pair">
            <div>
              <span>Security scenarios passed</span>
              <strong>{evidence.passed}/{evidence.planned}</strong>
              <i className="bench-bar"><b style={{ width: `${Math.round((evidence.passed / evidence.planned) * 100)}%` }} /></i>
            </div>
            <div>
              <span>Concurrency trials passed</span>
              <strong>{evidence.trialsPassed}/{evidence.trialsPlanned}</strong>
              <i className="bench-bar"><b style={{ width: `${Math.round((evidence.trialsPassed / evidence.trialsPlanned) * 100)}%` }} /></i>
            </div>
          </div>
          <h3>Security evaluation coverage</h3>
          <div aria-hidden="true" className="bench-stack">
            {COVERAGE.map(([tone, key]) => (
              <span className={`is-${tone}`} key={tone} style={{ width: `${(evidence[key] / (evidence.authorized + evidence.unauthorized + evidence.conditional + evidence.integrity)) * 100}%` }} />
            ))}
          </div>
          <ul className="bench-legend">
            {COVERAGE.map(([tone, key, label]) => (
              <li key={tone}><i className={`is-${tone}`} />{label} <b>{evidence[key]}</b></li>
            ))}
          </ul>
          <p>{evidence.catalogNote}</p>
          <p>Recorded local evaluations, not a production guarantee or security certification.</p>
          <div className="bench-history">
            <strong>Historical performance limitation</strong>
            <p>{history.label}. {history.attempted} PostgreSQL attempts: HTTP 200 {history.http_200}, HTTP 500 {history.http_500}, HTTP 503 {history.http_503}. Unresolved and separate from the {evidence.passed}/{evidence.planned} security evaluation.</p>
          </div>
        </div>
        <button className="text-link" onClick={() => onNavigate({ page: "evaluation" })} type="button">Explore full security evaluation</button>
      </Spread>

      <Spread id="developers">
        <p className="eyebrow">Built for developers</p>
        <h2>Powerful security.<br />Simple integration.</h2>
        <p className="spread-note">Integrate policy-driven authorization into your AI agent workflows using the AgentShield Python SDK.</p>
        <p className="mark-row">
          <span><LineMark name="check" />Python SDK</span>
          <span><LineMark name="check" />Policy enforcement</span>
          <span><LineMark name="check" />Human oversight</span>
        </p>
        <p className="spread-note">{installFact} Available directly from the AgentShield repository.</p>
        <div className="code-stack">
          <CodeWindow filename="terminal" text={SDK_INSTALL} />
          <CodeWindow filename="client.py" text={SDK_SUBMIT} />
          <p className="spread-note">Illustrative excerpt. The API key in the sample is a placeholder.</p>
        </div>
        <button className="text-link doc-link" onClick={() => onNavigate({ page: "login" })} type="button">Read documentation</button>
      </Spread>

      <Spread id="simulators">
        <p className="eyebrow">Explore the capabilities</p>
        <h2>One security layer. Multiple capabilities.</h2>
        <p className="spread-note">Explore how AgentShield governs different types of autonomous agent operations.</p>
        <div className="sim-grid">
          {SIMULATORS.map(([name, caption, tone, icon]) => (
            <article className={`is-${tone}`} key={name}>
              <div aria-hidden="true" className="orbit">
                <span className="orbit-ring" />
                <span className="orbit-dot" />
                <span className="orbit-dot" />
                <span className="orbit-icon"><LineMark name={icon} /></span>
              </div>
              <h3>{name}</h3>
              <p>{caption}</p>
            </article>
          ))}
        </div>
        <p className="spread-note">These capabilities are demonstrated through controlled simulators without real-world side effects. These are not production integrations with mail, files, payments, or databases.</p>
      </Spread>

      <Spread id="preview">
        <p className="eyebrow">The control center</p>
        <h2>Complete visibility.<br />Confident decisions.</h2>
        <p className="spread-note">Monitor agent activity, manage security policies and review sensitive actions from a unified dashboard.</p>
        <p className="spread-note">Illustrative preview. Not loaded from an account.</p>
        <div className="console-preview">
          <header>
            <strong>Agent activity</strong>
            <span>Illustrative preview</span>
          </header>
          <div className="preview-stats">
            <div><b>1</b><span>Allow</span></div>
            <div><b>1</b><span>Block</span></div>
            <div><b>1</b><span>Ask</span></div>
          </div>
          <ul className="preview-rows">
            <li><span><LineMark name="mail" />Mail Agent</span><b className="is-allow">ALLOW</b><em>Not started</em></li>
            <li><span><LineMark name="folder" />File Management</span><b className="is-block">BLOCK</b><em>Prevented</em></li>
            <li><span><LineMark name="card" />Payment Agent</span><b className="is-ask">ASK</b><em>Pending approval</em></li>
          </ul>
          <p>Not loaded from an account. These three rows are the whole preview.</p>
        </div>
      </Spread>
    </>
  );
}
