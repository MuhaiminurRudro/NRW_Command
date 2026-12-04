import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, getOperatorRole, setOperatorRole } from "./api/client";
import type { OperatorRole } from "./api/types";
import { SystemBar } from "./components/SystemBar";
import { RoleSwitch } from "./components/RoleSwitch";
import { EvidenceDrawer } from "./components/EvidenceDrawer";
import { QueuePage } from "./pages/QueuePage";
import { CasesPage } from "./pages/CasesPage";
import { MapPage } from "./pages/MapPage";
import { DataPage } from "./pages/DataPage";
import { AdminPage } from "./pages/AdminPage";
import { navigate, setQuery, useLocation } from "./router";
import { ReadOnlyContext } from "./readOnly";

export const REFRESH_MS = 5000;

const TABS: { path: string; label: string }[] = [
  { path: "/", label: "Queue" },
  { path: "/map", label: "Map" },
  { path: "/cases", label: "Cases" },
  { path: "/data", label: "Data & scenarios" },
  { path: "/admin", label: "Admin" },
];

function tabFor(path: string): string {
  if (path.startsWith("/cases")) return "/cases";
  return TABS.some((t) => t.path === path) ? path : "/";
}

export default function App() {
  const [role, setRole] = useState<OperatorRole>(getOperatorRole());
  const loc = useLocation();
  const status = useQuery({ queryKey: ["status"], queryFn: api.systemStatus, refetchInterval: REFRESH_MS });
  const queue = useQuery({ queryKey: ["queue"], queryFn: api.queue, refetchInterval: REFRESH_MS });

  // Live data only: the queue is served from the latest fusion snapshot (no mock fallback since Phase 4).
  const live = queue.data && queue.data.snapshot_id !== null ? queue.data : undefined;
  const fallbackRanker = live?.ranker.startsWith("fallback") ?? false;
  const apiDown = status.isError || queue.isError;
  // Read-only mode (plan 7.6): the API is up but serving cached data because the database failed.
  const readOnly = status.data?.read_only ?? queue.data?.read_only ?? null;
  const tab = tabFor(loc.path);

  const selectedDma = loc.query.get("dma");
  const selected = live?.items.find((i) => i.dma_id === selectedDma);
  const closeDrawer = useCallback(() => setQuery("dma", null), []);

  // The drawer opens below the system bar and tabs so AS OF, role health and the role switcher stay visible.
  const chrome = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = chrome.current;
    if (!el) return;
    const set = () =>
      document.documentElement.style.setProperty("--chrome-h", `${el.getBoundingClientRect().height}px`);
    set();
    const ro = new ResizeObserver(set);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const changeRole = (r: OperatorRole) => {
    setOperatorRole(r);
    setRole(r);
  };

  return (
    <ReadOnlyContext.Provider value={readOnly}>
      <div className="app">
        <div ref={chrome}>
          <SystemBar status={status.data} error={apiDown} />
          <nav className="tabs" aria-label="Sections">
            {TABS.map((t) => (
              <a
                key={t.path}
                href={t.path}
                className={tab === t.path ? "active" : ""}
                aria-current={tab === t.path ? "page" : undefined}
                onClick={(e) => {
                  e.preventDefault();
                  navigate(t.path);
                }}
              >
                {t.label}
              </a>
            ))}
            <RoleSwitch role={role} onRoleChange={changeRole} />
          </nav>
        </div>
        {apiDown && (
          <div className="banner banner-error">
            API unreachable — showing the last known data, received at{" "}
            {queue.dataUpdatedAt ? new Date(queue.dataUpdatedAt).toLocaleTimeString("en-GB") : "—"} (browser time). Do
            not act on it without checking.
          </div>
        )}
        {readOnly && !apiDown && (
          <div className="banner banner-error banner-readonly" role="alert">
            Read-only — database unavailable. Showing data cached at {readOnly.cached_at_dhaka} Dhaka (
            {new Date(readOnly.cached_at).toLocaleTimeString("en-GB")} browser time). Case actions, uploads and replays
            are disabled until it recovers
            {readOnly.retry_in_s != null ? `; next retry in about ${Math.ceil(readOnly.retry_in_s)} s` : ""}.
          </div>
        )}
        {!live && (
          <div className="banner banner-mock">
            No queue snapshot yet. The platform computes one at startup and after every ingest
            {queue.isError ? " (API unreachable)" : ""}.
          </div>
        )}
        {fallbackRanker && (
          <div className="banner banner-error">Fallback ranker (MCDA) in use — every item needs manual review.</div>
        )}
        <main className={apiDown ? "stale-view" : ""}>
          {tab === "/" && <QueuePage live={live} selectedDma={selectedDma} />}
          {tab === "/map" && <MapPage selectedDma={selectedDma} />}
          {tab === "/cases" && <CasesPage key={role} path={loc.path} query={loc.query} items={live?.items ?? []} />}
          {tab === "/data" && <DataPage />}
          {tab === "/admin" && <AdminPage status={status.data} />}
          <p className="footnote muted small">
            Decision support only. The system never dispatches crews, changes billing or controls valves. Every
            assignment is a human decision.
          </p>
        </main>
        {selectedDma &&
          (tab === "/" || tab === "/map") &&
          (selected && live ? (
            <EvidenceDrawer
              key={selected.dma_id}
              item={selected}
              asOf={live.as_of}
              snapshotId={live.snapshot_id}
              onClose={closeDrawer}
            />
          ) : (
            live && (
              <aside className="drawer" role="dialog" aria-label={`Evidence for ${selectedDma}`}>
                <header className="drawer-head">
                  <div className="drawer-title">{selectedDma}</div>
                  <button className="close" onClick={closeDrawer} aria-label="Close evidence drawer">
                    ✕
                  </button>
                </header>
                <div className="drawer-body">
                  <p className="muted">{selectedDma} is not in the current queue snapshot.</p>
                </div>
              </aside>
            )
          ))}
      </div>
    </ReadOnlyContext.Provider>
  );
}
