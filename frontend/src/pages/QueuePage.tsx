import type { QueueResponse } from "../api/types";
import { QueueTable } from "../components/QueueTable";
import { hasLiveDataIssue, priorityTier } from "../format";
import { setQuery } from "../router";

interface Props {
  live: QueueResponse | undefined;
  selectedDma: string | null;
}

export function QueuePage({ live, selectedDma }: Props) {
  const items = live?.items ?? [];
  const urgent = items.filter((i) => priorityTier(i.priority_score) === "urgent").length;
  const review = items.filter((i) => i.review_required).length;
  const dataIssues = items.filter(hasLiveDataIssue).length;
  return (
    <>
      <div className="page-head">
        <div>
          <h2>Investigation queue</h2>
          <div className="sub">
            {items.length} areas ranked by suspected loss, confidence and impact. Click a row to see why.
          </div>
        </div>
        {live && (
          <div className="summary" aria-label="Queue summary">
            <span className={`stat ${urgent ? "tone-bad" : ""}`}>
              <strong>{urgent}</strong> act now
            </span>
            <span className={`stat ${review ? "tone-warn" : ""}`}>
              <strong>{review}</strong> need review
            </span>
            <span className={`stat ${dataIssues ? "tone-warn" : ""}`}>
              <strong>{dataIssues}</strong> with data issues
            </span>
          </div>
        )}
      </div>
      {live && (
        <div className="panel panel-flush">
          <QueueTable items={items} asOf={live.as_of} selected={selectedDma} onSelect={(dma) => setQuery("dma", dma)} />
        </div>
      )}
      {live && (
        <div className="legend" aria-label="Ranking factor legend">
          <span>Bar = what drives the rank:</span>
          <span><span className="sw seg-temporal" />Flow anomalies</span>
          <span><span className="sw seg-hydraulic" />Pressure &amp; work orders</span>
          <span><span className="sw seg-reports" />Citizen reports</span>
          <span><span className="sw seg-temporal seg-degraded" />striped = degraded input</span>
        </div>
      )}
    </>
  );
}
