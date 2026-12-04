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
  if (h?.status === "down") return { text: "pressure offline", level: "bad" };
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
