# Load test results (Phase 8)

**Path tested:** the prioritization API, which every operator screen polls.

| Endpoint | Share of requests | What it serves |
|---|---|---|
| `GET /api/queue` | 80% | the ranked queue: every item with its factors, confidence, review flag, next step and case |
| `GET /api/dma/{id}` | 20% | the evidence drawer: a random DMA's daily series with the baseline band, its reports, work orders, pressure events and sensors |

**Tool:** k6 0.55 (`grafana/k6` image, compose profile `loadtest`). k6 runs inside the compose network and calls the api container directly (`http://api:8000`).

**Load profile:**
- 0 → 10 virtual users over 30 s, then 10 → **50** over 60 s, then 50 → 0 over 30 s: 2 minutes in total.
- Each virtual user waits 0.5–1.5 s between requests, which roughly matches a busy operator screen. The UI itself polls every 5 s.

**Pass criteria (k6 thresholds):**
- errors below 1%;
- p95 latency below 300 ms, overall and for each endpoint;
- more than 99% of body checks pass. The queue check requires 8 ranked items with 4 factors each; the DMA check requires a non-empty series.

Script: [`queue.js`](queue.js).

**Machine:**
- one laptop: Intel Core i5-8250U (4 cores / 8 threads, 1.6 GHz), 11.9 GB RAM, Windows 11;
- Docker Desktop 27.4: 8 vCPU, 5.7 GB;
- the whole stack ran on it during the test: api, web, Prometheus, Grafana, plus k6 itself;
- the API is one uvicorn process. That is deliberate: the circuit breakers, read-only cache and fault state live in process memory.

## Results

