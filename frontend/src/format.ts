// Display helpers. Wording follows plan §13 (safe language).
import type { NextAction, Pattern, QueueItem } from "./api/types";

const dhakaFmt = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Dhaka",
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function dhaka(iso: string | null | undefined): string {
  if (!iso) return "—";
  return dhakaFmt.format(new Date(iso));
}

export function utcShort(iso: string | null | undefined): string {
  if (!iso) return "—";
  return iso.slice(0, 16).replace("T", " ") + "Z";
}

/** Age of a timestamp relative to the simulated clock, e.g. "3h 58m". */
export function ageFrom(asOf: string, iso: string | null | undefined): string {
  if (!iso) return "—";
  const mins = Math.round((new Date(asOf).getTime() - new Date(iso).getTime()) / 60000);
  if (mins < 0) return "future";
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  if (h < 48) return `${h}h ${mins % 60}m`;
  return `${Math.floor(h / 24)}d ${h % 24}h`;
}

/** R1 expects the latest daily metrics row to be at most 30 h old (plan 7.4). */
export const METRICS_EXPECTED_AGE_H = 30;

export type Level = "ok" | "warn" | "bad" | "na";

/** A DMA with no pressure sensor is a structural gap, not a live data problem: R2 still runs on work orders. */
export function noPressureSensor(item: QueueItem): boolean {
  const h = item.factors.find((f) => f.role === "hydraulic");
  return !!h && h.status === "degraded" && !h.frozen_at && !item.data_as_of["pressure"];
}

/** True when some input is actually late, frozen or missing right now (drives the hatched row). */
export function hasLiveDataIssue(item: QueueItem): boolean {
  return item.factors.some(
    (f) => f.status === "down" || (f.status === "degraded" && !(f.role === "hydraulic" && noPressureSensor(item))),
  );
}

export function pressureState(item: QueueItem, asOf: string): { text: string; level: Level } {
  const h = item.factors.find((f) => f.role === "hydraulic");
  // Down because the sensor feed is offline (F5) vs because the R2 role itself is unavailable (F7).
  if (h?.status === "down") {
    return /Pressure feed .* offline/.test(h.note ?? "")
      ? { text: "pressure offline", level: "bad" }
      : { text: "R2 unavailable", level: "bad" };
  }
  if (h?.frozen_at) return { text: `pressure stale ${ageFrom(asOf, h.frozen_at)}`, level: "warn" };
  if (noPressureSensor(item)) return { text: "no pressure sensor", level: "na" };
  return { text: `pressure ${ageFrom(asOf, item.data_as_of["pressure"])}`, level: "ok" };
}

export function metricsState(item: QueueItem, asOf: string): { text: string; level: Level } {
  const iso = item.data_as_of["metrics"];
  if (!iso) return { text: "metrics missing", level: "bad" };
  const t = item.factors.find((f) => f.role === "temporal");
  const hours = (new Date(asOf).getTime() - new Date(iso).getTime()) / 3600000;
  const late = hours > METRICS_EXPECTED_AGE_H || t?.status !== "ok";
  return { text: `metrics ${ageFrom(asOf, iso)}`, level: t?.status === "down" ? "bad" : late ? "warn" : "ok" };
}

export const PATTERN_LABEL: Record<Pattern, string> = {
  physical_loss: "Suspected physical loss",
  billing_artifact: "Possible billing artifact",
  demand_surge: "Demand surge",
  multi_cause: "Multi-cause",
  report_driven_suspicion: "Report-driven suspicion",
  report_cluster: "Report cluster",
  recovering: "Recovering",
  normal: "No unusual pattern",
};

export const ACTION_LABEL: Record<NextAction, string> = {
  acoustic_survey: "Acoustic survey",
  verify_reports: "Verify reports",
  data_review: "Data review",
  check_feed: "Check sensor feed",
  monitor: "Monitor",
  excavation_repair: "Excavation (after confirmation)",
};

