import { useEffect, useRef, useState } from "react";
import { appendUnique } from "../services/pagination.js";

export function usePagedList(identity, loadPage) {
  const [items, setItems] = useState([]);
  const [page, setPage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState(null);
  const requestId = useRef(0);
  const loadPageRef = useRef(loadPage);
  loadPageRef.current = loadPage;

  useEffect(() => {
    const id = ++requestId.current;
    setItems([]);
    setPage(null);
    setLoading(true);
    setError(null);
    loadPageRef.current(null).then(
      (result) => {
        if (id !== requestId.current) return;
        setItems(result.items || []);
        setPage(result.page || null);
        setLoading(false);
      },
      (requestError) => {
        if (id !== requestId.current) return;
        setError(requestError);
        setLoading(false);
      },
    );
  }, [identity]);

  async function more() {
    if (!page?.nextCursor || loadingMore) return;
    const id = ++requestId.current;
    const cursor = page.nextCursor;
    setLoadingMore(true);
    setError(null);
    try {
      const result = await loadPageRef.current(cursor);
      if (id !== requestId.current) return;
      setItems((current) => appendUnique(current, result.items || []));
      setPage(result.page || null);
    } catch (requestError) {
      if (id === requestId.current) setError(requestError);
    } finally {
      if (id === requestId.current) setLoadingMore(false);
    }
  }

  return {
    items,
    page,
    loading,
    loadingMore,
    error,
    more,
    refresh: () => {
      const id = ++requestId.current;
      setLoading(true);
      setError(null);
      loadPageRef.current(null).then(
        (result) => {
          if (id !== requestId.current) return;
          setItems(result.items || []);
          setPage(result.page || null);
          setLoading(false);
        },
        (requestError) => {
          if (id !== requestId.current) return;
          setError(requestError);
          setLoading(false);
        },
      );
    },
  };
}