| Run | Data state | Requests | Avg rate (peak) | Errors | p50 | p90 | p95 | p99 | Max | Checks | Thresholds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Baseline** | normal (`AS_OF` 00:30 Dhaka) | 2,703 | 22.4 req/s (~35) | **0.00%** | 3.1 ms | 4.9 ms | **6.1 ms** | 9.9 ms | 19.8 ms | 5,404 / 5,404 | ✅ all pass |
| **Degraded** | **Scenario C applied**: ingest degraded, GUL pressure stale, MDP offline, 2 items need review | 2,692 | 22.4 req/s (~35) | **0.00%** | 4.3 ms | 8.0 ms | **10.4 ms** | 19.1 ms | 34.5 ms | 5,382 / 5,382 | ✅ all pass |
| Baseline **through nginx** (`BASE_URL=http://web`, the browser's path) | normal | 2,684 | 22.3 req/s | **0.00%** | 3.5 ms | 5.5 ms | **7.1 ms** | 12.3 ms | 239 ms | 5,366 / 5,366 | ✅ all pass |

**Per endpoint (p95 / p99 / max):**

| Run | `/api/queue` | `/api/dma/{id}` |
|---|---|---|
| Baseline | 6.0 / 9.4 / 16.8 ms | 6.2 / 14.2 / 19.8 ms |
| Degraded (C) | 9.9 / 16.1 / 30.4 ms | 12.4 / 24.4 / 34.5 ms |

**Grafana during each run** (the time range is pinned to the run):
- [grafana-baseline.png](results/grafana-baseline.png)
- [grafana-degraded.png](results/grafana-degraded.png)

The request-rate panel shows the ramp. Latency p95 stays at about 5–10 ms, error rate is 0%, and the degraded run shows "REVIEW REQUIRED 2" with GUL pressure 3.97 h old.

**Raw k6 output:**
- `results/queue-baseline.txt` and `.json` (`--summary-export`);
- `results/queue-degraded.txt` and `.json`;
- the start and end time (UTC) of each run: `results/*.start`.

## What the first run found, and the fix

The first runs **failed the latency thresholds**, with 0 errors but a long tail:

| Run (before the fix) | p50 | p95 | p99 | Max |
|---|---|---|---|---|
| all requests | 29 ms | **4.54 s** | 6.67 s | 9.1 s |
| `/api/dma/{id}` | 40 ms | **6.68 s** | 8.33 s | 9.1 s |
| `/api/queue` | 19 ms | 1.85 s | 3.13 s | 4.0 s |

Files: `results/before-fix/`. The first of those runs also had Chrome loading Grafana at the peak; the second ran on a quiet machine and was worse.

**How the cause was found:**
1. The API logs showed no recompute or other background work during the run. Latency jumped from about 30 ms to 4–9 s once the load passed about 40 req/s.
2. A closed-loop capacity test showed `/api/dma` *losing* throughput as clients were added: 28.5 req/s with 1 client, **3.8 req/s with 10**.
3. Pinning numpy/OpenBLAS to 1 thread (it ran 8 per call) did not change this. That pin is kept in the image because it is correct for a threaded server.
4. Sampling every thread's stack under load put almost every sample on one line: `load_bundle` reading **every DMA's metric rows as ORM objects on every drawer request**. That is pure-Python work under the GIL, while the sqlite driver releases and re-takes the GIL for each row, so with many threads the hand-offs queue up (a "GIL convoy").

**Fix:**
- `/api/dma/{id}` now reads only that DMA's rows.
- Metric rows are read as plain column tuples instead of ORM objects.
- Both endpoints are cached in `app/readcache.py` and rebuilt once per data change:
  - any committed INSERT, UPDATE or DELETE bumps a data generation, and a rolled-back write does not. This is an engine-level hook, so no write path can forget it;
  - the same hook commits a fresh random **data token** with every write, so writes from *another process* (the CLI: `docker compose exec api python -m app.cli scenario c`) also invalidate the cache. The first version missed those: after a CLI replay the API kept serving the old queue. This was found while writing the docs and fixed (see below);
  - every request reads the token from the database, so a broken database still switches the API to read-only mode (Phase 7) instead of being hidden by the cache.
- `tests/test_readcache.py` checks:
  - a case transition and a scenario ingest show up at once;
  - a write from a separate Python process shows up at once;
  - only committed writes invalidate;
  - an unknown DMA (404) is not cached.
- The responses are **byte-for-byte identical** before and after the change. This was checked for all 8 DMAs at baseline and after Scenarios C + E.

**Re-run after the cross-process fix** (baseline, same script): 2,716 requests, 0.00% errors, p50 3.1 ms, p95 **6.1 ms**, p99 11.4 ms, max 124 ms. All thresholds pass, so the token read costs nothing measurable. File: `results/queue-baseline-token.txt` / `.json`.

**Capacity after the fix** (informal closed-loop test: N clients sending back-to-back with no think time, 8 s each, from the host):

| Endpoint | 1 client | 10 clients | 20 clients |
|---|---|---|---|
| `/api/dma/{id}` | 82 req/s, p95 26 ms | **154 req/s**, p95 94 ms (was 3.8 req/s, p95 3.7 s) | 144 req/s, p95 220 ms |
| `/api/queue` | — | **152 req/s**, p95 88 ms (was 58 req/s) | 149 req/s, p95 195 ms |

## How to run it

With the stack up (`docker compose up -d`):

```bash
# baseline
curl -X POST http://localhost:8080/api/admin/reset
docker compose --profile loadtest run --rm --no-deps k6 run /scripts/queue.js --summary-export=/results/queue-baseline.json

# degraded mode: apply Scenario C first
curl -X POST http://localhost:8080/api/scenarios/c/replay
docker compose --profile loadtest run --rm --no-deps k6 run /scripts/queue.js --summary-export=/results/queue-degraded.json
```

- `--no-deps` keeps compose from recreating the running api container for the load test.
- In Git Bash on Windows, prefix the command with `MSYS_NO_PATHCONV=1`. Otherwise Git Bash rewrites `/scripts/queue.js` into a Windows path. PowerShell and Linux/macOS need nothing extra.
- Set `-e BASE_URL=http://web` to load the same path through the nginx proxy that the browser uses.

## Limits of this test

- It is one laptop, with the load generator on the same machine as the system under test. The numbers show the behaviour at the target concurrency, not the limits of server hardware.
- These are read paths only. Ingest (writes) was not load-tested. Each ingest triggers a fusion recompute: 150–400 ms, median 187 ms over 26 runs in the API logs. Triggers that arrive during a run are merged into one more run.
- At 20 back-to-back clients the API is near its single-process ceiling (about 150 req/s). Beyond that, latency grows linearly. More processes would need the breaker, fault and read-only state moved out of process memory (for example into Redis). That is not needed for one control room.
