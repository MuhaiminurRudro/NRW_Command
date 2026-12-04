import type { QueueResponse } from "../api/types";
import { QueueTable } from "../components/QueueTable";
import { setQuery } from "../router";

interface Props {
  live: QueueResponse | undefined;
  selectedDma: string | null;
}

export function QueuePage({ live, selectedDma }: Props) {
  const items = live?.items ?? [];
  return (
    <>
      <h2>
        Ranked investigation queue <span className="muted small">({items.length} items · click a row for evidence)</span>
      </h2>
      {live && (
        <div className="legend muted small" aria-label="Ranking factor legend">
          Ranking factors: <span className="sw seg-temporal" /> R1 Temporal <span className="sw seg-hydraulic" /> R2
          Hydraulic <span className="sw seg-reports" /> R3 Reports · bar length = weighted contribution to fused
          evidence · <span className="sw seg-temporal seg-degraded" /> hatched = degraded input · ×N = R4 impact
          multiplier · hatched row = live data late, frozen or missing (hover a bar for role notes)
        </div>
      )}
      {live && <QueueTable items={items} asOf={live.as_of} selected={selectedDma} onSelect={(dma) => setQuery("dma", dma)} />}
    </>
  );
}
