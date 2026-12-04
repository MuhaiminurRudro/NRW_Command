import type { SeriesPoint, ValueBand } from "../api/types";

interface Props {
  title: string;
  unit: string;
  points: SeriesPoint[];
  value: (p: SeriesPoint) => number | null;
  band: ValueBand | null | undefined;
}

const W = 520;
const H = 80;
const PAD = 4;
const DATA_FLAGS = new Set(["billing_batch", "stale", "estimated"]);

/** Daily values with the R1 baseline band (median ± 2σ). Flagged days are hollow; the latest day is highlighted. */
export function Sparkline({ title, unit, points, value, band }: Props) {
  const vals = points.map(value);
  const nums = vals.filter((v): v is number => v != null);
  if (nums.length < 2) return <div className="spark muted small">{title}: not enough data</div>;
  const lo = Math.min(...nums, band?.low ?? Infinity);
  const hi = Math.max(...nums, band?.high ?? -Infinity);
  const span = hi - lo || 1;
  const x = (i: number) => PAD + (i * (W - 2 * PAD)) / (points.length - 1);
  const y = (v: number) => H - PAD - ((v - lo) * (H - 2 * PAD)) / span;
  const path = vals
    .map((v, i) => (v == null ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`))
    .filter(Boolean)
    .join(" L ");
  const lastIdx = vals.length - 1;
  const last = vals[lastIdx];
  const outside = last != null && band?.high != null && band?.low != null && (last > band.high || last < band.low);

  return (
    <figure className="spark" aria-label={`${title} sparkline`}>
      <figcaption>
        <strong>{title}</strong>{" "}
        <span className={outside ? "spark-out" : "muted"}>
          latest {last != null ? last.toFixed(1) : "—"} {unit}
        </span>{" "}
        {band?.median != null && (
          <span className="muted small">
            · baseline {band.median.toFixed(1)} (band {band.low?.toFixed(1)}–{band.high?.toFixed(1)})
          </span>
        )}
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img">
        {band?.low != null && band?.high != null && (
          <rect x={PAD} width={W - 2 * PAD} y={y(band.high)} height={Math.max(1, y(band.low) - y(band.high))} className="spark-band" />
        )}
        {band?.median != null && <line x1={PAD} x2={W - PAD} y1={y(band.median)} y2={y(band.median)} className="spark-median" />}
        <path d={`M ${path}`} className="spark-line" />
        {vals.map((v, i) =>
          v == null ? null : (
            <circle
              key={points[i].ts}
              cx={x(i)}
              cy={y(v)}
              r={i === lastIdx ? 3.5 : 1.6}
              className={`${i === lastIdx ? (outside ? "spark-last-out" : "spark-last") : "spark-dot"} ${
                points[i].flags.some((f) => DATA_FLAGS.has(f)) ? "spark-flagged" : ""
              }`}
            >
              <title>
                {points[i].ts.slice(0, 10)}: {v.toFixed(1)} {unit}
                {points[i].flags.length ? ` (flags: ${points[i].flags.join(", ")})` : ""}
              </title>
            </circle>
          ),
        )}
      </svg>
      <div className="spark-axis muted small">
        <span>{points[0].ts.slice(5, 10)}</span>
        <span>{points[lastIdx].ts.slice(5, 10)}</span>
      </div>
    </figure>
  );
}
