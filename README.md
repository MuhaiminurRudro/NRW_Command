# NRW Command — Water Loss & Leak Prioritization Platform

NeuraHack 2026 final. Decision support for a water utility control room: it fuses DMA metrics, pressure
feeds, work orders and citizen reports into a ranked, explainable investigation queue with human-owned cases.
It never dispatches crews, changes billing or controls valves.

> Status: Phases 0–9 complete: load-tested, verified on a clean deploy, documented, and the three demos rehearsed in a real browser (see [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)).
> See [PLAN.md](PLAN.md) for the build plan and [PROGRESS.md](PROGRESS.md) for the log.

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

**First start.**
- The first build downloads Python and npm packages, so it needs internet. It took about 4 minutes on a 4-core laptop. Later builds use the cache.
- The API trains its models on first start (a few seconds) and is ready when `/readyz` answers `ok`.
- Grafana runs its database migrations on first start and needs up to a minute before the dashboard opens.
- Give Docker Desktop at least 4 CPUs and 4 GB of memory. The whole stack was tested with 8 vCPU / 5.7 GB.
- To start again from nothing: `docker compose down -v` (removes the database volume), then `docker compose up --build`.

## Data and scenarios

- On first start, with an empty database, the API loads the baseline from `Data_Pack/Data_Pack/samples` and generates the synthetic history (295 rows, seed 2026). What is original and what is generated is described in [docs/DATA_NOTE.md](docs/DATA_NOTE.md).
- Scenarios A–E and the holdout are loaded only when replayed. Replays only move the simulated clock forward, so **reset before each demo**.

| Way | Replay Scenario B | Reset to baseline |
|---|---|---|
| UI | Data tab → "Replay" on B | Data tab → "Reset to baseline" |
| API | `curl -X POST localhost:8080/api/scenarios/b/replay` | `curl -X POST localhost:8080/api/admin/reset` |
| CLI | `docker compose exec api python -m app.cli scenario b` | `docker compose exec api python -m app.cli reset` |

More CLI commands: `ingest samples`, `ingest invalid` (all 6 rows rejected and logged), `ingest file <kind> <path>`, `status`, `train`, `roles`.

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

<http://localhost:8080> (readable at 1366×768). The design principles are in [docs/UI_DESIGN.md](docs/UI_DESIGN.md): one question per screen, details on demand, colour only for meaning, plain words, problems shown and normality hidden.

**Top bar.** The five tabs; a **health indicator** ("All systems normal", or the most important problem first, e.g. "R2 unavailable ⚡", "Database read-only"). Click it for the clock (Dhaka + UTC), data ingest, the four roles with circuit breakers, the ranking model, the database and versions. Then "As of … Dhaka" and the **Acting as** switcher, which sets the role for every request.

