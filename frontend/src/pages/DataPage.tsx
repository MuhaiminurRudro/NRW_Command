import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { dhaka } from "../format";
import { READ_ONLY_HINT, useReadOnly } from "../readOnly";

const REFRESH_MS = 5000;

type Notice = { ok: boolean; text: string } | null;

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.status === 401 || e.status === 403 ? `${e.message} (set the admin token on the Admin tab)` : e.message;
  return String(e);
}

/** Scenario replay, reset, file upload, ingest batches and rejected rows (plan 6.6). */
export function DataPage() {
  const qc = useQueryClient();
  const scenarios = useQuery({ queryKey: ["scenarios"], queryFn: api.scenarios, refetchInterval: REFRESH_MS });
  const batches = useQuery({ queryKey: ["batches"], queryFn: api.batches, refetchInterval: REFRESH_MS });
  const rejections = useQuery({ queryKey: ["rejections"], queryFn: api.rejections, refetchInterval: REFRESH_MS });
  const kinds = useQuery({ queryKey: ["ingestKinds"], queryFn: api.ingestKinds, staleTime: Infinity });
  const [notice, setNotice] = useState<Notice>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  const replay = useMutation({
    mutationFn: (id: string) => api.replay(id),
    onSuccess: (r) => {
      qc.invalidateQueries();
      const bs = (r.batches as { accepted: number; rejected: number }[]) ?? [];
      const acc = bs.reduce((n, b) => n + b.accepted, 0);
      const rej = bs.reduce((n, b) => n + b.rejected, 0);
      setNotice({ ok: true, text: `Scenario ${String(r.scenario).toUpperCase()} replayed: ${acc} rows accepted, ${rej} rejected; clock now ${dhaka(String(r.clock_after))} Dhaka.` });
    },
    onError: (e) => setNotice({ ok: false, text: `Replay failed: ${errText(e)}` }),
  });
  const reset = useMutation({
    mutationFn: api.reset,
    onSuccess: () => {
      qc.invalidateQueries();
      setConfirmReset(false);
      setNotice({ ok: true, text: "Reset to baseline: database re-seeded from the data pack, scenarios cleared." });
    },
    onError: (e) => {
      setConfirmReset(false);
      setNotice({ ok: false, text: `Reset failed: ${errText(e)}` });
    },
  });
  const readOnly = useReadOnly();
  const busy = replay.isPending || reset.isPending || !!readOnly;

  return (
    <>
      <div className="page-head">
        <div>
          <h2>Data &amp; scenarios</h2>
          <div className="sub">Replay a scenario or upload a file. Every row is validated; bad rows are rejected with a reason.</div>
        </div>
        <button className="btn btn-warn-outline" disabled={busy} onClick={() => setConfirmReset(true)}>
          Reset to baseline
        </button>
      </div>
      {notice && (
        <div className={notice.ok ? "notice-ok" : "error-text"} role="status">
          {notice.text}
        </div>
      )}

      {readOnly && <p className="error-text">{READ_ONLY_HINT}</p>}
      <section className="panel panel-flush">
        <table className="grid scenarios">
          <thead>
            <tr>
              <th>Scenario</th>
              <th>Clock moves to</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {scenarios.data?.map((s) => (
              <tr key={s.id} className={s.applied ? "applied" : ""} title={`Files: ${s.files.join(", ")}`}>
                <td>
                  <div style={{ display: "flex", alignItems: "flex-start" }}>
                    <span className="letter">{s.id === "holdout" ? "H" : s.id.toUpperCase()}</span>
                    <div>
                      <div className="cell-title">
                        {s.title}
                        {s.applied && <span className="case-status cs-closed applied-chip">applied</span>}
                      </div>
                      <div className="cell-sub">{s.expected}</div>
                    </div>
                  </div>
                </td>
                <td className="muted nowrap">{s.clock ? `${dhaka(s.clock)} Dhaka` : "—"}</td>
                <td style={{ textAlign: "right" }}>
                  <button className="btn" disabled={busy} onClick={() => replay.mutate(s.id)} aria-label={`Replay scenario ${s.id}`}>
                    {replay.isPending && replay.variables === s.id ? "Replaying…" : s.applied ? "Replay again" : "Replay"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {scenarios.isError && <p className="error-text">{errText(scenarios.error)}</p>}
      </section>

      <Upload kinds={kinds.data} onDone={setNotice} />

      <section className="panel citizen-panel">
        <h3>Citizen complaint form</h3>
        <p className="muted small">
          Anyone can report a water problem at <code>/report</code>: no login, no name or phone number, Bangla or English.
          Each report arrives below as a <code>citizen_reports</code> batch from <code>citizen_web</code>, and the queue is
          recomputed at once. The citizen gets a reference number to check the status later.
        </p>
        <a className="btn" href="/report" target="_blank" rel="noopener">
          Open the citizen form ↗
        </a>
      </section>

      <section className="panel">
        <h3>Recent ingest batches</h3>
        <table className="grid">
          <thead>
            <tr>
              <th>Batch</th>
              <th>Kind</th>
              <th>Source</th>
              <th>File</th>
              <th>Status</th>
              <th>Rows</th>
              <th>Accepted</th>
              <th>Rejected</th>
              <th>Finished (browser clock)</th>
            </tr>
          </thead>
          <tbody>
            {batches.data?.map((b) => (
              <tr key={b.id}>
                <td>{b.id}</td>
                <td>{b.kind}</td>
                <td>{b.source}</td>
                <td className="small">{b.filename ?? "—"}</td>
                <td>{b.status}</td>
                <td>{b.rows_total}</td>
                <td>{b.accepted}</td>
                <td className={b.rejected ? "bad-num" : ""}>{b.rejected}</td>
                <td className="small">{b.finished_at ? new Date(b.finished_at).toLocaleString("en-GB") : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h3>Rejected rows ({rejections.data?.length ?? 0} most recent)</h3>
        {rejections.data && rejections.data.length === 0 ? (
          <p className="muted small">None. Invalid rows are rejected with a reason and never reach the models.</p>
        ) : (
          <table className="grid rejections">
            <thead>
              <tr>
                <th>Batch</th>
                <th>Kind</th>
                <th>File</th>
                <th>Row</th>
                <th>Field</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {rejections.data?.map((r) => (
                <tr key={r.id}>
                  <td>{r.batch_id}</td>
                  <td>{r.kind}</td>
                  <td className="small">{r.filename ?? r.source}</td>
                  <td>{r.row ?? "—"}</td>
                  <td>{r.field ?? "—"}</td>
                  <td className="small" title={r.raw ? JSON.stringify(r.raw) : undefined}>
                    {r.reason}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {confirmReset && (
        <ConfirmDialog
          title="Reset to baseline?"
          confirmLabel={reset.isPending ? "Resetting…" : "Reset everything"}
          busy={reset.isPending}
          onCancel={() => setConfirmReset(false)}
          onConfirm={() => reset.mutate()}
        >
          <p>This re-seeds the database from the data pack: every case, audit row, upload and scenario replay is deleted and the clock returns to the baseline AS OF.</p>
          <p className="muted">Export the audit trail first if you need it.</p>
        </ConfirmDialog>
      )}
    </>
  );
}

function Upload({ kinds, onDone }: { kinds: { tabular: string[]; document: string[] } | undefined; onDone: (n: Notice) => void }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const readOnly = useReadOnly();
  const upload = useMutation({
    mutationFn: () => api.upload(kind, file as File),
    onSuccess: (r) => {
      qc.invalidateQueries();
      onDone({
        ok: Number(r.rejected) === 0,
        text: `Upload ${String(r.filename)} as ${kind}: ${r.accepted} of ${r.rows_total} rows accepted, ${r.rejected} rejected (batch ${r.batch_id}).${Number(r.rejected) ? " See rejected rows below." : ""}`,
      });
      setFile(null);
      if (input.current) input.current.value = "";
    },
    onError: (e) => onDone({ ok: false, text: `Upload failed: ${errText(e)}` }),
  });
  return (
    <section className="panel">
      <h3>Upload a file</h3>
      <form
        className="upload-form"
        onSubmit={(e) => {
          e.preventDefault();
          upload.mutate();
        }}
      >
        <label>
          Kind
          <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Upload kind">
            <option value="">— choose —</option>
            {kinds && (
              <>
                <optgroup label="Tables (CSV or JSON)">
                  {kinds.tabular.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Documents (JSON)">
                  {kinds.document.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </optgroup>
              </>
            )}
          </select>
        </label>
        <label>
          File
          <input ref={input} type="file" accept=".csv,.json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-label="Upload file" />
        </label>
        <button className="btn btn-primary" type="submit" disabled={!kind || !file || upload.isPending || !!readOnly}>
          {upload.isPending ? "Uploading…" : "Upload"}
        </button>
      </form>
      <p className="muted small" style={{ margin: "10px 0 0" }}>CSV or JSON, max 5 MB. Good rows are kept even when others are rejected.</p>
    </section>
  );
}
