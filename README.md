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

## End-to-end tests (real Chrome)

With the stack running (`docker compose up`), these drive the live system through <http://localhost:8080> while the UI is open in Chrome. They reset the demo data at the start and the end.

```bash
cd e2e && npm install
npm run phase5        # case workflow: every action, refusal, scenario, export download and an api restart
```

Set `CHROME_PATH` if Chrome is not in a standard location, and `HEADED=1` to watch the run. Downloads and screenshots go to `e2e/results/`.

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
