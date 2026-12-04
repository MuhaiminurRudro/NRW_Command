import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, getAdminToken, setAdminToken } from "../api/client";
import type { BreakerState, FaultMode, SystemStatus } from "../api/types";
import { READ_ONLY_HINT, useReadOnly } from "../readOnly";

const FAULT_LABEL: Record<string, [string, string]> = {
  temporal: ["Flow anomalies", "R1"],
  hydraulic: ["Pressure & work orders", "R2"],
  reports: ["Citizen reports", "R3"],
  impact: ["Impact (people, sites)", "R4"],
  ranker: ["Learned ranker", "falls back to MCDA"],
};

const MODE_LABEL: Record<FaultMode | "", string> = {
  "": "healthy",
  down: "switched off",
  error: "raises errors",
  slow: "times out",
};

function errText(e: unknown): string {
  if (e instanceof ApiError)
    return e.status === 401 || e.status === 403 ? `${e.message} — set the admin token below` : e.message;
  return String(e);
}

function faultToken(name: string, mode: FaultMode | ""): string | null {
  if (!mode) return null;
  return mode === "down" ? name : `${name}:${mode}`;
}

function BreakerBadge({ b }: { b: BreakerState | undefined }) {
  if (!b) return null;
  if (b.state === "open")
    return (
      <span className="breaker breaker-open" title={b.last_error ?? ""}>
        breaker OPEN · trial in {Math.ceil(b.retry_in_s ?? 0)} s
      </span>
    );
  if (b.state === "half_open") return <span className="breaker breaker-half">breaker half-open (trial)</span>;
  return (
    <span className="breaker breaker-closed">
      breaker closed{b.failures ? ` · ${b.failures}/${b.threshold} failures` : ""}
    </span>
  );
}

