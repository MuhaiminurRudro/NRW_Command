import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, getOperatorRole } from "../api/client";
import type { QueueItem } from "../api/types";
import {
  ACTION_LABEL,
  PATTERN_LABEL,
  ROLE_PLAIN,
  ROLE_SHORT,
  RULE_LABEL,
  ageFrom,
  dhaka,
  metricsState,
  pressureState,
  woTypeLabel,
} from "../format";
import { navigate } from "../router";
import { Sparkline } from "./Sparkline";
import { READ_ONLY_HINT, useReadOnly } from "../readOnly";

type Lang = "en" | "bn" | "banglish";
type Tab = "summary" | "evidence" | "context";
const LANG_LABEL: Record<Lang, string> = { en: "EN", bn: "বাংলা", banglish: "Banglish" };
const TAB_LABEL: Record<Tab, string> = { summary: "Summary", evidence: "Evidence", context: "Context" };
const BAND_LABEL = { high: "High", medium: "Medium", low: "Low" } as const;
const humanize = (code: string) => code.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
// How the reports role placed a report in a DMA (reports_nlp.locate).
const LOCATED_BY: Record<string, string> = {
  hint: "placed by DMA hint",
  gazetteer: "placed by landmark",
  gazetteer_fuzzy: "placed by landmark (fuzzy match)",
  polygon: "placed by map point",
  unresolved: "location unresolved",
};
const locatedBy = (m: string) => LOCATED_BY[m] ?? `placed by ${m}`;
const BAR_COLOR: Record<string, string> ={ temporal: "var(--r1)", hydraulic: "var(--r2)", reports: "var(--r3)" };

interface Props {
  item: QueueItem;
  asOf: string;
  snapshotId: number | null;
  onClose: () => void;
}

/**
 * Details for one area (plan 6.3), summary first:
 *  - Summary: the alert (EN / বাংলা / Banglish), the next safe step and case, why it ranks here, impact, data freshness;
 *  - Evidence: trend vs baseline, rules, disagreements and caveats, alternatives, evidence IDs with timestamps;
 *  - Context: work orders, pressure feed, citizen reports.
 */
