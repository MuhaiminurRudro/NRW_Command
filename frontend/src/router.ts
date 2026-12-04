// Minimal client-side router: path + query string, history API. nginx serves index.html for every path.
import { useEffect, useState } from "react";

export interface Location {
  path: string;
  query: URLSearchParams;
}

const EVENT = "nrw:navigate";

function current(): Location {
  return { path: window.location.pathname || "/", query: new URLSearchParams(window.location.search) };
}

export function navigate(to: string, { replace = false } = {}) {
  if (to === window.location.pathname + window.location.search) return;
  if (replace) window.history.replaceState(null, "", to);
  else window.history.pushState(null, "", to);
  window.dispatchEvent(new Event(EVENT));
}

/** Update one query parameter on the current path (null removes it). */
export function setQuery(key: string, value: string | null) {
  const q = new URLSearchParams(window.location.search);
  if (value === null) q.delete(key);
  else q.set(key, value);
  const s = q.toString();
  navigate(window.location.pathname + (s ? `?${s}` : ""));
}

export function useLocation(): Location {
  const [loc, setLoc] = useState<Location>(current);
  useEffect(() => {
    const on = () => setLoc(current());
    window.addEventListener("popstate", on);
    window.addEventListener(EVENT, on);
    return () => {
      window.removeEventListener("popstate", on);
      window.removeEventListener(EVENT, on);
    };
  }, []);
  return loc;
}
