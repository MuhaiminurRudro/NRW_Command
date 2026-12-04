import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, getOperatorRole, setOperatorRole } from "./api/client";
import type { OperatorRole } from "./api/types";
import { SystemBar } from "./components/SystemBar";
import { QueueTable } from "./components/QueueTable";

const REFRESH_MS = 5000;

export default function App() {
  const [role, setRole] = useState<OperatorRole>(getOperatorRole());
  const status = useQuery({ queryKey: ["status"], queryFn: api.systemStatus, refetchInterval: REFRESH_MS });
  const queue = useQuery({ queryKey: ["queue"], queryFn: api.queue, refetchInterval: REFRESH_MS });

  // Live data only: the queue is served from the latest fusion snapshot (no mock fallback since Phase 4).
  const live = queue.data && queue.data.snapshot_id !== null ? queue.data : undefined;
  const items = live?.items ?? [];
  const fallbackRanker = live?.ranker.startsWith("fallback") ?? false;
  const apiDown = status.isError || queue.isError;

  const changeRole = (r: OperatorRole) => {
    setOperatorRole(r);
    setRole(r);
  };

  return (
    <div className="app">
      <SystemBar status={status.data} error={status.isError} role={role} onRoleChange={changeRole} />
      {apiDown && (
        <div className="banner banner-error">
          API unreachable — showing the last known queue, received at{" "}
          {queue.dataUpdatedAt ? new Date(queue.dataUpdatedAt).toLocaleTimeString("en-GB") : "—"} (browser time). Do
          not act on it without checking.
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
        <h2>
          Ranked investigation queue <span className="muted small">({items.length} items)</span>
        </h2>
        {live && (
          <div className="legend muted small" aria-label="Ranking factor legend">
            Ranking factors: <span className="sw seg-temporal" /> R1 Temporal <span className="sw seg-hydraulic" /> R2
            Hydraulic <span className="sw seg-reports" /> R3 Reports · bar length = weighted contribution to fused
            evidence · <span className="sw seg-temporal seg-degraded" /> hatched = degraded input · ×N = R4 impact
            multiplier · hatched row = live data late, frozen or missing (hover a bar for role notes)
          </div>
        )}
        {live && <QueueTable items={items} asOf={live.as_of} />}
        <p className="footnote muted small">
          Decision support only. The system never dispatches crews, changes billing or controls valves. Every
          assignment is a human decision.
        </p>
      </main>
    </div>
  );
}
