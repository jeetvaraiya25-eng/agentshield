import { useEffect, useState } from "react";

export function prefersReducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function useInView(threshold = 0.22) {
  const [node, setNode] = useState(null);
  const [seen, setSeen] = useState(false);

  useEffect(() => {
    if (!node || seen) return undefined;
    if (prefersReducedMotion()) {
      setSeen(true);
      return undefined;
    }
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) setSeen(true);
      },
      { threshold },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [node, seen, threshold]);

  return [setNode, seen];
}
