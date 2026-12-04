import React, { useState } from "react";
import { AgentPicker, Button, EmptyState, ErrorState, formatDate, getErrorMessage, Icon, LoadingState, Modal, PageHeading, Panel } from "../components/Ui.jsx";
import { api } from "../services/api.js";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import { POLICY_EFFECTS, POLICY_EVALUATION_TEXT, policyFieldLabel, validatePolicyCreate, validatePolicyUpdate } from "../services/policies.js";
import { usePagedList } from "./paging.jsx";

const effectLabel = {
  ALLOW: "Allow",
  BLOCK: "Block",
  REQUIRE_APPROVAL: "Require approval",
};

export function PoliciesPage({ agentId, onOpenAgents, onSelectAgent, revision = 0 }) {
  const agents = usePagedList(`agents:${revision}`, (cursor) => api.listAgents({ limit: PAGE_SIZE, cursor: cursor || undefined }));
  const policies = usePagedList(`${agentId}:${revision}`, (cursor) =>
    agentId ? api.listPolicies(agentId, { limit: PAGE_SIZE, cursor: cursor || undefined }) : Promise.resolve({ items: [], page: { total: 0, nextCursor: null } }),
  );
  const [editor, setEditor] = useState(null);
  const [removeId, setRemoveId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function save(body, policyId) {
    setBusy(true);
    setError("");
    try {
      if (policyId) await api.updatePolicy(policyId, body);
      else await api.createPolicy(body);
      setEditor(null);
      setNotice(policyId ? "Policy updated." : "Policy created. Existing policies were left in place.");
      policies.refresh();
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError("");
    try {
      await api.deletePolicy(removeId);
      setRemoveId("");
      setNotice("Policy deleted. The agent was not deleted.");
      policies.refresh();
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function setEnabled(policy, enabled) {
    setError("");
    try {
      await api.updatePolicy(policy.id, { enabled });
      policies.refresh();
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    }
  }

  return (
    <div className="page-content">
      <PageHeading
        actions={agentId ? <Button onClick={() => setEditor({ mode: "create" })} size="sm" type="button"><Icon name="plus" size={14} /> Add policy</Button> : null}
        description="Define what your AI agents are allowed to do."
        title="Policies"
      />
      <div className="field">
        <label htmlFor="policy-agent" id="policy-agent-label">Agent</label>
        <AgentPicker agents={agents.items} buttonId="policy-agent" labelledBy="policy-agent-label" onChange={onSelectAgent} value={agentId} />
      </div>
      {agents.page?.nextCursor && <Button onClick={agents.more} size="sm" type="button" variant="secondary">Load more agents</Button>}
      {error && <div className="inline-error page-error" role="alert">{error}</div>}
      {notice && <p className="settings-note" role="status">{notice}</p>}
      {!agentId ? (
        <Panel className="picker-empty">
          <EmptyState
            action={!agents.loading && agents.page?.total === 0 ? <Button onClick={onOpenAgents} type="button">Go to Agents</Button> : null}
            className="is-agents"
            description="Select an agent to view and manage its security policies."
            icon="shield"
            title="No agent selected"
          />
        </Panel>
      ) : policies.loading ? <LoadingState label="Loading policies…" /> : policies.error && !policies.items.length ? (
        <ErrorState error={policies.error} onRetry={policies.refresh} />
      ) : (
        <Panel title="Policies for this agent">
          {policies.items.length ? (
            <div className="table-scroll">
              <table className="activity-table">
                <thead><tr><th>Name</th><th>Tool</th><th>Action</th><th>Effect</th><th>Priority</th><th>State</th><th>Created</th><th></th></tr></thead>
                <tbody>
                  {policies.items.map((policy) => (
                    <tr key={policy.id}>
                      <td>{policy.name}</td>
                      <td>{policyFieldLabel(policy.tool)}</td>
                      <td>{policyFieldLabel(policy.action)}</td>
                      <td>{effectLabel[policy.effect] || "Unrecognized"}</td>
                      <td>{policy.priority}</td>
                      <td>{policy.enabled ? "Enabled" : "Disabled"}</td>
                      <td>{formatDate(policy.created_at)}</td>
                      <td className="row-actions">
                        <Button onClick={() => setEnabled(policy, !policy.enabled)} size="sm" type="button" variant="secondary">{policy.enabled ? "Disable" : "Enable"}</Button>
                        <Button onClick={() => setEditor({ mode: "edit", policy })} size="sm" type="button" variant="secondary">Edit</Button>
                        <Button onClick={() => setRemoveId(policy.id)} size="sm" type="button" variant="secondary">Delete</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="table-footer">
                <span>{pageSummary(policies.items.length, policies.page?.total)}</span>
                {policies.page?.nextCursor && <Button disabled={policies.loadingMore} onClick={policies.more} size="sm" type="button" variant="secondary">Load more</Button>}
              </div>
            </div>
          ) : (
            <EmptyState description="This agent has no policies. Unmatched requests are blocked." icon="policies" title="No policies" />
          )}
        </Panel>
      )}
      {editor && (
        <PolicyEditor
          agentId={agentId}
          busy={busy}
          editor={editor}
          onClose={() => setEditor(null)}
          onSave={save}
          serverError={error}
        />
      )}
      {removeId && (
        <Modal description="Delete this policy only. The agent and its other policies stay in place." onClose={() => setRemoveId("")} title="Delete policy">
          <div className="form-actions">
            <Button onClick={() => setRemoveId("")} type="button" variant="secondary">Cancel</Button>
            <Button disabled={busy} onClick={remove} type="button" variant="deny">Delete policy</Button>
          </div>
        </Modal>
      )}
      <section className="guide">
        <h2>Policy decisions</h2>
        <div className="guide-cards">
          <article className="is-allow"><Icon name="shield" size={18} /><strong>Allow</strong><span>Authorize trusted actions.</span></article>
          <article className="is-block"><Icon name="xCircle" size={18} /><strong>Block</strong><span>Prevent restricted actions.</span></article>
          <article className="is-ask"><Icon name="agents" size={18} /><strong>Require approval</strong><span>Request human approval.</span></article>
        </div>
        <div className="guide-note">
          <Icon name="info" size={18} />
          <div>
            <strong>How policies work</strong>
            <p>Lower priority numbers take precedence. At equal priority, Block wins over Require approval, which wins over Allow. If no enabled policy matches, the action is blocked.</p>
          </div>
        </div>
      </section>
    </div>
  );
}

function PolicyEditor({ agentId, editor, busy, onClose, onSave, serverError }) {
  const policy = editor.policy;
  const [name, setName] = useState(policy?.name || "");
  const [description, setDescription] = useState(policy?.description || "");
  const [tool, setTool] = useState(policy?.tool || "");
  const [action, setAction] = useState(policy?.action || "");
  const [effect, setEffect] = useState(policy?.effect || "REQUIRE_APPROVAL");
  const [priority, setPriority] = useState(policy?.priority ?? 100);
  const [enabled, setEnabled] = useState(policy?.enabled !== false);
  const [errors, setErrors] = useState([]);

  function submit(event) {
    event.preventDefault();
    const result = editor.mode === "create"
      ? validatePolicyCreate({ agentId, name, description, tool, action, effect, priority, enabled })
      : validatePolicyUpdate({ tool, action, effect, priority, enabled });
    setErrors(result.errors);
    if (result.ok) onSave(result.body, policy?.id);
  }

  return (
    <Modal description={POLICY_EVALUATION_TEXT} onClose={onClose} title={editor.mode === "create" ? "Add policy" : "Edit policy"} wide>
      <form className="form-stack" onSubmit={submit}>
        <label className="field">
          <span>Name</span>
          <input disabled={editor.mode === "edit"} maxLength={120} onChange={(event) => setName(event.target.value)} required={editor.mode === "create"} value={name} />
        </label>
        {editor.mode === "edit" && <p className="settings-note">PolicyUpdate does not include name or description, so those fields stay as stored.</p>}
        {editor.mode === "create" && (
          <label className="field">
            <span>Description</span>
            <input maxLength={2048} onChange={(event) => setDescription(event.target.value)} value={description} />
          </label>
        )}
        <div className="field-row">
          <label className="field"><span>Tool</span><input maxLength={80} onChange={(event) => setTool(event.target.value)} value={tool} /></label>
          <label className="field"><span>Action</span><input maxLength={80} onChange={(event) => setAction(event.target.value)} value={action} /></label>
        </div>
        <p className="settings-note">Leave a field blank, or enter * or any, to match every value.</p>
        <div className="field-row">
          <label className="field">
            <span>Effect</span>
            <select onChange={(event) => setEffect(event.target.value)} value={effect}>
              {POLICY_EFFECTS.map((item) => <option key={item} value={item}>{effectLabel[item]}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Priority</span>
            <input min="0" onChange={(event) => setPriority(event.target.value)} step="1" type="number" value={priority} />
          </label>
        </div>
        <label className="field checkbox-field">
          <input checked={enabled} onChange={(event) => setEnabled(event.target.checked)} type="checkbox" />
          <span>Enabled. A disabled policy does not match.</span>
        </label>
        {errors.map((item) => <div className="inline-error" key={item} role="alert">{item}</div>)}
        {serverError && <div className="inline-error" role="alert">{serverError}</div>}
        <div className="form-actions">
          <Button onClick={onClose} type="button" variant="secondary">Cancel</Button>
          <Button disabled={busy} type="submit">{busy ? "Saving…" : "Save policy"}</Button>
        </div>
      </form>
    </Modal>
  );
}
