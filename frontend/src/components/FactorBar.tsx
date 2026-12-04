import type { Factor } from "../api/types";
import { ROLE_PLAIN, ROLE_SHORT } from "../format";

/** Thin stacked bar: each role's share of the fused evidence. Hover for the numbers; the drawer explains them. */
export function FactorBar({ factors }: { factors: Factor[] }) {
  const signal = factors.filter((f) => f.role !== "impact");
  const impact = factors.find((f) => f.role === "impact");
  const down = signal.filter((f) => f.status === "down");
  const title = signal
    .map(
      (f) =>
        `${ROLE_PLAIN[f.role]} (${ROLE_SHORT[f.role].split(" ")[0]}): ${f.status === "down" ? "unavailable" : `contributes ${fmt(f.contribution)}`}` +
        (f.status === "degraded" ? " (degraded input)" : "") +
        (f.note ? `\n   ${f.note}` : ""),
    )
    .concat(impact?.multiplier != null ? [`Impact multiplier ×${impact.multiplier.toFixed(2)}`] : [])
    .join("\n");

  return (
    <div className="factor-bar" title={title}>
      <div className="track" aria-hidden="true">
        {signal
          .filter((f) => f.status !== "down")
          .map((f) => (
            <span
              key={f.role}
              className={`seg seg-${f.role} ${f.status === "degraded" ? "seg-degraded" : ""}`}
              style={{ width: `${Math.max(0, (f.contribution ?? 0) * 100)}%` }}
            />
          ))}
      </div>
      {/* An unavailable role has no segment; the row's data issues (Confidence column) say why. */}
      {down.map((f) => (
        <span key={f.role} className="seg-down sr-only">
          {ROLE_SHORT[f.role].split(" ")[0]} unavailable
        </span>
      ))}
    </div>
  );
}

function fmt(v: number | null | undefined) {
  return v == null ? "—" : v.toFixed(2);
}
