// Mirror of backend/app/contracts.py (frozen contract, plan §7.2). Keep in sync.

export type Band = "high" | "medium" | "low";
export type RoleName = "temporal" | "hydraulic" | "reports" | "impact";
export type RoleStatus = "ok" | "degraded" | "down";
export type IngestStatus = "ok" | "degraded" | "down" | "unknown";
export type Pattern =
  | "physical_loss"
  | "billing_artifact"
  | "demand_surge"
  | "multi_cause"
  | "report_driven_suspicion"
  | "report_cluster"
  | "recovering"
  | "normal";
export type NextAction =
  | "acoustic_survey"
  | "verify_reports"
  | "data_review"
  | "check_feed"
  | "monitor"
  | "excavation_repair";
export type CaseStatus = "new" | "assigned" | "acknowledged" | "in_progress" | "resolved" | "closed" | "escalated";

export interface Confidence {
  value: number;
  band: Band;
  drivers: string[];
}

export interface Factor {
  role: RoleName;
  status: RoleStatus;
  score?: number | null;
  weight?: number | null;
  contribution?: number | null;
  multiplier?: number | null;
  frozen_at?: string | null;
  note?: string | null;
}

export interface Evidence {
  id: string;
  type: string;
  text: string;
  source: string;
  observed_at?: string | null;
  value?: number | null;
  baseline?: number | null;
}

export interface CriticalSiteRef {
  site_id: string;
  type: "school" | "clinic" | "hospital" | "other";
  distance_m: number;
  name?: string | null;
}

export interface Impact {
  suspected_loss_band_kl_day: [number, number] | null;
  population?: number | null;
  critical_sites: CriticalSiteRef[];
}

export interface NextStep {
  action: NextAction;
  text: string;
  who?: string | null;
  crew_recommendation?: string | null;
}

export interface Hypothesis {
  hypothesis: string;
  p: number;
}

export interface CaseRef {
  case_id: string;
  status: CaseStatus;
  owner?: string | null;
  assignee?: string | null;
}

export interface QueueItem {
  rank: number;
  dma_id: string;
  dma_name: string;
  priority_score: number;
  patterns: Pattern[];
  confidence: Confidence;
  review_required: boolean;
  rules_fired: string[];
  factors: Factor[];
  evidence: Evidence[];
  impact: Impact;
  next_step: NextStep;
  disagreements: string[];
  alternatives_considered: Hypothesis[];
  human_decides: string[];
  caveats: string[];
  data_as_of: Record<string, string | null>;
  case: CaseRef | null;
}

export interface QueueResponse {
  snapshot_id: number | null;
  generated_at: string | null;
  as_of: string;
  policy_version: string;
  ranker: string;
  global_ingest_status: IngestStatus;
  mock: boolean;
  items: QueueItem[];
  read_only?: ReadOnlyInfo;
}

/** Present on any response served from the read-only cache while the database is down (plan 7.6). */
export interface ReadOnlyInfo {
  cached_at: string;
  cached_at_dhaka: string;
  reason: string;
  retry_in_s: number | null;
}

export interface BreakerState {
  state: "closed" | "open" | "half_open";
  failures: number;
  threshold: number;
  retry_in_s: number | null;
  cooldown_s: number;
  last_error: string | null;
}

export interface DbState {
  state: "ok" | "read_only";
  injected: boolean;
  breaker: BreakerState;
  cached_responses: number;
  snapshot_cached_at: string | null;
}

export interface SystemStatus {
  as_of: string;
  as_of_dhaka: string;
  global_ingest_status: IngestStatus;
  roles: Record<RoleName, RoleStatus | "not_loaded">;
  ranker: string;
  policy_version: string;
  app_version: string;
  faults: string[];
  faults_detail?: FaultsState;
  admin_protected: boolean;
  scenarios_applied: string[];
  snapshot: { id: number | null; created_at: string | null; age_seconds: number | null } | null;
  breakers?: Record<string, BreakerState>;
  db?: DbState;
  read_only?: ReadOnlyInfo;
}

export type OperatorRole = "coordinator" | "crew_lead" | "nrw_analyst";

// ---------------------------------------------------------------- Phase 6 views

export type FaultMode = "down" | "error" | "slow";

export interface FaultsState {
  active: string[];
  env: string[];
  runtime: string[];
  switchable: string[];
  modes?: FaultMode[];
  by_component?: Record<string, FaultMode | null>;
}

export interface Explanation {
  snapshot_id: number;
  as_of: string;
  dma_id: string;
  card_en: string;
  /** Short plain-language alert; absent only in snapshots made before it existed. */
  alert_en?: string;
  alert_bn: string;
  alert_banglish: string;
  evidence_ids: string[];
  fusion: Record<string, unknown> | null;
}

