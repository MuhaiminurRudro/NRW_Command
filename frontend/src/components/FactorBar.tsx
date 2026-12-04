import type { Factor } from "../api/types";
import { ROLE_SHORT } from "../format";

/** Stacked bar of each role's contribution to the fused evidence, plus the impact multiplier. */
export function FactorBar({ factors }: { factors: Factor[] }) {
  const signal = factors.filter((f) => f.role !== "impact");
  const impact = factors.find((f) => f.role === "impact");
  const title = signal
    .map(
      (f) =>
        `${ROLE_SHORT[f.role]}: score ${fmt(f.score)} × weight ${fmt(f.weight)} = ${fmt(f.contribution)} (${f.status})` +
        (f.note ? `\n   ${f.note}` : ""),
    )
    .concat(impact ? [`${ROLE_SHORT.impact}: ×${impact.multiplier?.toFixed(2)}`] : [])
    .join("\n");

  return (
    <div className="factor-bar" title={title}>
      <div className="track">
        {signal.map((f) =>
          f.status === "down" ? (
            <span key={f.role} className="seg seg-down">
              {ROLE_SHORT[f.role].split(" ")[0]} unavailable
            </span>
          ) : (
            <span
              key={f.role}
              className={`seg seg-${f.role} ${f.status === "degraded" ? "seg-degraded" : ""}`}
              style={{ width: `${Math.max(0, (f.contribution ?? 0) * 100)}%` }}
            />
          ),
        )}
      </div>
      {impact?.multiplier != null && <span className="impact">×{impact.multiplier.toFixed(2)}</span>}
    </div>
  );
}

function fmt(v: number | null | undefined) {
  return v == null ? "—" : v.toFixed(2);
}
