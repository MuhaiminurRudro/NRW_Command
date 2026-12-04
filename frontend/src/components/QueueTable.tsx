import type { QueueItem } from "../api/types";
import { ACTION_LABEL, PATTERN_LABEL, hasLiveDataIssue, metricsState, pressureState } from "../format";
import { FactorBar } from "./FactorBar";

const MAX_CAVEATS = 2;
const FIELD_ACTIONS = new Set(["acoustic_survey", "check_feed"]);
const COMMITTED = new Set(["assigned", "acknowledged", "in_progress"]);

/** Crew line under the next step: assigned on the case, recommended, queued (capacity / no crew), or desk work. */
function crewLine(item: QueueItem): { text: string; tone: string } {
  const rec = item.next_step.crew_recommendation;
  const c = item.case;
  if (c && c.assignee && COMMITTED.has(c.status) && (!rec || rec === c.assignee)) {
    return { text: `Assigned → ${c.assignee} (${c.status.replace("_", " ")})`, tone: "crew-assigned" };
  }
  if (rec) return { text: `Recommend ${rec}`, tone: "muted" };
  if (FIELD_ACTIONS.has(item.next_step.action)) {
    const queued = /\((Queued[^)]*)\)/.exec(item.next_step.text)?.[1];
    return { text: (queued ?? "Queued - no crew available").replace(" - ", " – "), tone: "crew-queued" };
  }
  return { text: "No crew needed", tone: "muted" };
}

interface Props {
  items: QueueItem[];
  asOf: string;
  selected?: string | null;
  onSelect?: (dma: string) => void;
}

export function QueueTable({ items, asOf, selected, onSelect }: Props) {
  if (items.length === 0) {
    return <p className="empty">No items in the queue.</p>;
  }
  return (
    <table className="queue">
      <colgroup>
        <col className="c-rank" />
        <col className="c-dma" />
        <col className="c-pattern" />
        <col className="c-factors" />
        <col className="c-conf" />
        <col className="c-age" />
        <col className="c-step" />
        <col className="c-case" />
      </colgroup>
      <thead>
        <tr>
          <th>#</th>
          <th>DMA</th>
          <th>Pattern</th>
          <th>Ranking factors</th>
          <th>Confidence</th>
          <th>Data age</th>
          <th>Next safe step</th>
          <th>Case</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => {
          const degraded = hasLiveDataIssue(item);
          const pressure = pressureState(item, asOf);
          const metrics = metricsState(item, asOf);
          const shownCaveats = item.caveats.slice(0, MAX_CAVEATS);
          const hiddenCaveats = item.caveats.slice(MAX_CAVEATS);
          return (
            <tr
              key={item.dma_id}
              className={`${degraded ? "row-degraded" : ""} ${onSelect ? "clickable" : ""} ${selected === item.dma_id ? "row-selected" : ""}`}
              onClick={onSelect ? () => onSelect(item.dma_id) : undefined}
              onKeyDown={onSelect ? (e) => e.key === "Enter" && onSelect(item.dma_id) : undefined}
              tabIndex={onSelect ? 0 : undefined}
              aria-label={onSelect ? `${item.dma_id} rank ${item.rank}, open evidence` : undefined}
            >
              <td className="rank">{item.rank}</td>
              <td>
                <div className="dma-id">{item.dma_id}</div>
                <div className="muted">{item.dma_name}</div>
                <div className="score">priority {item.priority_score.toFixed(1)}</div>
              </td>
              <td>
                {item.patterns.map((p) => (
                  <span key={p} className={`chip chip-${p}`}>
                    {PATTERN_LABEL[p]}
                  </span>
                ))}
                {item.rules_fired.length > 0 && <div className="muted small">rules {item.rules_fired.join(", ")}</div>}
              </td>
              <td>
                <FactorBar factors={item.factors} />
              </td>
              <td>
                <span className={`badge band-${item.confidence.band}`}>
                  {item.confidence.band.toUpperCase()} {item.confidence.value.toFixed(2)}
                </span>
                {item.review_required && <div className="badge review">REVIEW REQUIRED</div>}
              </td>
              <td>
                <div className={`age age-${pressure.level}`} title="Latest pressure reading, measured from the simulated clock">
                  {pressure.text}
                </div>
                <div className={`age age-${metrics.level}`} title="Latest daily DMA metrics row, measured from the simulated clock">
                  {metrics.text}
                </div>
                {shownCaveats.map((c) => (
                  <div key={c} className="muted small caveat" title={c}>
                    {c}
                  </div>
                ))}
                {hiddenCaveats.length > 0 && (
                  <div className="muted small more" title={hiddenCaveats.join("\n\n")}>
                    +{hiddenCaveats.length} more caveat{hiddenCaveats.length > 1 ? "s" : ""}
                  </div>
                )}
              </td>
              <td>
                <div>{ACTION_LABEL[item.next_step.action]}</div>
                <div className={`small ${crewLine(item).tone}`}>{crewLine(item).text}</div>
              </td>
              <td>
                {item.case ? (
                  <>
                    <div>{item.case.case_id}</div>
                    <span className={`case-status cs-${item.case.status}`}>{item.case.status.replace("_", " ")}</span>
                    {item.case.owner ? (
                      <div className="muted small">owner {item.case.owner}</div>
                    ) : (
                      item.case.status === "new" && <div className="muted small">unassigned</div>
                    )}
                    {item.case.assignee && <div className="muted small">→ {item.case.assignee}</div>}
                  </>
                ) : (
                  <span className="muted">—</span>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
