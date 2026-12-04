import type { OperatorRole } from "../api/types";

interface Props {
  role: OperatorRole;
  onRoleChange: (role: OperatorRole) => void;
}

const ROLE_OPTIONS: { value: OperatorRole; label: string }[] = [
  { value: "coordinator", label: "Control room coordinator" },
  { value: "crew_lead", label: "Crew / leak detection lead" },
  { value: "nrw_analyst", label: "NRW analyst" },
];

/** Demo role switcher: sets X-Actor / X-Actor-Role on every request (no real authentication). */
export function RoleSwitch({ role, onRoleChange }: Props) {
  return (
    <label className="role-switch" title="Demo only: the role decides which case actions you may take">
      <span className="label">Acting as</span>
      <select value={role} onChange={(e) => onRoleChange(e.target.value as OperatorRole)} aria-label="Acting as">
        {ROLE_OPTIONS.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}