export function EvidenceDrawer({ item, asOf, snapshotId, onClose }: Props) {
  const [lang, setLang] = useState<Lang>("en");
  const [tab, setTab] = useState<Tab>("summary");
  const qc = useQueryClient();
  const exp = useQuery({ queryKey: ["explanation", item.dma_id, snapshotId], queryFn: () => api.explanation(item.dma_id) });
  const detail = useQuery({ queryKey: ["dma", item.dma_id, snapshotId], queryFn: () => api.dma(item.dma_id) });
  const role = getOperatorRole();
  const readOnly = useReadOnly();
  const canOpen = (role === "coordinator" || role === "nrw_analyst") && (!item.case || item.case.status === "closed");
  const open = useMutation({
    mutationFn: () => api.openCase(item.dma_id, "Opened from the evidence drawer"),
    onSuccess: (c) => {
      qc.invalidateQueries();
      navigate(`/cases/${c.case_id}`);
    },
  });

  // Keyboard users land in the drawer when it opens (Esc closes it and returns focus to the queue row).
  const closeBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeBtn.current?.focus({ preventScroll: true });
  }, [item.dma_id]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const alertText = exp.data
    ? { en: exp.data.alert_en ?? exp.data.card_en, bn: exp.data.alert_bn, banglish: exp.data.alert_banglish }[lang]
    : "";
  const d = detail.data;
  const signal = item.factors.filter((f) => f.role !== "impact");
  const impact = item.factors.find((f) => f.role === "impact");
  const pressure = pressureState(item, asOf);
  const metrics = metricsState(item, asOf);

  return (
    <aside className="drawer" role="dialog" aria-label={`Evidence for ${item.dma_id}`}>
      <header className="drawer-head">
        <div>
          <div className="drawer-kicker">
            Rank #{item.rank} · {item.dma_id}
          </div>
          <div className="drawer-title">{item.dma_name}</div>
          <div className="drawer-sub">
            <span className={`badge band-${item.confidence.band}`}>{BAND_LABEL[item.confidence.band]} confidence</span>
            {item.review_required && <span className="badge review">Needs review</span>}
            {item.patterns.map((p) => (
              <span key={p} className={`chip chip-${p}`}>
                {PATTERN_LABEL[p]}
              </span>
            ))}
          </div>
        </div>
        <button className="close" ref={closeBtn} onClick={onClose} aria-label="Close evidence drawer">
          ✕
        </button>
      </header>

      <div className="drawer-tabs" role="tablist" aria-label="Details">
        {(Object.keys(TAB_LABEL) as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>

      <div className="drawer-body">
        {tab === "summary" && (
          <>
            <section>
              <h3>Next safe step</h3>
              <div className="step-box">
                <div className="step-title">{ACTION_LABEL[item.next_step.action]}</div>
                <div className="small">{item.next_step.text}</div>
                {item.next_step.who && <div className="muted small">Who: {item.next_step.who}</div>}
              </div>
              <div className="case-line">
                {item.case ? (
                  <>
                    Case{" "}
                    <a
                      href={`/cases/${item.case.case_id}`}
                      onClick={(e) => {
                        e.preventDefault();
                        navigate(`/cases/${item.case!.case_id}`);
                      }}
                    >
                      {item.case.case_id}
                    </a>
                    <span className={`case-status cs-${item.case.status}`}>{item.case.status.replace("_", " ")}</span>
                    {item.case.assignee && <span className="muted small">assigned to {item.case.assignee}</span>}
                  </>
                ) : (
                  <span className="muted">No case yet.</span>
                )}
                {canOpen && (
                  <button
                    className="btn btn-primary small"
                    disabled={open.isPending || !!readOnly}
                    title={readOnly ? READ_ONLY_HINT : undefined}
                    onClick={() => open.mutate()}
                  >
                    Open a case
                  </button>
                )}
              </div>
              {open.isError && <p className="error-text">{(open.error as ApiError).message}</p>}
              {item.human_decides.length > 0 && (
                <>
                  <h4>Humans decide</h4>
                  <ul className="humans">{item.human_decides.map((x) => <li key={x}>{x}</li>)}</ul>
                </>
              )}
            </section>

            <section>
              <h3>Why it ranks #{item.rank}</h3>
              <ul className="why">
                {signal.map((f) => (
                  <li key={f.role}>
                    <span>
                      {ROLE_PLAIN[f.role]} <span className="faint small">{ROLE_SHORT[f.role].split(" ")[0]}</span>
                    </span>
                    <span className="bar">
                      <span
                        className={f.status === "degraded" ? "seg-degraded" : ""}
                        style={{ width: `${Math.max(0, (f.contribution ?? 0) * 100)}%`, background: BAR_COLOR[f.role] }}
                      />
                    </span>
                    <span className="val">{f.status === "down" ? "unavailable" : (f.contribution ?? 0).toFixed(2)}</span>
                    {f.note && <span className="note">{f.note}</span>}
                  </li>
                ))}
              </ul>
              <div className="kv">
                {impact?.multiplier != null && (
                  <>
                    <span className="k">Impact multiplier (people, critical sites)</span>
                    <span>×{impact.multiplier.toFixed(2)}</span>
                  </>
                )}
                <span className="k">Priority score</span>
                <span>{item.priority_score.toFixed(1)}</span>
                <span className="k">Confidence</span>
                <span>{item.confidence.value.toFixed(2)}</span>
              </div>
            </section>

            <section>
              <h3>Impact</h3>
              <p style={{ margin: 0 }}>
                {item.impact.suspected_loss_band_kl_day
                  ? `Suspected loss ${item.impact.suspected_loss_band_kl_day[0].toFixed(0)}–${item.impact.suspected_loss_band_kl_day[1].toFixed(0)} kL/day`
                  : "No suspected-loss band (no physical-loss pattern)"}
                {item.impact.population ? ` · about ${item.impact.population.toLocaleString("en")} people` : ""}
              </p>
              {item.impact.critical_sites.length > 0 && (
                <ul>
                  {item.impact.critical_sites.map((s) => (
                    <li key={s.site_id}>
                      {s.name ?? s.site_id} ({s.type}) — {s.distance_m.toFixed(0)} m
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <h3>Alert text</h3>
              <div className="seg-toggle" role="tablist" aria-label="Alert language">
                {(Object.keys(LANG_LABEL) as Lang[]).map((l) => (
                  <button key={l} role="tab" aria-selected={lang === l} className={lang === l ? "on" : ""} onClick={() => setLang(l)}>
                    {LANG_LABEL[l]}
                  </button>
                ))}
              </div>
              {exp.isError ? (
                <p className="error-text">Explanation unavailable: {(exp.error as Error).message}</p>
              ) : (
                <pre className={`card-text ${lang === "bn" ? "bangla" : ""}`} lang={lang === "bn" ? "bn" : "en"}>
                  {exp.isLoading ? "Loading…" : alertText}
                </pre>
              )}
            </section>

            <section>
              <h3>Data freshness</h3>
              <div className={`age age-${pressure.level}`}>{pressure.text}</div>
              <div className={`age age-${metrics.level}`}>{metrics.text}</div>
              {item.caveats.length > 0 && (
                <ul className="small muted">
                  {item.caveats.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}

        {tab === "evidence" && (
          <>
            <section>
              <h3>Trend vs baseline</h3>
              {detail.isLoading && <p className="muted">Loading…</p>}
              {detail.isError && <p className="error-text">Detail unavailable: {(detail.error as Error).message}</p>}
              {d && (
                <div className="sparks">
                  <Sparkline title="Night flow" unit="kL/h" points={d.series} value={(p) => p.night_flow} band={d.baseline?.night_flow} />
                  <Sparkline title="Apparent loss" unit="kL/day" points={d.series} value={(p) => p.loss} band={d.baseline?.loss} />
                  <p className="muted small" style={{ margin: 0 }}>
                    Green band = normal range (median ± {d.baseline?.sigma ?? 2}σ over the last {d.baseline?.days ?? "—"} clean
                    days). Hollow dots are flagged days.
                  </p>
                </div>
              )}
            </section>

            {item.rules_fired.length > 0 && (
              <section>
                <h3>Rules applied</h3>
                <ul className="rules">
                  {item.rules_fired.map((r) => (
                    <li key={r}>
                      <code>{r}</code> <span>{RULE_LABEL[r] ?? ""}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {(item.disagreements.length > 0 || item.caveats.length > 0) && (
              <section>
                {item.disagreements.length > 0 && (
                  <>
                    <h3>Disagreements</h3>
                    <ul>{item.disagreements.map((x) => <li key={x}>{x}</li>)}</ul>
                  </>
                )}
                {item.caveats.length > 0 && (
                  <>
                    <h3>Caveats</h3>
                    <ul>{item.caveats.map((x) => <li key={x}>{x}</li>)}</ul>
                  </>
                )}
              </section>
            )}

            {item.alternatives_considered.length > 0 && (
              <section>
                <h3>Alternatives considered</h3>
                <ul className="alts">
                  {item.alternatives_considered.map((h) => (
                    <li key={h.hypothesis}>
                      <span className="alt-name">{PATTERN_LABEL[h.hypothesis as keyof typeof PATTERN_LABEL] ?? humanize(h.hypothesis)}</span>
                      <span className="alt-bar">
                        <span style={{ width: `${Math.round(h.p * 100)}%` }} />
                      </span>
                      <span className="muted small">{(h.p * 100).toFixed(0)}%</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <section>
              <h3>Evidence ({item.evidence.length})</h3>
              <ul className="evidence">
                {item.evidence.map((e) => (
                  <li key={e.id}>
                    <code>{e.id}</code> {e.text}
                    <div className="muted small">
                      {e.type} · {e.source}
                      {e.observed_at ? ` · observed ${dhaka(e.observed_at)} Dhaka (${ageFrom(asOf, e.observed_at)} before AS OF)` : ""}
                    </div>
                  </li>
                ))}
              </ul>
            </section>

            {exp.data && (
              <section>
                <details className="analyst-card">
                  <summary>Analyst card (full decision record)</summary>
                  <pre className="card-text">{exp.data.card_en}</pre>
                </details>
              </section>
            )}
          </>
        )}

        {tab === "context" && (
          <>
            {detail.isLoading && <p className="muted">Loading…</p>}
            {d && (
              <>
                <section>
                  <h3>Work orders</h3>
                  {d.work_orders.length ? (
                    <ul>
                      {d.work_orders.map((w) => (
                        <li key={w.wo_id}>
                          <code>{w.wo_id}</code> {woTypeLabel(w.type)} · <strong>{w.status}</strong> · opened {dhaka(w.opened_at)}
                          {w.assignee_role ? ` · ${w.assignee_role}` : ""}
                          {w.closed_at ? ` · closed ${dhaka(w.closed_at)} (${w.resolution_code ?? "no code"})` : ""}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="muted small">None.</p>
                  )}
                </section>
                <section>
                  <h3>Pressure feed</h3>
                  {d.sensors.length ? (
                    <ul>
                      {d.sensors.map((s) => (
                        <li key={s.sensor_id}>
                          <code>{s.sensor_id}</code> <strong className={`feed-${s.feed_status}`}>{s.feed_status}</strong>
                          {s.last_live_at ? ` · last live ${dhaka(s.last_live_at)} Dhaka` : ""}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="muted small">No pressure sensor in this area.</p>
                  )}
                </section>
                <section>
                  <h3>Citizen reports ({d.reports.length})</h3>
                  {d.reports.length ? (
                    <ul className="reports">
                      {d.reports.map((r) => (
                        <li key={r.report_id} className={r.dedup_of ? "dup" : ""}>
                          <span lang={r.detected_language === "bn" ? "bn" : undefined}>{r.text}</span>
                          <div className="muted small">
                            {r.source === "citizen_web" && <span className="tag tag-web">web form</span>}
                            {r.report_id} · {r.source === "citizen_web" ? "citizen web form" : r.channel} · {dhaka(r.ts)} ·{" "}
                            {r.detected_language ?? r.language}
                            {r.detected_language && r.language && r.detected_language !== r.language ? ` (file said ${r.language})` : ""} · intent{" "}
                            {r.intent ?? "—"}
                            {r.reported_intent && r.reported_intent === r.intent ? " (chosen by the citizen)" : ""}
                            {r.resolution_method ? ` · ${locatedBy(r.resolution_method)}` : ""}
                            {r.dedup_of ? ` · duplicate of ${r.dedup_of}` : ""}
                            {r.cluster_id ? ` · ${r.cluster_id}` : ""}
                          </div>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="muted small">None.</p>
                  )}
                </section>
              </>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
