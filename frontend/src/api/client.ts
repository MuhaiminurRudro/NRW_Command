import type {
  CaseDetail,
  CaseStats,
  CaseSummary,
  CitizenAreas,
  CitizenComplaint,
  CitizenStatus,
  CrewInfo,
  DbState,
  DmaDetail,
  Explanation,
  FaultsState,
  IngestBatch,
  MapData,
  OperatorRole,
  QueueResponse,
  Rejection,
  Scenario,
  SimInputs,
  SimRequest,
  SimResult,
  SystemStatus,
  TransitionBody,
} from "./types";

const ACTOR_NAMES: Record<OperatorRole, string> = {
  coordinator: "Coordinator-A",
  crew_lead: "Crew lead N1",
  nrw_analyst: "NRW analyst-A",
};

let currentRole: OperatorRole = (localStorage.getItem("nrw.role") as OperatorRole) || "coordinator";

export function setOperatorRole(role: OperatorRole) {
  currentRole = role;
  localStorage.setItem("nrw.role", role);
}

export function getOperatorRole(): OperatorRole {
  return currentRole;
}

export function actorName(role: OperatorRole = currentRole): string {
  return ACTOR_NAMES[role];
}

// Admin token (only needed when the server sets ADMIN_TOKEN). Kept for this browser tab only.
export function getAdminToken(): string {
  return sessionStorage.getItem("nrw.adminToken") || "";
}

export function setAdminToken(token: string) {
  if (token) sessionStorage.setItem("nrw.adminToken", token);
  else sessionStorage.removeItem("nrw.adminToken");
}

// Demo simplification (documented): the role switcher sets these headers; there is no real auth.
function headers(admin = false): Record<string, string> {
  const h: Record<string, string> = { "X-Actor": ACTOR_NAMES[currentRole], "X-Actor-Role": currentRole };
  if (admin && getAdminToken()) h["X-Admin-Token"] = getAdminToken();
  return h;
}

// Polls run every 5 s; a request that hangs longer than this is treated as an outage.
const REQUEST_TIMEOUT_MS = 8000;

/** An API error with the server's message (FastAPI `detail`, string or {code, message}). */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
    public retryInS?: number,
  ) {
    super(message);
  }
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  opts: { admin?: boolean; timeoutMs?: number; signal?: AbortSignal; anonymous?: boolean } = {},
): Promise<T> {
  const timeout = AbortSignal.timeout(opts.timeoutMs ?? REQUEST_TIMEOUT_MS);
  const init: RequestInit = {
    method,
    // The public citizen form sends no operator identity at all.
    headers: { ...(opts.anonymous ? {} : headers(opts.admin)), ...(body !== undefined && !(body instanceof FormData) ? { "Content-Type": "application/json" } : {}) },
    // A caller's signal (e.g. TanStack Query cancelling a superseded simulation) aborts the request too.
    signal: opts.signal ? AbortSignal.any([timeout, opts.signal]) : timeout,
  };
  if (body !== undefined) init.body = body instanceof FormData ? body : JSON.stringify(body);
  const res = await fetch(path, init);
  if (!res.ok) {
    let message = `${path} -> HTTP ${res.status}`;
    let code: string | undefined;
    let retryInS: number | undefined;
    try {
      const j = await res.json();
      const d = j.detail;
      if (typeof d === "string") message = d;
      else if (d && typeof d === "object" && "message" in d) {
        message = String(d.message);
        code = d.code;
        if (typeof d.retry_in_s === "number") retryInS = d.retry_in_s;
      } else if (Array.isArray(d)) message = d.map((e: { msg?: string }) => e.msg).join("; ");
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message, code, retryInS);
  }
  return (await res.json()) as T;
}

const get = <T,>(path: string) => request<T>("GET", path);

export const api = {
  systemStatus: () => get<SystemStatus>("/api/system/status"),
  queue: () => get<QueueResponse>("/api/queue"),
  explanation: (dma: string) => get<Explanation>(`/api/queue/${dma}/explanation`),
  dma: (dma: string) => get<DmaDetail>(`/api/dma/${dma}`),
  map: () => get<MapData>("/api/map"),
  crews: () => get<{ as_of: string; crews: CrewInfo[] }>("/api/crews"),

  cases: (status?: string) => get<{ as_of: string; count: number; cases: CaseSummary[] }>(`/api/cases${status ? `?status=${status}` : ""}`),
  caseDetail: (id: string) => get<CaseDetail>(`/api/cases/${id}`),
  caseStats: () => get<CaseStats>("/api/cases/stats"),
  transition: (id: string, body: TransitionBody) =>
    request<CaseDetail & { warnings: string[] }>("POST", `/api/cases/${id}/transition`, body, { timeoutMs: 30000 }),
  openCase: (dma_id: string, note?: string) => request<CaseDetail>("POST", "/api/cases", { dma_id, note }),
  auditExportUrl: (format: "csv" | "json", caseId?: string) =>
    `/api/audit/export?format=${format}${caseId ? `&case_id=${caseId}` : ""}`,

  scenarios: () => get<Scenario[]>("/api/scenarios"),
  replay: (id: string) => request<Record<string, unknown>>("POST", `/api/scenarios/${id}/replay`, undefined, { timeoutMs: 60000 }),
  reset: () => request<Record<string, unknown>>("POST", "/api/admin/reset", undefined, { admin: true, timeoutMs: 120000 }),
  ingestKinds: () => get<{ tabular: string[]; document: string[] }>("/api/ingest/kinds"),
  upload: (kind: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Record<string, unknown>>("POST", `/api/ingest/${kind}`, form, { timeoutMs: 60000 });
  },
  batches: () => get<IngestBatch[]>("/api/ingest/batches?limit=20"),
  rejections: () => get<Rejection[]>("/api/ingest/rejections?limit=50"),

  faults: () => get<FaultsState>("/api/admin/faults"),
  setFaults: (faults: string[]) =>
    request<FaultsState & { recompute: Record<string, unknown> }>("POST", "/api/admin/faults", { faults }, { admin: true, timeoutMs: 30000 }),
  recompute: () => request<Record<string, unknown>>("POST", "/api/recompute", undefined, { admin: true, timeoutMs: 30000 }),
  simInputs: () => get<SimInputs>("/api/simulate/inputs"),
  simulate: (body: SimRequest, signal?: AbortSignal) =>
    request<SimResult>("POST", "/api/simulate", body, { timeoutMs: 15000, signal }),

  citizenAreas: () => request<CitizenAreas>("GET", "/api/citizen/areas", undefined, { anonymous: true }),
  citizenSubmit: (body: CitizenComplaint) =>
    request<CitizenStatus>("POST", "/api/citizen/reports", body, { anonymous: true, timeoutMs: 30000 }),
  citizenStatus: (ref: string) =>
    request<CitizenStatus>("GET", `/api/citizen/reports/${encodeURIComponent(ref.trim())}`, undefined, { anonymous: true }),

  dbFault: () => get<DbState>("/api/admin/db-fault"),
  setDbFault: (enabled: boolean) => request<DbState>("POST", "/api/admin/db-fault", { enabled }, { admin: true }),
};