export interface SeriesPoint {
  ts: string;
  night_flow: number | null;
  consumption: number | null;
  inflow: number | null;
  loss: number | null;
  flags: string[];
  source: string;
}

export interface ValueBand {
  median: number | null;
  low: number | null;
  high: number | null;
}

export interface DmaDetail {
  as_of: string;
  dma: { dma_id: string; name: string; zone_code: string; population: number | null; geometry_generated: boolean };
  series: SeriesPoint[];
  baseline: { days: number; window_days: number; sigma: number; night_flow: ValueBand; loss: ValueBand; latest_flags: string[] } | null;
  reports: {
    report_id: string;
    ts: string;
    channel: string;
    text: string;
    language: string;
    detected_language: string | null;
    intent: string | null;
    resolution_method: string | null;
    dedup_of: string | null;
    cluster_id: string | null;
    needs_review: boolean;
    source: string;
  }[];
  work_orders: {
    wo_id: string;
    type: string;
    status: string;
    opened_at: string;
    closed_at: string | null;
    assignee_role: string | null;
    resolution_code: string | null;
    priority_hint: string | null;
  }[];
  pressure_events: { event_id: string; ts_start: string; ts_end: string | null; severity: string; pressure_kpa: number }[];
  sensors: { sensor_id: string; feed_status: string; last_live_at: string | null }[];
}

export interface MapDma {
  dma_id: string;
  name: string;
  geometry: { type: string; coordinates: number[][][] } | null;
  approximate: boolean;
  centroid: [number, number];
  rank: number | null;
  priority: number | null;
  band: "high" | "medium" | "low" | null;
  review_required: boolean | null;
  patterns: Pattern[];
  next_action: NextAction | null;
  case: CaseRef | null;
}

export interface MapData {
  snapshot_id: number | null;
  as_of: string | null;
  dmas: MapDma[];
  sites: { site_id: string; name: string; type: string; dma_id: string; lat: number; lon: number; radius_m: number }[];
  clusters: {
    cluster_id: string;
    dma_id: string;
    reports: number;
    unique: number;
    intents: string[];
    lat: number | null;
    lon: number | null;
    located: boolean;
  }[];
  unresolved_reports: { report_id: string; ts: string; reason: string | null; lat: number | null; lon: number | null }[];
}

export type CaseAction = "assign" | "acknowledge" | "start" | "resolve" | "close" | "false_positive" | "escalate";

export interface AuditRow {
  id: number;
  case_id: string;
  dma_id: string | null;
  at: string;
  recorded_at: string;
  actor: string;
  actor_role: string;
  action: string;
  from_status: CaseStatus | null;
  to_status: CaseStatus | null;
  note: string | null;
  override: boolean;
  snapshot_id: number | null;
  policy_version: string | null;
  details: Record<string, unknown>;
}

export interface CaseSummary {
  case_id: string;
  dma_id: string;
  status: CaseStatus;
  owner: string | null;
  owner_role: string | null;
  assignee: string | null;
  assignee_role: string | null;
  next_step: NextAction | null;
  priority_at_open: number | null;
  review_required_at_open: boolean;
  linked_wo_ids: string[];
  linked_report_ids: string[];
  resolution_code: string | null;
  opened_at: string;
  updated_at: string;
  closed_at: string | null;
}

export interface CaseDetail extends CaseSummary {
  allowed_actions: CaseAction[];
  audit: AuditRow[];
  warnings?: string[];
  read_only?: ReadOnlyInfo;
}

export interface CaseStats {
  total: number;
  by_status: Record<string, number>;
  false_positive_reasons: Record<string, number>;
  as_of: string;
}

export interface CrewInfo {
  crew_id: string;
  crew_name: string;
  crew_type: string;
  assignee_role: string | null;
  shift: string;
  status_now: string;
  max_jobs_per_shift: number | null;
  cases_held: string[];
}

export interface Scenario {
  id: string;
  title: string;
  expected: string;
  clock: string | null;
  files: string[];
  applied: boolean;
}

export interface IngestBatch {
  id: number;
  kind: string;
  source: string;
  filename: string | null;
  status: string;
  rows_total: number;
  accepted: number;
  rejected: number;
  started_at: string;
  finished_at: string | null;
}

export interface Rejection {
  id: number;
  batch_id: number;
  kind: string;
  source: string;
  filename: string | null;
  row: number | null;
  field: string | null;
  reason: string;
  raw: Record<string, unknown> | null;
  at: string;
}

export interface TransitionBody {
  action: CaseAction;
  note?: string;
  assignee?: string;
  next_step?: NextAction;
  override_reason?: string;
  resolution_code?: string;
  reason_code?: string;
}
