import React, { useState } from "react";
import { Button, EmptyState, ErrorState, formatDate, getErrorMessage, Icon, LoadingState, Modal, Panel } from "../components/Ui.jsx";
import { api } from "../services/api.js";
import { credentialCanAuthorize, presentCredential, releaseOneTimeSecret } from "../services/credentials.js";
import { PAGE_SIZE, pageSummary } from "../services/pagination.js";
import { usePagedList } from "./paging.jsx";

export function CredentialPanel({ agentId }) {
  const remote = usePagedList(agentId, (cursor) =>
    api.listCredentials(agentId, { limit: PAGE_SIZE, cursor: cursor || undefined }),
  );
  const [secret, setSecret] = useState("");
  const [copied, setCopied] = useState(false);
  const [confirmId, setConfirmId] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  function closeSecret() {
    setSecret("");
    setCopied(false);
    setSecret((current) => releaseOneTimeSecret({ apiKey: current }).apiKey);
  }

  async function generate() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await api.createCredential(agentId);
      if (typeof created?.api_key !== "string" || !created.api_key) {
        throw new Error("The credential was created, but its one-time key was not returned.");
      }
      setSecret(created.api_key);
      setNotice("The new key is active. Older keys stay active until you revoke each one.");
      remote.refresh();
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function revoke() {
    setBusy(true);
    setError("");
    try {
      await api.revokeCredential(agentId, confirmId);
      setConfirmId("");
      setNotice("This credential is revoked. It cannot authorize future requests. Other keys were not changed.");
      remote.refresh();
    } catch (requestError) {
      if (requestError?.status === 409) remote.refresh();
      setError(getErrorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function copyKey() {
    try {
      await navigator.clipboard.writeText(secret);
      setCopied(true);
    } catch {
      setError("Clipboard access was denied. Select the key and copy it manually.");
    }
  }

  return (
    <Panel
      actions={<Button disabled={busy} onClick={generate} size="sm" type="button"><Icon name="plus" size={14} /> Generate key</Button>}
      description="Generating a key does not revoke older keys. A revoked key cannot authorize future requests."
      title="Credentials"
    >
      {error && <div className="inline-error page-error" role="alert">{error}</div>}
      {notice && <p className="settings-note" role="status">{notice}</p>}
      {remote.loading ? <LoadingState label="Loading credentials…" /> : remote.error && !remote.items.length ? (
        <ErrorState error={remote.error} onRetry={remote.refresh} />
      ) : remote.items.length ? (
        <div className="table-scroll">
          <table className="activity-table">
            <thead><tr><th>Hint</th><th>Key id</th><th>State</th><th>Created</th><th>Revoked</th><th></th></tr></thead>
            <tbody>
              {remote.items.map((row) => {
                const credential = presentCredential(row);
                return (
                  <tr key={credential.id}>
                    <td>{credential.hint || "—"}</td>
                    <td>{credential.keyId || "—"}</td>
                    <td>{credentialCanAuthorize(credential.status) ? "Active" : credential.status === "revoked" ? "Revoked" : "Unrecognized"}</td>
                    <td>{formatDate(credential.createdAt)}</td>
                    <td>{formatDate(credential.revokedAt)}</td>
                    <td>
                      {credential.status === "active" && (
                        <Button onClick={() => setConfirmId(credential.id)} size="sm" type="button" variant="secondary">Revoke</Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="table-footer">
            <span>{pageSummary(remote.items.length, remote.page?.total)}</span>
            {remote.page?.nextCursor && (
              <Button disabled={remote.loadingMore} onClick={remote.more} size="sm" type="button" variant="secondary">Load more</Button>
            )}
          </div>
        </div>
      ) : (
        <EmptyState description="This agent has no stored credentials on this page." icon="agents" title="No credentials" />
      )}
      {secret && (
        <Modal description="Copy this key now. It is not shown again and it is not saved in this browser." onClose={closeSecret} title="One-time API key">
          <div className="created-key">
            <div className="key-warning"><Icon name="alert" size={17} /> Store this key in the agent runtime. Older keys remain active.</div>
            <label className="field"><span>Agent API key</span><input readOnly value={secret} /></label>
            <Button onClick={copyKey} type="button" variant="secondary"><Icon name="copy" size={15} />{copied ? "Copied" : "Copy key"}</Button>
            <div className="form-actions"><Button onClick={closeSecret} type="button">Done</Button></div>
          </div>
        </Modal>
      )}
      {confirmId && (
        <Modal description="Revoking this key stops it from authorizing future requests. Other keys for this agent stay as they are." onClose={() => setConfirmId("")} title="Revoke credential">
          <div className="form-actions">
            <Button onClick={() => setConfirmId("")} type="button" variant="secondary">Cancel</Button>
            <Button disabled={busy} onClick={revoke} type="button" variant="deny">Revoke key</Button>
          </div>
        </Modal>
      )}
    </Panel>
  );
}
