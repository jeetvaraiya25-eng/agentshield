export const PAGE_SIZE = 20;

export function appendUnique(current, incoming) {
  const seen = new Set(current.map((item) => item?.id));
  const next = current.slice();
  for (const item of incoming || []) {
    if (!item || seen.has(item.id)) continue;
    seen.add(item.id);
    next.push(item);
  }
  return next;
}

export function pageSummary(loaded, total) {
  if (!Number.isFinite(total)) return `Loaded ${loaded}. The API did not provide a total.`;
  return `Loaded ${loaded} of ${total}.`;
}

export function pageForIdentity(identity, state) {
  if (state.loadedIdentity !== identity) {
    return { items: [], page: null, loading: true, loadingMore: false, error: null };
  }
  return {
    items: state.items,
    page: state.page,
    loading: state.loading,
    loadingMore: state.loadingMore,
    error: state.error,
  };
}