| Tab | What it shows and does |
|---|---|
| **Queue** | Summary (act now / need review / with data issues), then the ranked table: rank, area, what we see (pattern chips + a thin factor bar: flow anomalies, pressure & work orders, citizen reports; striped = degraded input; hover for the numbers), confidence (High / Medium / Low, "Needs review", and data-age chips only when data is late), next safe step with the suggested or assigned crew and the case. Hatched rows = live data late, frozen or missing. Click a row for the **evidence drawer**: *Summary* (next safe step, open or view the case, why it ranks #N per role, impact, alert text in EN / বাংলা / Banglish, data freshness), *Evidence* (night-flow and loss sparklines with the baseline band, rules applied, disagreements, alternatives, evidence IDs with timestamps) and *Context* (work orders, pressure feed, citizen reports). Links use `/?dma=DMA-…`. |
| **Map** | DMA polygons coloured by priority (dashed = approximate boundary), rank labels, optional 400 m rings around critical sites and report clusters, grey markers for reports with no DMA (F9); the legend floats on the map. Click a DMA for the drawer. Basemap from OpenStreetMap, greyed so the priorities stand out (set `VITE_TILE_URL` at build time to change it); with no internet the polygons still show, with a note. |
| **Cases** | List with status filters, false-positive feedback and CSV / JSON audit export. The case page shows a status stepper (New → Assigned → Acknowledged → In progress → Resolved → Closed), "What happens next" with only the actions the current role may use, the audit timeline, and the facts (area's current rank and confidence, owner, assignee, crew). Assigning a review-required item, or a crew other than the suggested one, asks for an override reason and a confirmation: "Low confidence — human review required. The system will not dispatch automatically." |
| **Data** | Replay scenarios A–E and the holdout, **Reset to baseline** (with confirmation), file upload by kind, recent batches, rejected rows with reasons. |
| **Admin** | Simulate failures per component (flow anomalies, pressure & work orders, citizen reports, impact, learned ranker): healthy / switched off / raises errors / times out, with live status and circuit-breaker state (faults from `FAULTS=` are locked). "Database: read-only mode from cache". Recompute, the admin token (kept in the browser tab only) and versions. |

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

## Load test

k6 runs inside the compose network (profile `loadtest`): 80% `GET /api/queue`, 20% `GET /api/dma/{id}`, ramping to
50 virtual users over 2 minutes. Pass criteria are errors below 1% and p95 below 300 ms. Measured: p95 6.1 ms
at baseline and 10.4 ms with Scenario C applied, with 0 errors. Method, results, Grafana screenshots and the bottleneck
the first run found are in [loadtest/RESULTS.md](loadtest/RESULTS.md).

```bash
curl -X POST http://localhost:8080/api/admin/reset
docker compose --profile loadtest run --rm --no-deps k6 run /scripts/queue.js --summary-export=/results/queue-baseline.json
```

- `--no-deps` stops compose from recreating the running api container.
- In Git Bash on Windows, prefix the command with `MSYS_NO_PATHCONV=1`. Otherwise Git Bash rewrites `/scripts/...` into a Windows path.
- `-e BASE_URL=http://web` sends the load through the nginx proxy, the same path the browser uses.

## End-to-end tests (real Chrome)

With the stack running (`docker compose up`), these drive the live system through <http://localhost:8080> while the UI is open in Chrome. They reset the demo data at the start and the end.

```bash
cd e2e && npm install
npm run phase5        # case workflow: every action, refusal, scenario, export download and an api restart
npm run phase6        # operator UI by clicks: top bar + health panel, queue, drawer tabs, cases + stepper + actions,
                      #   override dialog, exports,
                      #   scenarios, upload + rejections, faults, map (also with tiles blocked), 1366x768, API outage, reset
npm run phase6-token  # restarts the api with a random ADMIN_TOKEN: refused without it, works once entered in the UI
npm run phase6-f9     # uploads a report with no DMA (e2e/fixtures) and checks its map marker is in view
npm run phase7        # faults + breakers (off / error / timeout, self-recovery), database read-only mode (also
                      #   FAULTS=db at startup), log events + PII redaction, Grafana panels have data (~4 min)
npm run ui-a11y       # 1024x768, 1280x720, 1366x768, 1920x1080 (no sideways scroll, top bar, drawer, map legend)
                      #   + keyboard only: health panel, role switch, queue row -> drawer -> tabs -> Esc, case actions
npm run wording       # no verdict words on any rendered screen (baseline + every scenario); a connection-review
                      #   work order shows as "category only, not a finding" and does not change the ranking
npm run shots         # screenshot tour of every screen (no assertions) -> e2e/results/ui_*.png
npm run realtime      # an untouched viewer window updates by itself (no reload) when another user replays, assigns or
                      #   switches a fault, and when the CLI changes data; prints the delay for each (UI polls every 5 s)
npm run demo          # docs/DEMO_SCRIPT.md click by click (demos B, C, B+C), checks each step, times it
                      #   -> e2e/results/demo_*.png; DEMO=B|C|BC, RUNS=2, HEADED=1 PAUSE=6000 to practise over it
```

Set `CHROME_PATH` if Chrome is not in a standard location, `HEADED=1` to watch the run, and `SLOWMO=300` (ms per action) to follow it live, e.g. `HEADED=1 SLOWMO=300 npm run phase7`. Downloads and screenshots go to `e2e/results/`.

## Documents

| Document | Contents |
|---|---|
| [docs/DATA_NOTE.md](docs/DATA_NOTE.md) | Where every row comes from (original, generated, scenario, holdout), the generator, the holdout fill rule, assumptions, limitations |
| [docs/RESPONSIBLE_DESIGN.md](docs/RESPONSIBLE_DESIGN.md) | What the system never does, when a human must review, safe wording, personal data, known false positives |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | The three live demos (B, C, B+C) step by step: exact clicks, what to point at, what to say, recovery tips |
| [docs/UI_DESIGN.md](docs/UI_DESIGN.md) | Operator UI principles and layout |
| [docs/VALIDATION.md](docs/VALIDATION.md) | Role metrics on real and generated data, ranking quality, ablation (every role changes the ranking); reproduce with `docker compose exec api python -m app.evaluation` |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data flow, the four roles, fusion rules, cases, resilience, API (with diagrams) |
| [loadtest/RESULTS.md](loadtest/RESULTS.md) | Load test method and results |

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