export const ROLE_SHORT: Record<string, string> = {
  temporal: "R1 Temporal",
  hydraulic: "R2 Hydraulic",
  reports: "R3 Reports",
  impact: "R4 Impact",
};

/** One-line meaning of each fusion rule (backend app/fusion/policy.py, policy fusion-1.0.0). */
export const RULE_LABEL: Record<string, string> = {
  F1: "Corroboration: two or more roles agree on fresh data, so evidence is boosted (x1.15).",
  F2: "Reports only: citizen reports without metric or pressure support. Verify first; confidence capped at 0.50.",
  F3: "Billing artifact: the consumption spike is a billing-cycle effect, so the temporal score is zeroed.",
  F4: "Late or flagged data: a late pressure feed (inputs frozen at the last live reading) or a flow reading flagged stale or estimated; confidence capped at 0.74 (never high).",
  F5: "Sensor offline: hydraulic role excluded for this DMA; confidence capped at 0.44.",
  F6: "Multi-cause: demand rise and suspected physical loss separated; demand is not counted as loss.",
  F7: "Role unavailable: weights renormalised over the remaining roles; confidence x0.8 per missing role.",
  F8: "Recovering: a work order closed recently and the metrics are back near baseline.",
  F9: "Unresolved reports: reports whose DMA could not be resolved count toward no DMA and need review.",
  F10: "Fallback ranker (MCDA) in use: every item needs manual review; confidence capped at 0.74.",
};

export const CASE_ACTION_LABEL: Record<string, string> = {
  assign: "Assign crew",
  acknowledge: "Acknowledge",
  start: "Start work",
  resolve: "Resolve",
  close: "Close (verified)",
  false_positive: "Mark false positive",
  escalate: "Escalate",
  open: "Opened",
  wo_closed: "Closed by work order",
  wo_update: "Work order updated",
};

/** Work-order types in plain words. A connection review is a category of field check, never a finding (PDF §3, §15). */
export const WO_TYPE_LABEL: Record<string, string> = {
  suspected_leak: "Suspected leak",
  meter_audit: "Meter audit",
  pressure_survey: "Pressure survey",
  illegal_connection_review: "Connection review (category only, not a finding)",
};

export function woTypeLabel(type: string): string {
  return WO_TYPE_LABEL[type] ?? type.replace(/_/g, " ");
}

export const FALSE_POSITIVE_REASONS = ["billing_artifact", "demand_surge", "report_noise", "sensor_fault", "other"];
export const RESOLUTION_CODES = ["leak_repaired", "no_leak_found", "sensor_fixed", "meter_issue", "referred", "other"];

/** Plain-language names for the intelligence roles (the R-code is kept for traceability). */
export const ROLE_PLAIN: Record<string, string> = {
  temporal: "Flow anomalies",
  hydraulic: "Pressure & work orders",
  reports: "Citizen reports",
  impact: "Impact (people, sites)",
};

/** Same thresholds as the map and auto-open: 60+ act now, 30+ elevated (a case opens). */
export function priorityTier(score: number): "urgent" | "elevated" | "calm" {
  if (score >= 60) return "urgent";
  if (score >= 30) return "elevated";
  return "calm";
}

/** Data problems worth showing in the queue row. Healthy inputs are not listed (details are in the drawer). */
export function rowIssues(item: QueueItem, asOf: string): { text: string; level: Level }[] {
  const out: { text: string; level: Level }[] = [];
  const p = pressureState(item, asOf);
  if (p.level === "bad" || p.level === "warn") out.push(p);
  const m = metricsState(item, asOf);
  if (m.level === "bad" || m.level === "warn") {
    const t = item.factors.find((f) => f.role === "temporal");
    out.push(t?.status === "down" ? { text: "R1 unavailable", level: "bad" } : { text: `${m.text} old`.replace("missing old", "missing"), level: m.level });
  }
  const r = item.factors.find((f) => f.role === "reports");
  if (r?.status === "down") out.push({ text: "R3 unavailable", level: "bad" });
  return out;
}
