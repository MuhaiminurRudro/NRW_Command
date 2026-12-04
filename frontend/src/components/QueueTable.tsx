import type { QueueItem } from "../api/types";
import { ACTION_LABEL, PATTERN_LABEL, hasLiveDataIssue, priorityTier, rowIssues } from "../format";
import { FactorBar } from "./FactorBar";

const FIELD_ACTIONS = new Set(["acoustic_survey", "check_feed"]);
const COMMITTED = new Set(["assigned", "acknowledged", "in_progress"]);

/** Crew line under the next step: assigned on the case, recommended, queued (capacity / no crew), or desk work. */
function crewLine(item: QueueItem): { text: string; tone: string } {
  const rec = item.next_step.crew_recommendation;
  const c = item.case;
  if (c && c.assignee && COMMITTED.has(c.status) && (!rec || rec === c.assignee)) {
    return { text: `Assigned to ${c.assignee}`, tone: "crew-assigned" };
  }
  if (rec) return { text: `Suggested crew ${rec}`, tone: "muted" };
  if (FIELD_ACTIONS.has(item.next_step.action)) {
    const queued = /\((Queued[^)]*)\)/.exec(item.next_step.text)?.[1];
    return { text: (queued ?? "Queued - no crew available").replace(" - ", " – "), tone: "crew-queued" };
  }
  return { text: "No crew needed", tone: "muted" };
}

const BAND_LABEL = { high: "High", medium: "Medium", low: "Low" } as const;

interface Props {
  items: QueueItem[];
  asOf: string;
  selected?: string | null;
  onSelect?: (dma: string) => void;
}

/** The ranked queue: five columns, one idea each. Everything else is one click away in the drawer. */
export function QueueTable({ items, asOf, selected, onSelect }: Props) {
  if (items.length === 0) {
    return <p className="empty">No areas in the queue yet.</p>;
  }
  return (
    <table className="queue">
      <colgroup>
        <col className="c-rank" />
        <col className="c-dma" />
        <col className="c-signal" />
        <col className="c-conf" />
        <col className="c-step" />
      </colgroup>
      <thead>
        <tr>
          <th>Rank</th>
          <th>Area</th>
          <th>What we see</th>
          <th>Confidence</th>
          <th>Next safe step</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => {
          const degraded = hasLiveDataIssue(item);
          const issues = rowIssues(item, asOf);
          const crew = crewLine(item);
          const shown = item.patterns.filter((p) => p !== "normal");
          return (
            <tr
              key={item.dma_id}
              className={`${degraded ? "row-degraded" : ""} ${onSelect ? "clickable" : ""} ${selected === item.dma_id ? "row-selected" : ""}`}
              onClick={onSelect ? () => onSelect(item.dma_id) : undefined}
              onKeyDown={
                onSelect
                  ? (e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelect(item.dma_id);
                      }
                    }
                  : undefined
              }
              tabIndex={onSelect ? 0 : undefined}
              data-dma={item.dma_id}
              aria-label={onSelect ? `Rank ${item.rank}: ${item.dma_name} (${item.dma_id}). Press Enter for the evidence.` : undefined}
            >
              <td>
                <span className={`rank tier-${priorityTier(item.priority_score)}`} title={`Priority score ${item.priority_score.toFixed(1)}`}>
                  {item.rank}
                </span>
              </td>
              <td>
                <div className="dma-name">{item.dma_name}</div>
                <div className="dma-id">{item.dma_id}</div>
              </td>
              <td>
                <div className="signal-line">
                  {shown.length ? (
                    shown.map((p) => (
                      <span key={p} className={`chip chip-${p}`}>
                        {PATTERN_LABEL[p]}
                      </span>
                    ))
                  ) : (
                    <span className="chip chip-normal">{PATTERN_LABEL.normal}</span>
                  )}
                </div>
                <FactorBar factors={item.factors} />
              </td>
              <td>
                <div className="conf-cell">
                  <span className={`badge band-${item.confidence.band}`} title={`Confidence ${item.confidence.value.toFixed(2)}`}>
                    {BAND_LABEL[item.confidence.band]}
                  </span>
                  {item.review_required && <span className="badge review">Needs review</span>}
                </div>
                {issues.length > 0 && (
                  <div className="issues">
                    {issues.map((i) => (
                      <div key={i.text} className={`age age-${i.level}`} title="Measured from the simulated clock (AS OF)">
                        {i.text}
                      </div>
                    ))}
                  </div>
                )}
              </td>
              <td>
                <div className="step-name">{ACTION_LABEL[item.next_step.action]}</div>
                <div className={`small ${crew.tone}`}>{crew.text}</div>
                {item.case && (
                  <div className="case-ref">
                    {item.case.case_id}{" "}
                    <span className={`case-status cs-${item.case.status}`}>{item.case.status.replace("_", " ")}</span>
                  </div>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
