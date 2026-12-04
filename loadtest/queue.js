// Load test (plan 8.1): the prioritization API an operator's screen polls.
//   80% GET /api/queue            (ranked queue: the main read path; the UI polls it every 5 s)
//   20% GET /api/dma/{random id}  (evidence drawer: daily series, baseline band, reports, work orders, sensors)
// Stages: 0 -> 10 VUs over 30 s, 10 -> 50 over 60 s, 50 -> 0 over 30 s. Each VU waits 0.5-1.5 s between requests.
// Thresholds: errors < 1%, p95 < 300 ms (overall and per endpoint). Checks also validate the response body.
//
// Run (stack up):
//   docker compose --profile loadtest run --rm k6 run /scripts/queue.js --summary-export=/results/queue-baseline.json
// BASE_URL defaults to http://api:8000 (inside compose); set BASE_URL=http://web to go through the nginx proxy.
import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://api:8000";
const DMAS = [
  "DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-UTT-011",
  "DMA-JTR-002", "DMA-BRD-005", "DMA-MOT-012", "DMA-MDP-019",
];

export const options = {
  stages: [
    { duration: "30s", target: 10 },
    { duration: "60s", target: 50 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<300"],
    "http_req_duration{endpoint:queue}": ["p(95)<300"],
    "http_req_duration{endpoint:dma}": ["p(95)<300"],
    checks: ["rate>0.99"],
  },
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max"],
};

export function setup() {
  const r = http.get(`${BASE}/api/queue`);
  if (r.status !== 200) throw new Error(`API not ready: ${r.status}`);
  const q = r.json();
  console.log(`queue snapshot ${q.snapshot_id}, ${q.items.length} items, ingest ${q.global_ingest_status}, ranker ${q.ranker}`);
}

export default function () {
  if (Math.random() < 0.8) {
    const r = http.get(`${BASE}/api/queue`, { tags: { endpoint: "queue" } });
    check(r, {
      "queue 200": (x) => x.status === 200,
      "queue has 8 ranked items with factors": (x) => {
        const items = x.json("items");
        return Array.isArray(items) && items.length === 8 && items[0].rank === 1 && items[0].factors.length === 4;
      },
    });
  } else {
    const dma = DMAS[Math.floor(Math.random() * DMAS.length)];
    const r = http.get(`${BASE}/api/dma/${dma}`, { tags: { endpoint: "dma" } });
    check(r, {
      "dma 200": (x) => x.status === 200,
      "dma has series": (x) => (x.json("series") || []).length > 0,
    });
  }
  sleep(0.5 + Math.random());
}
