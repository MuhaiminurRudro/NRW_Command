import { useQuery } from "@tanstack/react-query";
import { api, getOperatorRole } from "../api/client";
import type { AuditRow, CaseStatus, QueueItem } from "../api/types";
import { CaseActions } from "../components/CaseActions";
import { ACTION_LABEL, CASE_ACTION_LABEL, dhaka } from "../format";
import { navigate, setQuery } from "../router";

const STATUSES: CaseStatus[] = ["new", "assigned", "acknowledged", "in_progress", "resolved", "escalated", "closed"];
const REFRESH_MS = 5000;

interface Props {
  path: string;
  query: URLSearchParams;
  items: QueueItem[];
}

function caseLink(id: string) {
  return (
    <a
      href={`/cases/${id}`}
      onClick={(e) => {
        e.preventDefault();
        navigate(`/cases/${id}`);
      }}
    >
      {id}
    </a>
  );
}

/** Download link for the audit export (CSV or JSON, all cases or one). */
function ExportLink({ format, caseId }: { format: "csv" | "json"; caseId?: string }) {
  return (
    <a className="btn small" href={api.auditExportUrl(format, caseId)} download>
      Export audit {format.toUpperCase()}
    </a>
  );
}

export function CasesPage({ path, query, items }: Props) {
  const id = path.startsWith("/cases/") ? decodeURIComponent(path.slice("/cases/".length)) : null;
  return id ? <CaseDetailView caseId={id} items={items} /> : <CaseList status={query.get("status")} />;
}

