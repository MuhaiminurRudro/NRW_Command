import type { OperatorRole, QueueResponse, SystemStatus } from "./types";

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

// Demo simplification (documented): the role switcher sets these headers; there is no real auth.
function headers(): HeadersInit {
  return { "X-Actor": ACTOR_NAMES[currentRole], "X-Actor-Role": currentRole };
}

// Polls run every 5 s; a request that hangs longer than this is treated as an outage.
const REQUEST_TIMEOUT_MS = 8000;

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: headers(), signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) });
  if (!res.ok) throw new Error(`${path} -> HTTP ${res.status}`);
  return (await res.json()) as T;
}

export const api = {
  systemStatus: () => getJson<SystemStatus>("/api/system/status"),
  queue: () => getJson<QueueResponse>("/api/queue"),
};
