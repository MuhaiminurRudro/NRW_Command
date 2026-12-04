# NRW Command — Water Loss & Leak Prioritization Platform

NeuraHack 2026 final. Decision support for a water utility control room: it fuses DMA metrics, pressure
feeds, work orders and citizen reports into a ranked, explainable investigation queue with human-owned cases.
It never dispatches crews, changes billing or controls valves.

> Status: Phase 1 (scaffold) complete. See [PLAN.md](PLAN.md) for the build plan and progress.

## Prerequisites

- Docker Desktop (Compose v2). Nothing else is needed to run the stack.
- For local development only: Python 3.11 and Node 20+.

## Run (one command)

```bash
docker compose up --build
```

| Service | URL |
|---|---|
| Operator UI | http://localhost:8080 |
| API | http://localhost:8000 (OpenAPI docs at `/docs`) |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 (anonymous read-only; admin password from `GRAFANA_ADMIN_PASSWORD`, default `admin`) |

Settings are optional: copy `.env.example` to `.env` to override them. `Data_Pack/Data_Pack` is mounted
read-only into the API at `/data`.

## Confirm health

```bash
curl localhost:8000/healthz          # liveness  -> {"status":"ok"}
curl localhost:8000/readyz           # readiness -> database + Data_Pack checks
curl localhost:8000/api/system/status
docker compose exec api python -m pytest   # test suite inside the container
```

## Main API

| Endpoint | What it does |
|---|---|
| `GET /api/queue` | Ranked queue, served from the latest snapshot (frozen contract, `backend/app/contracts.py`) |
| `GET /api/queue/{dma_id}/explanation` | English card, Bangla and Banglish alerts, fusion decision record |
| `GET /api/roles[?dma_id=]` | Live R1-R4 outputs and the crew board (read-only) |
| `GET /api/reports/unresolved` | Reports whose DMA could not be resolved (rule F9) |
| `POST /api/scenarios/{a..e,holdout}/replay` | Replay a scenario; the queue is recomputed |
| `POST /api/ingest/{kind}` | Upload a CSV/JSON file; the queue is recomputed when rows are accepted |
| `GET /api/cases[?status=&dma_id=]` · `GET /api/cases/{id}` | Cases (opened automatically, unowned, after each fusion run); detail includes the audit trail and the actions allowed for the caller's role |
| `POST /api/cases` | Open a case manually (coordinator or NRW analyst) |
| `POST /api/cases/{id}/transition` | `{action, note, assignee, next_step, override_reason, resolution_code, reason_code}`; actor from `X-Actor` / `X-Actor-Role` |
| `GET /api/cases/stats` | Counts by status and analyst false-positive reasons |
| `GET /api/audit/export?format=csv\|json[&case_id=]` | Download the case audit trail |
| `GET /api/dma/{dma_id}` | 35-day series with the R1 baseline band, reports, work orders, pressure events and sensors (evidence drawer) |
| `GET /api/map` · `GET /api/crews` | Map layers (DMA polygons by priority, critical sites, report clusters, unresolved reports) · crew board with shift status and cases held |
| `GET /api/admin/faults` · `POST /api/admin/faults` | Read / set runtime faults: `{"faults": ["hydraulic:error", "ranker"]}`. Components: temporal, hydraulic, reports, impact, ranker. `name` = switched off, `name:error` = raises, `name:slow` = times out. `[]` clears |
| `GET /api/admin/db-fault` · `POST /api/admin/db-fault` | Database state and breaker · `{"enabled": true}` makes every database call fail (read-only mode) |
| `POST /api/admin/reset` · `/api/admin/clock` · `/api/recompute` | Demo controls (need `X-Admin-Token` when `ADMIN_TOKEN` is set) |

Demo B + C: `reset`, then replay `b`, then `c`, then open the UI on <http://localhost:8080>.

**Case workflow.** Each request carries `X-Actor-Role` (`coordinator`, `crew_lead` or `nrw_analyst`). The UI's role switcher sets it; this is a demo simplification with no real authentication.

| Action | Who | From → to | Needs |
|---|---|---|---|
| `assign` | coordinator | new / escalated → assigned | `assignee` (crew_id); `override_reason` if the item is REVIEW REQUIRED or the crew is not the recommended one |
| `acknowledge` · `start` | crew lead | assigned → acknowledged → in_progress | — |
| `resolve` | crew lead | in_progress → resolved | `resolution_code` |
| `close` | coordinator or analyst | resolved → closed | — |
| `false_positive` | NRW analyst | new → closed | `reason_code` + `note` |
| `escalate` | any role | assigned / acknowledged / in_progress → escalated | `note` |

A work-order closure ingested through the platform (Scenario E) closes the linked case. The audit shows actor `system:wo_sync`.

## Operator UI

<http://localhost:8080> (readable at 1366×768). The **Acting as** switcher on the right of the tab row sets the role for every request.

