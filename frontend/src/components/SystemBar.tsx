import { useEffect, useRef, useState } from "react";
import type { SystemStatus } from "../api/types";
import { ROLE_PLAIN, ROLE_SHORT, utcShort } from "../format";

interface Props {
  status: SystemStatus | undefined;
  error: boolean;
}

type Tone = "ok" | "warn" | "bad";
const ROLES = ["temporal", "hydraulic", "reports", "impact"] as const;

/** Problems first, in the order an operator should care about them. Empty = all systems normal. */
function issues(status: SystemStatus | undefined, error: boolean): { text: string; tone: Tone }[] {
  if (error) return [{ text: "Server unreachable", tone: "bad" }];
  if (!status) return [];
  const out: { text: string; tone: Tone }[] = [];
  if (status.read_only) out.push({ text: "Database read-only", tone: "bad" });
  if (status.ranker.startsWith("fallback")) out.push({ text: "Fallback ranker — manual review", tone: "bad" });
  for (const r of ROLES) {
    const s = status.roles?.[r];
    const open = status.breakers?.[r] && status.breakers[r].state !== "closed";
    const code = ROLE_SHORT[r].split(" ")[0];
    if (s === "down" || s === "not_loaded") out.push({ text: `${code} unavailable${open ? " ⚡" : ""}`, tone: "bad" });
    else if (s === "degraded") out.push({ text: `${code} degraded`, tone: "warn" });
  }
  if (status.global_ingest_status === "degraded") out.push({ text: "Ingest degraded", tone: "warn" });
  if (status.global_ingest_status === "down") out.push({ text: "Ingest down", tone: "bad" });
  return out;
}

/**
 * System health in one place: a single indicator in the top bar ("All systems normal" or the first problem),
 * expanding into the full status (clock, ingest, the four roles with circuit breakers, ranker, database, versions).
 */
export function SystemBar({ status, error }: Props) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const list = issues(status, error);
  const tone: Tone = list.some((i) => i.tone === "bad") ? "bad" : list.length ? "warn" : "ok";
  const label = list.length ? list[0].text + (list.length > 1 ? `  +${list.length - 1}` : "") : "All systems normal";
  const ingest = error ? "down" : (status?.global_ingest_status ?? "unknown");

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => root.current && !root.current.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="health" ref={root}>
      <button
        className={`health-btn tone-${tone}`}
        aria-expanded={open}
        aria-controls="health-panel"
        aria-label={`System status: ${label}. Show details`}
        title={label}
        onClick={() => setOpen(!open)}
      >
        <span className={`dot ${tone}`} />
        <span className="health-label">{label}</span>
      </button>

      {/* Always in the DOM (hidden when closed) so assistive tech and tests can read it without opening it. */}
      <div id="health-panel" className="health-panel" role="dialog" aria-label="System status" hidden={!open}>
        <h4>Clock (simulated)</h4>
        <div className="health-row">
          <span className="what">As of</span>
          <span>
            {status ? `${status.as_of_dhaka} Dhaka` : "—"} <span className="muted small">{status ? utcShort(status.as_of) : ""}</span>
          </span>
        </div>

        <h4>Data and models</h4>
        <div className="health-row">
          <span className="what">Data ingest</span>
          <span className={`pill ingest-${ingest}`}>{ingest}</span>
        </div>
        <div className="roles" aria-label="Intelligence role health">
          {ROLES.map((r) => {
            // When the API is unreachable the last known role health is not trustworthy: show it as unknown.
            const s = error ? "not_loaded" : (status?.roles?.[r] ?? "not_loaded");
            const br = error ? undefined : status?.breakers?.[r];
            const brOpen = br && br.state !== "closed";
            return (
              <div className="health-row" key={r}>
                <span className="what">
                  {ROLE_PLAIN[r]}
                  <span className="mono">{ROLE_SHORT[r].split(" ")[0]}</span>
                </span>
                <span
                  className={`pill role-${s} ${brOpen ? "breaker-pill" : ""}`}
                  title={`${ROLE_SHORT[r]}: ${error ? "unknown (API unreachable)" : s}${
                    brOpen ? ` · circuit breaker ${br.state.replace("_", "-")} (${br.last_error ?? "failures"})` : ""
                  }`}
                >
                  {error ? "unknown" : s === "not_loaded" ? "not loaded" : s}
                  {brOpen ? " ⚡" : ""}
                </span>
              </div>
            );
          })}
        </div>
        <div className="health-row">
          <span className="what">Ranking model</span>
          {status?.ranker.startsWith("fallback") && !error ? (
            <span className="pill ranker-fallback" title={`Ranker ${status.ranker}: the learned ranker is unavailable`}>
              Fallback ranker — manual review
            </span>
          ) : (
            <span className={`pill ${error ? "role-not_loaded" : "role-ok"}`}>{error ? "unknown" : "learned"}</span>
          )}
        </div>
        <div className="health-row">
          <span className="what">Database</span>
          {status?.read_only && !error ? (
            <span className="pill role-down" title={`Database unavailable; cached at ${status.read_only.cached_at_dhaka} Dhaka`}>
              DB read-only
            </span>
          ) : (
            <span className={`pill ${error ? "role-not_loaded" : "role-ok"}`}>{error ? "unknown" : "ok"}</span>
          )}
        </div>

        <h4>Versions</h4>
        <div className="versions muted small">
          ranker: {status?.ranker ?? "—"} · policy: {status?.policy_version ?? "—"} · app {status?.app_version ?? "—"}
        </div>
      </div>
    </div>
  );
}
