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
  admin_protected: boolean;
  scenarios_applied: string[];
  snapshot: { id: number | null; created_at: string | null; age_seconds: number | null } | null;
}

export type OperatorRole = "coordinator" | "crew_lead" | "nrw_analyst";
