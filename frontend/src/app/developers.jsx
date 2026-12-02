import React, { useState } from "react";
import { Button, PageHeading, Panel } from "../components/Ui.jsx";
import { SDK_APPROVAL, SDK_BLOCKED, SDK_EXECUTE, SDK_FACTS, SDK_INSTALL, SDK_SUBMIT, SDK_UNCERTAIN, SIMULATED_OPERATIONS } from "../services/sdk-guide.js";

const EXAMPLES = [
  ["Install from this repository", SDK_INSTALL],
  ["Submit an action and read its status", SDK_SUBMIT],
  ["Execute only a stored allow decision", SDK_EXECUTE],
  ["Handle a blocked action", SDK_BLOCKED],
  ["Handle human approval", SDK_APPROVAL],
  ["Handle an uncertain outcome", SDK_UNCERTAIN],
];

export function DevelopersPage() {
  return (
    <div className="page-content">
      <PageHeading description="The SDK talks to the AgentShield API. It does not approve actions or call a real external tool." title="SDK and integration" />
      <Panel title="What integration requires">
        <ol>
          <li>Create an agent in this dashboard and copy its one-time API key. The key is not stored here.</li>
          <li>Configure the backend URL. Use HTTPS except for localhost, 127.0.0.1, or ::1.</li>
          <li>Pass the agent id to the client. submit requires it.</li>
          <li>Install the SDK from this repository. It is not a PyPI package.</li>
          <li>Submit actions through the client. A program that calls a tool directly is outside these policies.</li>
        </ol>
        <ul>{SDK_FACTS.map((fact) => <li key={fact}>{fact}</li>)}</ul>
      </Panel>
      <Panel title="Simulated operations">
        <p>These four operations are harmless simulators. They do not send email, delete files, charge payments, or read an external database.</p>
        <ul>{SIMULATED_OPERATIONS.map(([tool, action, fields]) => <li key={`${tool}/${action}`}><code>{tool}/{action}</code>: {fields}</li>)}</ul>
        <p>You can register more than one agent and give each agent its own policies.</p>
      </Panel>
      {EXAMPLES.map(([title, code]) => <Example key={title} title={title} code={code} />)}
      <Panel title="Credential revocation">
        <p>Revoke a key from the agent page. That request does not revoke the agent's other keys. After revocation, the key cannot authorize future SDK requests. The SDK does not reconstruct or store a key that was shown once.</p>
      </Panel>
    </div>
  );
}

function Example({ title, code }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  return (
    <Panel actions={<Button onClick={copy} size="sm" type="button" variant="secondary">{copied ? "Copied" : "Copy"}</Button>} title={title}>
      <pre className="safe-block">{code}</pre>
    </Panel>
  );
}