/** Fault switches (plan 6.7, 7.1, 7.6), circuit breakers, admin token, manual recompute. */
export function AdminPage({ status }: { status: SystemStatus | undefined }) {
  const qc = useQueryClient();
  const readOnly = useReadOnly();
  const faults = useQuery({ queryKey: ["faults"], queryFn: api.faults, refetchInterval: 5000 });
  // Live even in read-only mode: this endpoint never touches the database (the status response may be cached).
  const dbState = useQuery({ queryKey: ["dbFault"], queryFn: api.dbFault, refetchInterval: 3000 });
  const [tokenInput, setToken] = useState(getAdminToken());
  const [saved, setSaved] = useState(!!getAdminToken());
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);
  // The switches show the requested state at once; the server's answer (or an error) settles it.
  const [requested, setRequested] = useState<Record<string, FaultMode | ""> | null>(null);

  const set = useMutation({
    mutationFn: (next: Record<string, FaultMode | "">) =>
      api.setFaults(
        Object.entries(next)
          .map(([n, m]) => faultToken(n, m))
          .filter((t): t is string => !!t),
      ),
    onMutate: (next) => setRequested(next),
    onSettled: () => setRequested(null),
    onSuccess: (r) => {
      qc.setQueryData(["faults"], {
        active: r.active,
        env: r.env,
        runtime: r.runtime,
        switchable: r.switchable,
        modes: r.modes,
        by_component: r.by_component,
      });
      qc.invalidateQueries();
      setNotice({ ok: true, text: `Faults now: ${r.active.length ? r.active.join(", ") : "none"}. Queue recomputed.` });
    },
    onError: (e) => setNotice({ ok: false, text: `Could not change faults: ${errText(e)}` }),
  });
  const recompute = useMutation({
    mutationFn: api.recompute,
    onSuccess: (r) => {
      qc.invalidateQueries();
      if (r.error) setNotice({ ok: false, text: `Recompute failed: ${String(r.error)}` });
      else if (r.coalesced)
        setNotice({ ok: true, text: "A recompute was already running; this request was folded into it." });
      else
        setNotice({
          ok: true,
          text: `Recomputed: snapshot ${String(r.snapshot_id)} with ${String(r.ranker)} in ${Math.round(Number(r.duration_ms))} ms.`,
        });
    },
    onError: (e) => setNotice({ ok: false, text: `Recompute failed: ${errText(e)}` }),
  });
  // Set synchronously on click so the controlled checkbox never flips back while the request is in flight.
  const [requestedDb, setRequestedDb] = useState<boolean | null>(null);
  const dbFault = useMutation({
    mutationFn: (enabled: boolean) => api.setDbFault(enabled),
    onSettled: () => setRequestedDb(null),
    onSuccess: (r) => {
      qc.setQueryData(["dbFault"], r);
      qc.invalidateQueries();
      setNotice({
        ok: true,
        text: r.injected
          ? "Database fault ON: every database call now fails. The UI switches to read-only within one refresh."
          : "Database fault OFF: the database answers again.",
      });
    },
    onError: (e) => setNotice({ ok: false, text: `Could not switch the database fault: ${errText(e)}` }),
  });

  const f = faults.data;
  // Runtime mode per component (env faults are shown separately and cannot be changed here).
  const runtimeModes: Record<string, FaultMode | ""> = {};
  for (const name of f?.switchable ?? []) {
    const t = (f?.runtime ?? []).find((x) => x === name || x.startsWith(`${name}:`));
    runtimeModes[name] = !t ? "" : t === name ? "down" : (t.split(":")[1] as FaultMode);
  }
  const modes = requested ?? runtimeModes;
  const envMode = (name: string) => f?.env.find((x) => x === name || x.startsWith(`${name}:`));
  const breakers = status?.breakers ?? {};
  const db = dbState.data;
  const dbOn = !!db?.injected || db?.state === "read_only" || !!readOnly;

  return (
    <>
      <div className="page-head">
        <div>
          <h2>Admin</h2>
          <div className="sub">Demo controls: simulate failures and watch the platform degrade safely.</div>
        </div>
      </div>
      {notice && (
        <div className={notice.ok ? "notice-ok" : "error-text"} role="status">
          {notice.text}
        </div>
      )}

      <section className="panel">
        <h3>Simulate failures</h3>
        <details className="help">
          <summary>How faults work</summary>
          <p>
            <strong>Switched off</strong>: the role is skipped; weights renormalise over the others (rule F7) and
            confidence drops. <strong>Raises errors</strong> / <strong>times out</strong>: the real failure path — after{" "}
            {breakers.hydraulic?.threshold ?? 3} failures in a row the circuit breaker opens, the role is not called until a
            trial run, and it recovers by itself once the fault is cleared. Without the learned ranker the backup (MCDA)
            ranks and every item needs review (F10). Faults set by the environment (FAULTS=) are locked.
          </p>
        </details>
        {readOnly && <p className="error-text">{READ_ONLY_HINT} Only the database switch below works.</p>}
        <table className="grid faults-table">
          <thead>
            <tr>
              <th>Component</th>
              <th>Simulate</th>
              <th>Status now</th>
            </tr>
          </thead>
          <tbody>
            {(f?.switchable ?? []).map((name) => {
              const locked = envMode(name);
              const mode = modes[name] ?? "";
              const role = name === "ranker" ? null : status?.roles?.[name as keyof SystemStatus["roles"]];
              return (
                <tr key={name} className={mode || locked ? "fault-on" : ""}>
                  <td>
                    <div className="cell-title">{FAULT_LABEL[name]?.[0] ?? name}</div>
                    <div className="cell-sub">
                      {name} · {FAULT_LABEL[name]?.[1] ?? ""}
                    </div>
                  </td>
                  <td>
                    {locked ? (
                      <span className="muted small">{locked} (set by environment, locked)</span>
                    ) : (
                      <select
                        aria-label={`Fault ${name}`}
                        value={mode}
                        disabled={set.isPending || !!readOnly}
                        onChange={(e) => set.mutate({ ...modes, [name]: e.target.value as FaultMode | "" })}
                      >
                        {(["", "down", "error", "slow"] as const).map((m) => (
                          <option key={m} value={m}>
                            {MODE_LABEL[m]}
                          </option>
                        ))}
                      </select>
                    )}
                  </td>
                  <td>
                    {name === "ranker" ? (
                      <span className={`pill-inline ${status?.ranker.startsWith("fallback") ? "bad" : "good"}`}>
                        {status?.ranker ?? "—"}
                      </span>
                    ) : (
                      <span className={`pill-inline ${role === "ok" ? "good" : role === "degraded" ? "warn" : "bad"}`}>
                        {role ?? "—"}
                      </span>
                    )}{" "}
                    <BreakerBadge b={breakers[name]} />
                  </td>
                </tr>
              );
            })}
            <tr className={dbOn ? "fault-on" : ""}>
              <td>
                <div className="cell-title">Database</div>
                <div className="cell-sub">db · read-only mode from cache</div>
              </td>
              <td>
                <label className="inline-check">
                  <input
                    type="checkbox"
                    aria-label="Fault db"
                    checked={requestedDb ?? !!db?.injected}
                    disabled={dbFault.isPending}
                    onChange={(e) => {
                      setRequestedDb(e.target.checked);
                      dbFault.mutate(e.target.checked);
                    }}
                  />
                  fail every database call
                </label>
              </td>
              <td>
                <span className={`pill-inline ${dbOn ? "bad" : "good"}`}>{dbOn ? "read-only" : "ok"}</span>{" "}
                {readOnly && <span className="muted small">cached at {readOnly.cached_at_dhaka} Dhaka</span>}
              </td>
            </tr>
          </tbody>
        </table>
        <div className="row-actions">
          <button
            className="btn"
            disabled={set.isPending || !!readOnly || (f?.runtime.length ?? 0) === 0}
            onClick={() => set.mutate(Object.fromEntries((f?.switchable ?? []).map((n) => [n, ""])))}
          >
            Clear runtime faults
          </button>
          <button className="btn" disabled={recompute.isPending || !!readOnly} onClick={() => recompute.mutate()}>
            {recompute.isPending ? "Recomputing…" : "Recompute queue now"}
          </button>
        </div>
        {faults.isError && !readOnly && <p className="error-text">{errText(faults.error)}</p>}
      </section>

      <div className="grid-2">
      <section className="panel">
        <h3>Admin token</h3>
        <p className="muted small">
          {status?.admin_protected
            ? "This server requires X-Admin-Token for reset, fault switches and recompute."
            : "This server has no ADMIN_TOKEN set: admin actions are open (local demo)."}{" "}
          The token is kept in this browser tab only (sessionStorage).
        </p>
        <form
          className="upload-form"
          onSubmit={(e) => {
            e.preventDefault();
            setAdminToken(tokenInput.trim());
            setSaved(!!tokenInput.trim());
            setNotice({
              ok: true,
              text: tokenInput.trim() ? "Admin token saved for this tab." : "Admin token cleared.",
            });
          }}
        >
          <label>
            Token
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setToken(e.target.value)}
              autoComplete="off"
              aria-label="Admin token"
            />
          </label>
          <button className="btn" type="submit">
            {tokenInput.trim() ? "Save token" : "Clear token"}
          </button>
          <span className="muted small">{saved ? "token set" : "no token"}</span>
        </form>
      </section>

      <section className="panel">
        <h3>Versions</h3>
        <dl className="facts">
          <dt>App</dt>
          <dd>{status?.app_version ?? "—"}</dd>
          <dt>Ranker</dt>
          <dd>{status?.ranker ?? "—"}</dd>
          <dt>Fusion policy</dt>
          <dd>{status?.policy_version ?? "—"}</dd>
          <dt>Snapshot</dt>
          <dd>
            {status?.snapshot?.id ?? "—"}
            {status?.snapshot?.age_seconds != null ? ` (${Math.round(status.snapshot.age_seconds)} s old)` : ""}
          </dd>
          <dt>Scenarios applied</dt>
          <dd>
            {status?.scenarios_applied.length ? status.scenarios_applied.join(", ").toUpperCase() : "none (baseline)"}
          </dd>
        </dl>
      </section>
      </div>
    </>
  );
}