| Tab | What it shows and does |
|---|---|
| **Queue** | Ranked queue: pattern chips, stacked factor bar (R1/R2/R3 × R4), confidence and REVIEW REQUIRED badges, data age, next safe step with crew, case status. Hatched rows = live data late, frozen or missing. Click a row for the **evidence drawer**: card in EN / বাংলা / Banglish, night-flow and loss sparklines with the baseline band, rules fired, disagreements, alternatives, humans decide, caveats, evidence IDs with timestamps, impact, work orders, pressure feed, reports, and an "Open a case" button. Links use `/?dma=DMA-…`. |
| **Map** | DMA polygons coloured by priority (dashed = approximate boundary), rank labels, 400 m rings around critical sites, report clusters, grey markers for reports with no DMA (F9). Click a DMA for the drawer. Basemap from OpenStreetMap (set `VITE_TILE_URL` at build time to change it); with no internet the polygons still show, with a note. |
| **Cases** | List with status filters and false-positive feedback; detail with owner, assignee, next step, the action buttons the current role may use, the audit timeline, and CSV / JSON export (all or one case). Assigning a REVIEW REQUIRED item, or a crew other than the recommended one, asks for an override reason and a confirmation: "Low confidence — human review required. The system will not dispatch automatically." |
| **Data & scenarios** | Replay A–E and holdout, **Reset to baseline** (with confirmation), file upload by kind, recent batches, rejected rows with reasons. |
| **Admin** | Per component (R1–R4, learned ranker): healthy / switched off / raises errors / times out, with live role and circuit-breaker state (faults from `FAULTS=` are locked). "Fail every database call" for the read-only demo. Recompute, and the admin token (kept in the browser tab only). |

## Resilience and observability

**Faults and circuit breakers.**
- Each role runs with a timeout (`ROLE_TIMEOUT_S`, default 5 s; the ranker gets 2 s).
- After `BREAKER_THRESHOLD` failures in a row (default 3), that role's breaker opens and the role is not called.
- After `BREAKER_COOLDOWN_S` (default 30 s; it doubles after each failed trial, up to 120 s), one trial run happens by itself. If it succeeds, the breaker closes.
- While a role is down, its weight is shared out over the others (F7) and confidence drops.
- When the ranker is down, the MCDA fallback ranks and every item is REVIEW REQUIRED (F10).
- The system bar marks a role whose breaker is not closed with ⚡.

**Database fault (read-only mode).**
- If the database fails (real error, `FAULTS=db`, or the Admin switch), the API answers GETs from its last good responses. The queue and status also come from `last_snapshot.json`, so this works after a restart too.
- Those answers carry a `read_only` field and an `X-NRW-Read-Only` header.
- Every change is refused with 503 `{"code": "read_only"}`.
- The UI shows a red "Read-only — cached at HH:MM" banner and disables case actions, uploads and replays.
- Retries back off from 1 s to 30 s, and the UI recovers within one refresh.

**Logs.**
- Logs are JSON lines: `docker compose logs api --no-log-prefix`.
- Events: `ingest_batch`, `ingest_reject`, `fusion_run`, `fusion_decision`, `role_down`, `ranker_fallback`, `case_transition`, `wo_sync`, `circuit_open` / `circuit_closed`, `db_unavailable` / `db_recovered`, `http_request`.
- Redaction:
  - report text is never logged (`[redacted N chars]`);
  - phone numbers (`01[3-9]…`, `+880…`) and e-mail addresses are masked;
  - lat/lon are rounded to 3 decimals.

**Metrics and Grafana.**
- Prometheus scrapes `/metrics` every 5 s.
- Grafana opens on the **NRW Command — platform overview** dashboard (`ops/grafana/provisioning/dashboards/nrw-overview.json`). It shows:
  - stat panels: ranker, database, open breakers, REVIEW REQUIRED, snapshot age, requests/s;
  - request rate and p50/p95;
  - error rate, ingest accepted vs rejected, role health with breaker state, data age per DMA, REVIEW REQUIRED over time, case transitions, fusion duration.
- To edit the dashboard, change `ops/grafana/build_dashboard.py`, then run `python ops/grafana/build_dashboard.py ops/grafana/provisioning/dashboards/nrw-overview.json`.

## End-to-end tests (real Chrome)

With the stack running (`docker compose up`), these drive the live system through <http://localhost:8080> while the UI is open in Chrome. They reset the demo data at the start and the end.

```bash
cd e2e && npm install
npm run phase5        # case workflow: every action, refusal, scenario, export download and an api restart
npm run phase6        # operator UI by clicks: shell, queue, drawer, cases + actions + override dialog, exports,
                      #   scenarios, upload + rejections, faults, map (also with tiles blocked), 1366x768, API outage, reset
npm run phase6-token  # restarts the api with a random ADMIN_TOKEN: refused without it, works once entered in the UI
npm run phase6-f9     # uploads a report with no DMA (e2e/fixtures) and checks its map marker is in view
npm run phase7        # faults + breakers (off / error / timeout, self-recovery), database read-only mode (also
                      #   FAULTS=db at startup), log events + PII redaction, Grafana panels have data (~4 min)
```

Set `CHROME_PATH` if Chrome is not in a standard location, `HEADED=1` to watch the run, and `SLOWMO=300` (ms per action) to follow it live, e.g. `HEADED=1 SLOWMO=300 npm run phase7`. Downloads and screenshots go to `e2e/results/`.

## Local development

```bash
# backend (Windows: .venv\Scripts\python.exe)
python -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/python -m pytest

# frontend (dev server proxies /api to localhost:8000)
cd frontend && npm install && npm run dev
```

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | FastAPI app, ingest, intelligence roles, fusion, cases, tests |
| `frontend/` | React operator UI (served by nginx in Docker) |
| `ops/` | Prometheus and Grafana provisioning |
| `loadtest/` | k6 scripts and results |
| `docs/` | Architecture, data note, responsible design, validation |
| `Data_Pack/Data_Pack/` | Provided data (read-only) |
