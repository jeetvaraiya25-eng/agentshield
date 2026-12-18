import React, { useState } from "react";
import { AgentPicker, Button, EmptyState, ErrorState, formatDate, getErrorMessage, Icon, LoadingState, Modal, PageHeading, Panel } from "../components/Ui.jsx";
import { api } from "../services/api.js";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import {
  MAX_CONDITIONS,
  MAX_MEMBERS,
  MAX_POLICIES,
  TOOL_CONTRACTS,
  conditionFromStored,
  contractFor,
  emptyCondition,
  legacyAllowOverlap,
  operatorLabel,
  summarizePolicy,
  validateConditionalPolicy,
} from "../services/policy-conditions.js";
import { POLICY_EFFECTS, policyFieldLabel, validatePolicyCreate, validatePolicyUpdate } from "../services/policies.js";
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
  const [removeTarget, setRemoveTarget] = useState(null);
  const [deleteConflict, setDeleteConflict] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const total = policies.page?.total;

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
      if (requestError?.status === 409) policies.refresh();
      return requestError;
    } finally {
      setBusy(false);
    }
    return null;
  }

  async function remove() {
    if (!removeTarget || deleteConflict) return;
    const revision = Number(removeTarget.revision);
    if (!Number.isInteger(revision) || revision < 0) {
      setError("This policy has no revision. Reload the list before deleting it.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.deletePolicy(removeTarget.id, revision);
      setRemoveTarget(null);
      setNotice("Policy deleted. The agent was not deleted.");
      policies.refresh();
    } catch (requestError) {
      if (requestError?.status === 409) {
        setDeleteConflict(true);
        policies.refresh();
        return;
      }
      setError(getErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function setEnabled(policy, enabled) {
    setError("");
    try {
      await api.updatePolicy(policy.id, { enabled, expected_revision: policy.revision });
      policies.refresh();
    } catch (requestError) {
      setError(requestError?.status === 409
        ? "The policy changed before this update was saved. The list was reloaded."
        : getErrorMessage(requestError));
      policies.refresh();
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
          <p className="policy-usage">{Number.isFinite(total) ? `${total} of ${MAX_POLICIES} policies. Enabled and disabled policies both count.` : "Policy count unavailable."} {Number.isFinite(total) && total >= MAX_POLICIES ? "New policies cannot be added until one is deleted." : ""}</p>
          {policies.items.length ? (
            <div className="table-scroll">
              <table className="activity-table">
                <thead><tr><th>Name</th><th>Tool</th><th>Action</th><th>Effect</th><th>Kind</th><th>Conditions</th><th>Priority</th><th>State</th><th>Created</th><th></th></tr></thead>
                <tbody>
                  {policies.items.map((policy) => {
                    const argumentAware = Number(policy.semantics_version) === 2;
                    const count = Array.isArray(policy.conditions) ? policy.conditions.length : 0;
                    return (
                      <tr key={policy.id}>
                        <td>{policy.name}</td>
                        <td>{policyFieldLabel(policy.tool)}</td>
                        <td>{policyFieldLabel(policy.action)}</td>
                        <td>{effectLabel[policy.effect] || "Unrecognized"}</td>
                        <td>{argumentAware ? "Argument-aware" : "Legacy"}</td>
                        <td><div className="condition-summary">{count} · {summarizePolicy(policy)}</div></td>
                        <td>{policy.priority}</td>
                        <td>{policy.enabled ? "Enabled" : "Disabled"}</td>
                        <td>{formatDate(policy.created_at)}</td>
                        <td className="row-actions">
                          <Button onClick={() => setEnabled(policy, !policy.enabled)} size="sm" type="button" variant="secondary">{policy.enabled ? "Disable" : "Enable"}</Button>
                          <Button onClick={() => setEditor({ mode: "edit", policy })} size="sm" type="button" variant="secondary">Edit</Button>
                          <Button onClick={() => { setDeleteConflict(false); setRemoveTarget({ id: policy.id, revision: policy.revision }); }} size="sm" type="button" variant="secondary">Delete</Button>
                        </td>
                      </tr>
                    );
                  })}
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
          policies={policies.items}
          serverError={error}
        />
      )}
      {removeTarget && (
        <Modal description="Delete this policy only. The agent and its other policies stay in place. This uses the revision loaded in the list." onClose={() => setRemoveTarget(null)} title="Delete policy">
          <div className="form-actions">
            {deleteConflict && <p className="settings-note">The policy changed. The list was reloaded. This delete was not submitted again.</p>}
            <Button onClick={() => setRemoveTarget(null)} type="button" variant="secondary">Cancel</Button>
            <Button disabled={busy || deleteConflict} onClick={remove} type="button" variant="deny">{busy ? "Deleting…" : "Delete policy"}</Button>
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
            <p>A legacy rule uses priority. A lower number wins, and equal priority chooses Block, then Require approval, then Allow. An argument-aware Allow that does not match does not narrow a broader legacy Allow. A matching argument-aware Block or Require approval takes precedence. Conditions in one policy all have to match. Empty conditions are unconditional. If nothing authorizes the request, the result is block.</p>
          </div>
        </div>
      </section>
    </div>
  );
}

function PolicyEditor({ agentId, editor, busy, onClose, onSave, policies, serverError }) {
  const policy = editor.policy;
  const storedVersion = Number(policy?.semantics_version) === 2 ? 2 : 1;
  const [name, setName] = useState(policy?.name || "");
  const [description, setDescription] = useState(policy?.description || "");
  const [kind, setKind] = useState(editor.mode === "create" ? "argument" : storedVersion === 2 ? "argument" : "legacy");
  const [tool, setTool] = useState(policy?.tool || "payments");
  const [action, setAction] = useState(policy?.action || "charge");
  const [effect, setEffect] = useState(policy?.effect || "REQUIRE_APPROVAL");
  const [priority, setPriority] = useState(policy?.priority ?? 100);
  const [enabled, setEnabled] = useState(policy?.enabled !== false);
  const [conditions, setConditions] = useState(
    Array.isArray(policy?.conditions) && policy.conditions.length
      ? policy.conditions.map(conditionFromStored)
      : [emptyCondition(policy?.tool || "payments")],
  );
  const [confirmUnconditional, setConfirmUnconditional] = useState(false);
  const [confirmDowngrade, setConfirmDowngrade] = useState(false);
  const [errors, setErrors] = useState([]);
  const [conflict, setConflict] = useState(false);
  const contract = contractFor(tool);
  const overlap = kind === "argument" && effect === "ALLOW"
    ? legacyAllowOverlap(policies, tool, contract?.action || action)
    : [];
  const removingRestrictions = kind === "argument" && effect === "ALLOW" && conditions.length === 0;
  const downgrading = editor.mode === "edit" && storedVersion === 2 && kind === "legacy";

  function chooseTool(next) {
    setTool(next);
    const nextContract = contractFor(next);
    if (nextContract) {
      setAction(nextContract.action);
      setConditions([emptyCondition(next)]);
    }
  }

  function updateCondition(index, patch) {
    setConditions((current) => current.map((item, itemIndex) => {
      if (itemIndex !== index) return item;
      const next = { ...item, ...patch };
      if (patch.field || patch.operator) {
        const field = contract?.fields[next.field];
        if (field && !field.operators.includes(next.operator)) next.operator = field.operators[0];
        if (patch.operator || patch.field) next.value = emptyCondition(tool).value && next.operator === "eq" ? "" : next.value;
        if (next.operator === "in" || next.operator === "not_in") next.value = Array.isArray(item.value) ? item.value : [""];
        if (next.operator === "email_domain") next.value = { domain: "", include_subdomains: false };
        if (!["in", "not_in", "email_domain"].includes(next.operator) && (Array.isArray(next.value) || typeof next.value === "object")) next.value = "";
      }
      return next;
    }));
  }

  async function submit(event) {
    event.preventDefault();
    if (conflict) return;
    if (kind === "legacy") {
      const result = editor.mode === "create"
        ? validatePolicyCreate({ agentId, name, description, tool, action, effect, priority, enabled })
        : validatePolicyUpdate({ tool, action, effect, priority, enabled });
      setErrors(downgrading && !confirmDowngrade ? ["Confirm the switch to a legacy policy. It removes the stored argument conditions."] : result.errors);
      if (!result.ok || (downgrading && !confirmDowngrade)) return;
      const body = editor.mode === "edit" && downgrading
        ? { ...result.body, semantics_version: 1, conditions: [], expected_revision: policy.revision }
        : editor.mode === "edit"
          ? { ...result.body, expected_revision: policy.revision }
          : result.body;
      const failure = await onSave(body, policy?.id);
      if (failure?.status === 409) setConflict(true);
      return;
    }
    const common = editor.mode === "create"
      ? validatePolicyCreate({ agentId, name, description, tool, action: contract?.action, effect, priority, enabled })
      : validatePolicyUpdate({ tool, action: contract?.action, effect, priority, enabled });
    const prepared = conditions.map((item) => {
      const field = contract?.fields[item.field];
      if (field?.kind === "table" && item.value !== "orders") return { ...item, value: "customers" };
      return item;
    });
    const conditional = validateConditionalPolicy({
      tool,
      action: contract?.action,
      effect,
      conditions: prepared,
      confirmUnconditional,
    });
    const nextErrors = [...common.errors, ...conditional.errors];
    setErrors(nextErrors);
    if (!common.ok || !conditional.ok) return;
    const body = {
      ...common.body,
      tool,
      action: contract.action,
      semantics_version: 2,
      conditions: conditional.conditions,
    };
    if (editor.mode === "edit") body.expected_revision = policy.revision;
    const failure = await onSave(body, policy?.id);
    if (failure?.status === 409) setConflict(true);
  }

  return (
    <Modal description="A legacy rule uses priority. An argument-aware Allow that does not match does not narrow a broader legacy Allow. A matching argument-aware Block or Require approval takes precedence. Empty conditions are unconditional. No match is block." onClose={onClose} title={editor.mode === "create" ? "Add policy" : "Edit policy"} wide>
      <form className="form-stack" onSubmit={submit}>
        <label className="field">
          <span>Name</span>
          <input disabled={editor.mode === "edit"} maxLength={120} onChange={(event) => setName(event.target.value)} required={editor.mode === "create"} value={name} />
        </label>
        {editor.mode === "edit" && <p className="settings-note">Name and description stay as stored. This form does not send null conditions.</p>}
        {editor.mode === "create" && (
          <label className="field">
            <span>Description</span>
            <input maxLength={2048} onChange={(event) => setDescription(event.target.value)} value={description} />
          </label>
        )}
        <label className="field">
          <span>Policy type</span>
          <select onChange={(event) => { const next = event.target.value; setKind(next); if (next === "argument" && !contractFor(tool)) chooseTool("payments"); }} value={kind}>
            <option value="argument">Argument-aware policy</option>
            <option value="legacy">Legacy tool and action policy</option>
          </select>
        </label>
        <p className="settings-note">{kind === "argument"
          ? "Argument-aware rules add conditions for one exact tool and action. A conditional Allow does not restrict requests it does not match."
          : "A legacy rule matches the tool and action only. Priority decides among legacy matches. Leave a field blank, or enter * or any, to match every value."}</p>
        {kind === "argument" ? (
          <div className="field-row">
            <label className="field">
              <span>Tool</span>
              <select onChange={(event) => chooseTool(event.target.value)} value={contract ? tool : "payments"}>
                {Object.entries(TOOL_CONTRACTS).map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Action</span>
              <input readOnly value={contract?.action || ""} />
            </label>
          </div>
        ) : (
          <div className="field-row">
            <label className="field"><span>Tool</span><input maxLength={80} onChange={(event) => setTool(event.target.value)} value={tool} /></label>
            <label className="field"><span>Action</span><input maxLength={80} onChange={(event) => setAction(event.target.value)} value={action} /></label>
          </div>
        )}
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
        <p className="settings-note">Priority orders legacy rules. It cannot let an Allow override a matching argument-aware Block or Require approval.</p>
        <label className="field checkbox-field">
          <input checked={enabled} onChange={(event) => setEnabled(event.target.checked)} type="checkbox" />
          <span>Enabled. A disabled policy does not match.</span>
        </label>
        {kind === "argument" && (
          <fieldset>
            <legend>Conditions</legend>
            <p className="settings-note">All conditions in this policy must match. At most {MAX_CONDITIONS} conditions and {MAX_MEMBERS} values in a list.</p>
            {conditions.map((condition, index) => (
              <ConditionFields
                condition={condition}
                contract={contract}
                index={index}
                key={`${condition.field}-${index}`}
                onChange={(patch) => updateCondition(index, patch)}
                onRemove={() => setConditions((current) => current.filter((_, itemIndex) => itemIndex !== index))}
              />
            ))}
            <Button disabled={conditions.length >= MAX_CONDITIONS} onClick={() => setConditions((current) => [...current, emptyCondition(tool)])} type="button" variant="secondary">Add condition</Button>
          </fieldset>
        )}
        {overlap.length > 0 && (
          <div className="inline-error" role="status">
            These enabled legacy Allow policies may still authorize requests outside the new conditions: {overlap.map((item) => item.name).join(", ")}. This warning does not prove the set is safe. Those policies stay in place. Review them in the policy list before relying on this Allow.
          </div>
        )}
        {removingRestrictions && (
          <label className="field checkbox-field">
            <input checked={confirmUnconditional} onChange={(event) => setConfirmUnconditional(event.target.checked)} type="checkbox" />
            <span>I understand this unconditional Allow matches every request for this tool and action.</span>
          </label>
        )}
        {downgrading && (
          <label className="field checkbox-field">
            <input checked={confirmDowngrade} onChange={(event) => setConfirmDowngrade(event.target.checked)} type="checkbox" />
            <span>Switch to a legacy policy and remove the stored argument conditions.</span>
          </label>
        )}
        <p className="settings-note">Summary: {effectLabel[effect] || effect} {kind === "argument" ? `${tool}/${contract?.action || ""}` : `${tool || "any"}/${action || "any"}`}. {kind === "argument" ? (conditions.length ? conditions.map((item) => `${item.field} ${operatorLabel(item.operator)}`).join("; ") : "No conditions, so this rule is unconditional.") : "Legacy tool and action match."}</p>
        {errors.map((item) => <div className="inline-error" key={item} role="alert">{item}</div>)}
        {serverError && <div className="inline-error" role="alert">{serverError}</div>}
        {conflict && <p className="settings-note">The saved policy changed. Close this form and edit the reloaded policy. This form was not submitted again.</p>}
        <div className="form-actions">
          <Button onClick={onClose} type="button" variant="secondary">Cancel</Button>
          <Button disabled={busy || conflict} type="submit">{busy ? "Saving…" : "Save policy"}</Button>
        </div>
      </form>
    </Modal>
  );
}

function ConditionFields({ condition, contract, index, onChange, onRemove }) {
  const field = contract?.fields[condition.field];
  const operators = field?.operators || [];
  return (
    <div className="condition-card">
      <div className="field-row">
        <label className="field">
          <span>Field</span>
          <select onChange={(event) => onChange({ field: event.target.value })} value={condition.field}>
            {Object.entries(contract?.fields || {}).map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Operator</span>
          <select onChange={(event) => onChange({ operator: event.target.value })} value={condition.operator}>
            {operators.map((item) => <option key={item} value={item}>{operatorLabel(item)}</option>)}
          </select>
        </label>
      </div>
      {field?.hint && <p className="settings-note">{field.hint}</p>}
      <ValueFields condition={condition} field={field} onChange={onChange} />
      <Button onClick={onRemove} type="button" variant="secondary">Remove condition {index + 1}</Button>
    </div>
  );
}

function ValueFields({ condition, field, onChange }) {
  if (condition.operator === "email_domain") {
    const value = condition.value && typeof condition.value === "object" ? condition.value : { domain: "", include_subdomains: false };
    return (
      <>
        <label className="field">
          <span>Domain</span>
          <input onChange={(event) => onChange({ value: { ...value, domain: event.target.value } })} value={value.domain || ""} />
        </label>
        <label className="field checkbox-field">
          <input checked={value.include_subdomains === true} onChange={(event) => onChange({ value: { ...value, include_subdomains: event.target.checked } })} type="checkbox" />
          <span>Include subdomains. example.com does not match example.com.evil.</span>
        </label>
      </>
    );
  }
  if (condition.operator === "in" || condition.operator === "not_in") {
    const members = Array.isArray(condition.value) ? condition.value : [""];
    return (
      <div>
        {members.map((member, index) => (
          <label className="field" key={`${index}`}>
            <span>Value {index + 1}</span>
            <input onChange={(event) => onChange({ value: members.map((item, itemIndex) => itemIndex === index ? event.target.value : item) })} value={member} />
          </label>
        ))}
        <Button disabled={members.length >= MAX_MEMBERS} onClick={() => onChange({ value: [...members, ""] })} type="button" variant="secondary">Add value</Button>
      </div>
    );
  }
  if (field?.kind === "table") {
    const selected = condition.value === "orders" ? "orders" : "customers";
    return (
      <label className="field">
        <span>Table</span>
        <select onChange={(event) => onChange({ value: event.target.value })} value={selected}>
          <option value="customers">customers</option>
          <option value="orders">orders</option>
        </select>
      </label>
    );
  }
  return (
    <label className="field">
      <span>Value</span>
      <input onChange={(event) => onChange({ value: event.target.value })} value={condition.value ?? ""} />
    </label>
  );
}
