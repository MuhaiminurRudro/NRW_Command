import type { OperatorRole, SystemStatus } from "../api/types";
import { ROLE_SHORT, utcShort } from "../format";

interface Props {
  status: SystemStatus | undefined;
  error: boolean;
  role: OperatorRole;
  onRoleChange: (role: OperatorRole) => void;
}

const ROLE_OPTIONS: { value: OperatorRole; label: string }[] = [
  { value: "coordinator", label: "Control room coordinator" },
  { value: "crew_lead", label: "Crew / leak detection lead" },
  { value: "nrw_analyst", label: "NRW analyst" },
];

export function SystemBar({ status, error, role, onRoleChange }: Props) {
  const ingest = error ? "down" : status?.global_ingest_status ?? "unknown";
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

      <div className="roles" aria-label="Intelligence role health">
        {(["temporal", "hydraulic", "reports", "impact"] as const).map((r) => {
          // When the API is unreachable the last known role health is not trustworthy: show it as unknown.
          const s = error ? "not_loaded" : status?.roles?.[r] ?? "not_loaded";
          return (
            <span key={r} className={`pill role-${s}`} title={`${ROLE_SHORT[r]}: ${error ? "unknown (API unreachable)" : s}`}>
              {ROLE_SHORT[r]}
            </span>
          );
        })}
      </div>

      <div className="versions muted">
        <div>ranker: {status?.ranker ?? "—"}</div>
        <div>policy: {status?.policy_version ?? "—"}</div>
      </div>

      <label className="role-switch">
        <span className="label">Acting as</span>
        <select value={role} onChange={(e) => onRoleChange(e.target.value as OperatorRole)}>
          {ROLE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
    </header>
  );
}
