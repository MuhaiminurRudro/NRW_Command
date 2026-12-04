import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, getOperatorRole } from "../api/client";
import type { QueueItem } from "../api/types";
import { ACTION_LABEL, PATTERN_LABEL, RULE_LABEL, ageFrom, dhaka } from "../format";
import { navigate } from "../router";
import { Sparkline } from "./Sparkline";
import { READ_ONLY_HINT, useReadOnly } from "../readOnly";

type Lang = "en" | "bn" | "banglish";
const LANG_LABEL: Record<Lang, string> = { en: "EN", bn: "বাংলা", banglish: "Banglish" };

interface Props {
  item: QueueItem;
  asOf: string;
  snapshotId: number | null;
  onClose: () => void;
}

/** Evidence drawer (plan 6.3): card + alerts, sparklines with the baseline band, evidence, conflicts, context. */
export function EvidenceDrawer({ item, asOf, snapshotId, onClose }: Props) {
  const [lang, setLang] = useState<Lang>("en");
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

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const alertText = exp.data ? { en: exp.data.card_en, bn: exp.data.alert_bn, banglish: exp.data.alert_banglish }[lang] : "";
  const d = detail.data;

  return (
    <aside className="drawer" role="dialog" aria-label={`Evidence for ${item.dma_id}`}>
      <header className="drawer-head">
        <div>
          <div className="drawer-title">
            #{item.rank} {item.dma_id} <span className="muted">{item.dma_name}</span>
          </div>
          <div className="drawer-sub">
            priority {item.priority_score.toFixed(1)} ·{" "}
            <span className={`badge band-${item.confidence.band}`}>
              {item.confidence.band.toUpperCase()} {item.confidence.value.toFixed(2)}
            </span>
            {item.review_required && <span className="badge review inline">REVIEW REQUIRED</span>}
            {item.patterns.map((p) => (
              <span key={p} className={`chip chip-${p}`}>
                {PATTERN_LABEL[p]}
              </span>
            ))}
          </div>
        </div>
        <button className="close" onClick={onClose} aria-label="Close evidence drawer">
          ✕
        </button>
      </header>

      <div className="drawer-body">
        <section>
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
          <h3>Next safe step</h3>
          <p>
            <strong>{ACTION_LABEL[item.next_step.action]}</strong> — {item.next_step.text}
          </p>
          {item.next_step.who && <p className="muted small">Who: {item.next_step.who}</p>}
          <p className="case-line">
            {item.case ? (
              <>
                Case <a href={`/cases/${item.case.case_id}`} onClick={(e) => { e.preventDefault(); navigate(`/cases/${item.case!.case_id}`); }}>
                  {item.case.case_id}
                </a>{" "}
                <span className={`case-status cs-${item.case.status}`}>{item.case.status.replace("_", " ")}</span>
                {item.case.owner && <span className="muted small"> owner {item.case.owner}</span>}
                {item.case.assignee && <span className="muted small"> → {item.case.assignee}</span>}
              </>
            ) : (
              <span className="muted">No case yet.</span>
            )}
            {canOpen && (
              <button
                className="btn small"
                disabled={open.isPending || !!readOnly}
                title={readOnly ? READ_ONLY_HINT : undefined}
                onClick={() => open.mutate()}
              >
                Open a case
              </button>
            )}
          </p>
          {open.isError && <p className="error-text">{(open.error as ApiError).message}</p>}
        </section>

        <section>
          <h3>Trend vs baseline</h3>
          {detail.isLoading && <p className="muted">Loading…</p>}
          {detail.isError && <p className="error-text">Detail unavailable: {(detail.error as Error).message}</p>}
          {d && (
            <div className="sparks">
              <Sparkline title="Night flow" unit="kL/h" points={d.series} value={(p) => p.night_flow} band={d.baseline?.night_flow} />
              <Sparkline title="Apparent loss" unit="kL/day" points={d.series} value={(p) => p.loss} band={d.baseline?.loss} />
              <p className="muted small">
                Band = median ± {d.baseline?.sigma ?? 2}σ over the last {d.baseline?.days ?? "—"} clean days (billing,
                stale and estimated rows excluded). Hollow dots are flagged days.
              </p>
            </div>
          )}
        </section>

        {item.rules_fired.length > 0 && (
          <section>
            <h3>Fusion rules fired</h3>
            <ul className="rules">
              {item.rules_fired.map((r) => (
                <li key={r}>
                  <code>{r}</code> {RULE_LABEL[r] ?? ""}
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
                  <span className="alt-name">{PATTERN_LABEL[h.hypothesis as keyof typeof PATTERN_LABEL] ?? h.hypothesis}</span>
                  <span className="alt-bar"><span style={{ width: `${Math.round(h.p * 100)}%` }} /></span>
                  <span className="muted small">{(h.p * 100).toFixed(0)}%</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {item.human_decides.length > 0 && (
          <section>
            <h3>Humans decide</h3>
            <ul>{item.human_decides.map((x) => <li key={x}>{x}</li>)}</ul>
          </section>
        )}

        <section>
          <h3>Evidence ({item.evidence.length})</h3>
          <ul className="evidence">
            {item.evidence.map((e) => (
              <li key={e.id}>
                <code>{e.id}</code> <span className="muted small">[{e.type}]</span> {e.text}
                <div className="muted small">
                  {e.source}
                  {e.observed_at ? ` · observed ${dhaka(e.observed_at)} Dhaka (${ageFrom(asOf, e.observed_at)} before AS OF)` : ""}
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section>
          <h3>Impact</h3>
          <p>
            {item.impact.suspected_loss_band_kl_day
              ? `Suspected loss ${item.impact.suspected_loss_band_kl_day[0].toFixed(0)}–${item.impact.suspected_loss_band_kl_day[1].toFixed(0)} kL/day`
              : "No suspected-loss band (no physical-loss pattern)"}
            {item.impact.population ? ` · population ~${item.impact.population.toLocaleString("en")}` : ""}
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

        {d && (
          <section>
            <h3>Context</h3>
            <h4>Work orders</h4>
            {d.work_orders.length ? (
              <ul>
                {d.work_orders.map((w) => (
                  <li key={w.wo_id}>
                    <code>{w.wo_id}</code> {w.type} · <strong>{w.status}</strong> · opened {dhaka(w.opened_at)}
                    {w.assignee_role ? ` · ${w.assignee_role}` : ""}
                    {w.closed_at ? ` · closed ${dhaka(w.closed_at)} (${w.resolution_code ?? "no code"})` : ""}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted small">None.</p>
            )}
            <h4>Pressure feed</h4>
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
              <p className="muted small">No pressure sensor in this DMA.</p>
            )}
            <h4>Citizen reports ({d.reports.length})</h4>
            {d.reports.length ? (
              <ul className="reports">
                {d.reports.map((r) => (
                  <li key={r.report_id} className={r.dedup_of ? "dup" : ""}>
                    <span lang={r.detected_language === "bn" ? "bn" : undefined}>{r.text}</span>
                    <div className="muted small">
                      {r.report_id} · {r.channel} · {dhaka(r.ts)} · {r.detected_language ?? r.language} · intent {r.intent ?? "—"}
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
        )}
      </div>
    </aside>
  );
}
