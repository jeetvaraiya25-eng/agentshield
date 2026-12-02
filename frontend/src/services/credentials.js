export function presentCredential(row) {
  const revoked = row?.status === "revoked" || row?.revoked_at != null;
  return {
    id: typeof row?.id === "string" ? row.id : "",
    keyId: typeof row?.key_id === "string" ? row.key_id : "",
    hint: typeof row?.key_hint === "string" ? row.key_hint : "",
    status: revoked ? "revoked" : row?.status === "active" ? "active" : "unrecognized",
    createdAt: row?.created_at || "",
    revokedAt: row?.revoked_at || null,
  };
}

export function additionalCredentialKeepsOlderKeys() {
  return true;
}

export function releaseOneTimeSecret(state) {
  return { ...state, apiKey: "" };
}

export function credentialCanAuthorize(status) {
  return status === "active";
}