function CaseList({ status }: { status: string | null }) {
  const cases = useQuery({ queryKey: ["cases", status], queryFn: () => api.cases(status ?? undefined), refetchInterval: REFRESH_MS });
  const stats = useQuery({ queryKey: ["caseStats"], queryFn: api.caseStats, refetchInterval: REFRESH_MS });
  const fp = Object.entries(stats.data?.false_positive_reasons ?? {}).filter(([, n]) => n > 0);

  return (
    <>
      <div className="page-head">
        <h2>
          Cases <span className="muted small">({cases.data?.count ?? "…"} shown)</span>
        </h2>
        <div className="head-actions">
          <ExportLink format="csv" />
          <ExportLink format="json" />
        </div>
      </div>
      <div className="filter-bar" role="group" aria-label="Filter by status">
        <button className={`filter ${!status ? "on" : ""}`} onClick={() => setQuery("status", null)}>
          All <span className="count">{stats.data?.total ?? 0}</span>
        </button>
        {STATUSES.map((s) => (
          <button key={s} className={`filter ${status === s ? "on" : ""}`} onClick={() => setQuery("status", s)}>
            {s.replace("_", " ")} <span className="count">{stats.data?.by_status[s] ?? 0}</span>
          </button>
        ))}
      </div>
      {fp.length > 0 && (
        <p className="muted small">
          Analyst false-positive feedback: {fp.map(([r, n]) => `${r} ${n}`).join(" · ")}
        </p>
      )}
      {cases.isError && <p className="error-text">Cases unavailable: {(cases.error as Error).message}</p>}
      {cases.data && cases.data.cases.length === 0 && <p className="empty">No cases{status ? ` with status “${status.replace("_", " ")}”` : ""}.</p>}
      {cases.data && cases.data.cases.length > 0 && (
        <table className="grid cases">
          <thead>
            <tr>
              <th>Case</th>
              <th>DMA</th>
              <th>Status</th>
              <th>Owner</th>
              <th>Assignee</th>
              <th>Next step</th>
              <th>Priority at open</th>
              <th>Work orders</th>
              <th>Opened (Dhaka)</th>
              <th>Updated (Dhaka)</th>
            </tr>
          </thead>
          <tbody>
            {cases.data.cases.map((c) => (
              <tr key={c.case_id} className="clickable" onClick={() => navigate(`/cases/${c.case_id}`)}>
                <td>{caseLink(c.case_id)}</td>
                <td>{c.dma_id}</td>
                <td>
                  <span className={`case-status cs-${c.status}`}>{c.status.replace("_", " ")}</span>
                  {c.review_required_at_open && <span className="badge review inline small-badge">review</span>}
                </td>
                <td>{c.owner ?? <span className="muted">unassigned</span>}</td>
                <td>{c.assignee ?? <span className="muted">—</span>}</td>
                <td>{c.next_step ? ACTION_LABEL[c.next_step] : <span className="muted">—</span>}</td>
                <td>{c.priority_at_open?.toFixed(1) ?? "—"}</td>
                <td>{c.linked_wo_ids.join(", ") || <span className="muted">—</span>}</td>
                <td>{dhaka(c.opened_at)}</td>
                <td>{dhaka(c.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function CaseDetailView({ caseId, items }: { caseId: string; items: QueueItem[] }) {
  const role = getOperatorRole();
  const q = useQuery({ queryKey: ["case", caseId, role], queryFn: () => api.caseDetail(caseId), refetchInterval: REFRESH_MS });
  const c = q.data;
  const item = c ? items.find((i) => i.dma_id === c.dma_id) : undefined;

  return (
    <>
      <p className="crumbs">
        <a
          href="/cases"
          onClick={(e) => {
            e.preventDefault();
            navigate("/cases");
          }}
        >
          ← All cases
        </a>
      </p>
      {q.isError && <p className="error-text">Case unavailable: {(q.error as Error).message}</p>}
      {q.isLoading && <p className="muted">Loading…</p>}
      {c && (
        <div className="case-detail">
          <section className="panel">
            <div className="page-head">
              <h2>
                {c.case_id} <span className={`case-status cs-${c.status}`}>{c.status.replace("_", " ")}</span>
              </h2>
              <div className="head-actions">
                <ExportLink format="csv" caseId={c.case_id} />
                <ExportLink format="json" caseId={c.case_id} />
              </div>
            </div>
            <dl className="facts">
              <dt>DMA</dt>
              <dd>
                <a
                  href={`/?dma=${c.dma_id}`}
                  onClick={(e) => {
                    e.preventDefault();
                    navigate(`/?dma=${c.dma_id}`);
                  }}
                >
                  {c.dma_id}
                </a>
                {item ? (
                  <span className="muted small">
                    {" "}
                    now rank #{item.rank}, priority {item.priority_score.toFixed(1)}, {item.confidence.band} confidence
                    {item.review_required ? ", REVIEW REQUIRED" : ""}
                  </span>
                ) : (
                  <span className="muted small"> not in the current queue</span>
                )}
              </dd>
              <dt>Owner</dt>
              <dd>{c.owner ? `${c.owner} (${c.owner_role})` : <span className="muted">unassigned</span>}</dd>
              <dt>Assignee</dt>
              <dd>{c.assignee ?? <span className="muted">—</span>}</dd>
              <dt>Next step</dt>
              <dd>{c.next_step ? ACTION_LABEL[c.next_step] : "—"}</dd>
              {item?.next_step.crew_recommendation && (
                <>
                  <dt>Recommended crew</dt>
                  <dd>{item.next_step.crew_recommendation}</dd>
                </>
              )}
              <dt>Priority at open</dt>
              <dd>
                {c.priority_at_open?.toFixed(1) ?? "—"}
                {c.review_required_at_open ? " (review required at open)" : ""}
              </dd>
              <dt>Work orders</dt>
              <dd>{c.linked_wo_ids.join(", ") || "—"}</dd>
              <dt>Reports</dt>
              <dd>{c.linked_report_ids.length ? `${c.linked_report_ids.length} linked` : "—"}</dd>
              {c.resolution_code && (
                <>
                  <dt>Resolution</dt>
                  <dd>{c.resolution_code}</dd>
                </>
              )}
              <dt>Opened</dt>
              <dd>{dhaka(c.opened_at)} Dhaka</dd>
              {c.closed_at && (
                <>
                  <dt>Closed</dt>
                  <dd>{dhaka(c.closed_at)} Dhaka</dd>
                </>
              )}
            </dl>
          </section>

          <section className="panel">
            <h3>Actions</h3>
            <CaseActions detail={c} item={item} />
          </section>

          <section className="panel">
            <h3>Audit timeline ({c.audit.length})</h3>
            <ol className="timeline">
              {c.audit.map((a) => (
                <TimelineRow key={a.id} a={a} />
              ))}
            </ol>
          </section>
        </div>
      )}
    </>
  );
}

function TimelineRow({ a }: { a: AuditRow }) {
  const code = (a.details?.["reason_code"] ?? (a.action === "resolve" ? a.details?.["resolution_code"] : undefined)) as string | undefined;
  const warnings = (a.details?.["warnings"] as string[] | undefined) ?? [];
  return (
    <li className={a.override ? "override" : ""}>
      <div>
        <strong>{CASE_ACTION_LABEL[a.action] ?? a.action}</strong>{" "}
        {a.from_status && a.to_status && a.from_status !== a.to_status && (
          <span className="muted small">
            {a.from_status.replace("_", " ")} → {a.to_status.replace("_", " ")}
          </span>
        )}
        {a.override && <span className="badge review inline small-badge">override</span>}
      </div>
      <div className="muted small">
        {dhaka(a.at)} Dhaka · {a.actor} ({a.actor_role})
        {a.snapshot_id != null ? ` · snapshot ${a.snapshot_id}` : ""}
      </div>
      {a.note && <div className="note">“{a.note}”</div>}
      {code && <div className="muted small">code: {code}</div>}
      {warnings.map((w) => (
        <div key={w} className="warn-line small">
          ⚠ {w}
        </div>
      ))}
    </li>
  );
}
