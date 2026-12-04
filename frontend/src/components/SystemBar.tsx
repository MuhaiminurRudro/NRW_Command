import type { SystemStatus } from "../api/types";
import { ROLE_SHORT, utcShort } from "../format";

interface Props {
  status: SystemStatus | undefined;
  error: boolean;
}

export function SystemBar({ status, error }: Props) {
  const ingest = error ? "down" : (status?.global_ingest_status ?? "unknown");
  return (
    <header className="system-bar">
      <div className="brand">
        <strong>NRW Command</strong>
        <span className="muted">Leak prioritization · decision support only</span>
      </div>

      <div className="clock" title="Simulated clock (AS_OF). All ages are measured from this time.">
        <span className="label">AS OF</span>
        <span className="big">{status ? `${status.as_of_dhaka} Dhaka` : "—"}</span>
        <span className="muted">{status ? utcShort(status.as_of) : ""}</span>
      </div>

      <div className={`pill ingest-${ingest}`} title="Global ingest status">
        Ingest: {ingest}
      </div>

      {status?.read_only && !error && (
        <div
          className="pill role-down"
          title={`Database unavailable; cached at ${status.read_only.cached_at_dhaka} Dhaka`}
        >
          DB read-only
        </div>
      )}

      <div className="roles" aria-label="Intelligence role health">
        {(["temporal", "hydraulic", "reports", "impact"] as const).map((r) => {
          // When the API is unreachable the last known role health is not trustworthy: show it as unknown.
          const s = error ? "not_loaded" : (status?.roles?.[r] ?? "not_loaded");
          const br = error ? undefined : status?.breakers?.[r];
          const open = br && br.state !== "closed";
          return (
            <span
              key={r}
              className={`pill role-${s} ${open ? "breaker-pill" : ""}`}
              title={`${ROLE_SHORT[r]}: ${error ? "unknown (API unreachable)" : s}${
                open ? ` · circuit breaker ${br.state.replace("_", "-")} (${br.last_error ?? "failures"})` : ""
              }`}
            >
              {ROLE_SHORT[r]}
              {open ? " ⚡" : ""}
            </span>
          );
        })}
      </div>

      {status?.ranker.startsWith("fallback") && !error && (
        <div className="pill ranker-fallback" title={`Ranker ${status.ranker}: the learned ranker is unavailable`}>
          Fallback ranker — manual review
        </div>
      )}

      <div className="versions muted">
        <div>ranker: {status?.ranker ?? "—"}</div>
        <div>policy: {status?.policy_version ?? "—"}</div>
      </div>
    </header>
  );
}
