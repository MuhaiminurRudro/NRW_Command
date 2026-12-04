# PLAN — Water Loss & Leak Prioritization Command Platform

NSUCEC NeuraHack 2026 Final · 7 hours · CPU only

**Sources:** `NeuraHack_2026___AI_Hackathon_Problem_Statement.pdf` and everything in `Data_Pack/Data_Pack/` (README, 10 schemas, 11 sample files, 7 scenario files).

**How to use this file:** work through Section 5 in order. Every step lists what to **Do**, which **Files** it touches, and a **Done when** check. Tick the boxes as you go. Sections 6–8 hold the workflows, contracts and expected results that the steps refer to.

---

## Contents

1. [Goal and how we score](#1-goal-and-how-we-score)
2. [What the data contains](#2-what-the-data-contains)
3. [Stack and repo layout](#3-stack-and-repo-layout)
4. [System workflow (end to end)](#4-system-workflow-end-to-end)
5. [Build workflow, step by step](#5-build-workflow-step-by-step)
6. [Runtime workflows](#6-runtime-workflows)
7. [Contracts: API, queue item, fusion rules, scoring](#7-contracts)
8. [Test and validation plan](#8-test-and-validation-plan)
9. [Demo scripts](#9-demo-scripts)
10. [Timeline and team split](#10-timeline-and-team-split)
11. [Cut list](#11-cut-list)
12. [Final pre-demo checklist](#12-final-pre-demo-checklist)
13. [Guardrails and safe wording](#13-guardrails-and-safe-wording)

---

## 1. Goal and how we score

**Goal:** help a control-room coordinator choose the next crew safely, with evidence, while the system keeps running. The system must say so plainly when data is late, missing or contradictory.

| Rubric dimension | Weight | Where we earn it |
|---|---|---|
| Intelligence and fusion | **25** | Roles R1–R4 (Phase 3), fusion policy (Phase 4), ablation evidence (§8.3) |
| Operator app and case workflow | **20** | UI (Phase 6), cases and audit (Phase 5) |
| Data ingest and scenarios | **15** | Ingest, rejection and generator (Phase 2), scenarios B and C (§6.4) |
| Resilience and safe behaviour | **15** | Fusion rules F4/F5/F7/F10, faults (Phase 7), no auto-dispatch |
| Deployment, observability, load test | **15** | Compose (Phase 1), metrics and Grafana (Phase 7), k6 (Phase 8) |
| Documentation | **10** | Phase 9 docs |

**Mandatory (PDF §6). Never cut these:**
- [ ] Ingest at least 2 source types
- [ ] At least 2 risk pattern types with evidence (not just threshold colours)
- [ ] Ranked queue with explicit ranking factors
- [ ] Lower confidence or a safe fallback when data is missing, late or conflicting
- [ ] Case workflow: assign → act → resolve/escalate, with visible status
- [ ] A working operator UI (a notebook alone does not count)
- [ ] AI/ML/NLP/statistics/optimisation that actually drives the ranking, not decoration
- [ ] Reproducible deploy, observability, a resilience demo, and load-test evidence

**Must NOT (PDF §3):**
- prove illegal use
- change billing or service automatically
- control valves
- show high confidence on stale or missing data

---

## 2. What the data contains

### 2.1 Files

Data lives in `Data_Pack/Data_Pack/`. **Ignore `Data_Pack/__MACOSX/`**; it only holds macOS metadata files.

| File | Rows | Notes |
|---|---|---|
| `samples/dma_master.csv` | 8 | Master DMA list; used for referential checks |
| `samples/dma_metrics.csv` | 17 | 4 days (28 Nov – 1 Dec) for GUL-014, DHN-003, MDP-007; 1 day (1 Dec) for the other 5 |
| `samples/citizen_reports.csv` | 5 | Mix of BN, EN and Banglish |
| `samples/work_orders.csv` | 4 | WO-8831, WO-9012, WO-9100, WO-9155 |
| `samples/pressure_events.csv` | 3 | PE-4401 (GUL, ongoing), PE-4402 (MDP, high), PE-4403 (DHN, low) |
| `samples/critical_sites.csv` | 5 | Each site is about 130–250 m from its DMA centroid |
| `samples/crews.csv` | 5 | Only **CREW-N1** is available on the night of 1 Dec |
| `samples/landmark_gazetteer.csv` | 8 | `aliases` field is pipe-separated (BN, EN, Banglish) |
| `samples/dma_boundaries.geojson` | 2 polygons | GUL-014 and MDP-007 only |
| `samples/invalid_ingest.csv` | 6 | Every row must be rejected and logged |
| `samples/holdout_injection.csv` | 2 | Partial rows for an optional self-test |
| `scenarios/…` | 7 files | Replay bundles A–E |

### 2.2 The story in each DMA

Apparent loss is `inflow_kl − metered_consumption_kl`. NF is `night_flow_kl_h`.

**DMA-GUL-014 (Mohammadpur Beribadh): slow leak, then repair**

| Date | Consumption | Inflow | NF | Loss | Flag / tag |
|---|---|---|---|---|---|
| 28 Nov | 700 | 735 | 18.2 | 35 | ok |
| 29 Nov | 705 | 747 | 19.1 | 42 | ok |
| 30 Nov | 704 | 759 | 19.8 | 55 | ok |
| 1 Dec | 706 | 778 | **21.5 (+18%)** | **72** | tag: physical_leak_onset |
| 2 Dec (E) | 707 | 745 | 18.9 | 38 | normalised after the repair |

Other signals for GUL-014:
- WO-8831 (suspected_leak) has been open since 18 Nov, **13 days** as of 1 Dec, with 36 h of SLA left. It is assigned to `crew_lead_night`.
- PE-4401: medium event, 142 kPa, ongoing since 14:00Z.
- Three reports, one of which (RPT-1003) is marked as a duplicate.
- Clinic SITE-001 is about 145 m away and school SITE-002 about 240 m.
- **In Scenario C the sensor is stale since 14:32Z.** This is exactly the PDF example card ("Rank #2", "rank frozen 14:32").

**DMA-MDP-007 (Mirpur-10 Block A): heat surge, then a large leak**

| Date | Consumption | Inflow | NF | Loss | Flag / tag |
|---|---|---|---|---|---|
| 28 Nov | 510 | 520 | 15.0 | 10 | ok |
| 29 Nov | 548 | 558 | 15.2 | 10 | heat_demand_surge (consumption and inflow up, NF flat) |
| 30 Nov | 552.5 | 708 | **22.8** | **155.5** | physical_leak_onset |
| 1 Dec | 555 | 715 | 23.4 (+56%) | 160 | physical_leak_onset |
| 2 Dec (D) | 562 | 725 | 24.1 | 163 | physical_leak_onset |
| 3 Dec (D) | 598 | 765 | 24.3 (+62%) | 167 | heat_demand_surge **and** the leak is still present |

Other signals for MDP-007: PE-4402 (high, 128 kPa); WO-9012 (pressure_survey, assigned to `zone_engineer_mirpur`, whose day crew is off shift); school SITE-004. **In Scenario C the sensor is offline since 10:05Z.**

**DMA-DHN-003 (Dhanmondi Rd 27 West): billing artifact, then a report flood**

| Date | Consumption | Inflow | NF | Loss | Flag |
|---|---|---|---|---|---|
| 28 Nov | 380.2 | 390.0 | 12.4 | 9.8 | ok |
| 29 Nov | 381.0 | 391.2 | 12.3 | 10.2 | ok |
| 30 Nov | **520.8** | 391.5 | 12.5 | **−129.3** | billing_batch → this is an artifact, not a leak |
| 1 Dec | 382.5 | 392.0 | 12.4 | 9.5 | ok |
| 1 Dec 18:00 (B) | 382.0 | 391.5 | 12.4 | 9.5 | ok; metrics are **flat** during the report flood |

Scenario B sends 10 reports between 17:00 and 17:18Z, 8 of them via social. DHN's sensor stays **live** in Scenario C.

**DMA-JTR-002 (Jatrabari):** only one real day of data (1 Dec: 445 / 460 / NF 14.1 / loss 15). **Scenario A** on 2 Dec has consumption 612 against inflow 462, giving a loss of **−150**. That is a billing artifact. WO-9155 (suspected_leak) is open with a null assignee. A hospital (SITE-005) is in the DMA.

**Remaining DMAs (one day each, 1 Dec):**

| DMA | NF | Loss |
|---|---|---|
| UTT-011 | 11.2 | 7 |
| BRD-005 | 8.5 | 22 |
| MOT-012 | 7.1 | 12 |
| MDP-019 | 16.2 | 10 |

Holdout file: BRD-005 night flow rises to **14.2 (+67%)**, which is a leak. UTT-011 at 11.1 is the negative control.

**Crews on the night of 1 Dec:**
- CREW-N1: acoustic survey, base zone GUL, max 2 jobs, shift 16:00Z–02:00Z (22:00–08:00 Dhaka time).
- CREW-N2: busy.
- All day crews: off shift.

**Expected baseline ranking** (clock at 1 Dec 18:30Z, before any scenario): #1 MDP-007, #2 GUL-014, then the rest low. This matches the PDF example ("GUL-014 Rank #2"). Treat it as a sanity check, not something to force.

### 2.3 Data traps to handle in ingest

| # | Trap | How we handle it |
|---|---|---|
| T1 | `data_quality_flags` is a string in CSV but an array in the schema | Split on the pipe character and trim each token |
| T2 | `assignee_role` contains the literal text `null` | Map `"null"` and empty strings to `None` |
| T3 | Wrong `language` labels (RPT-1010 and RPT-1020 are Banglish labelled `en`; RPT-1003 is Bangla labelled `mixed`) | Detect the language from script ratio and a Banglish lexicon. Keep both the original and the detected label. |
| T4 | Reports missing lat/lon or `dma_id_hint` | Resolve in order: hint → gazetteer → point-in-polygon → `needs_review` |
| T5 | "Mirpur" on its own is ambiguous (MDP-007 or MDP-019) | Mark `needs_review` and do not guess (README rule) |
| T6 | `duplicate_of` is set on only some duplicates, and RPT-B-0003 is an **English translation** of RPT-B-0001 | Two levels: text dedup plus incident clustering (same DMA, same intent, same time window) |
| T7 | Scenario C overlay rows carry flags but no metric values | Keep the last known values and their original `ts`. Store the overlay time as `flags_applied_at`. |
| T8 | A `billing_batch` row pushes loss negative | Classify as the `billing_artifact` pattern, not a leak |
| T9 | `ground_truth_tag` | Move it to a `validation_labels` table at ingest. Roles must never read that table (a test enforces this). |
| T10 | `invalid_ingest.csv` | Reject all 6 rows and log each with a reason (see below) |
| T11 | Holdout rows are partial | Fill the missing fields with a documented rule (Step 2.4) and mark `source=holdout` |
| T12 | `jsonschema` does **not** check `format: date-time` unless told to | Use `FormatChecker()` plus the `rfc3339-validator` package |
| T13 | The `dma_metrics` schema has no pattern for `dma_id` | Check every `dma_id` against `dma_master` |
| T14 | Daily rows sit alongside intraday overlays (Scenario B at 18:00Z) | Treat an overlay as a point-in-time check that carries the same day's night flow |
| T15 | All timestamps are UTC | Store in UTC. Show **Dhaka time (UTC+6)** in the UI alongside UTC. |
| T16 | `sla_hours_remaining` is a snapshot | Assume it was measured at load time and document the assumption |
| T17 | Night flow should be below inflow ÷ 24 | Treat a violation as a soft warning flag, not a rejection |
| T18 | WO type `illegal_connection_review` | Display it as "Connection review (category only, not a finding)" |
| T19 | RPT-B-0006 reads "জলাবদ্ধতা না পানি নেই" ("not waterlogging, there's no water") | Make the intent classifier negation-aware so this maps to `no_water` |

**Expected rejections for `invalid_ingest.csv`:**

| Row | Value | Reason |
|---|---|---|
| 1 | metered −50.0 | below the schema minimum of 0 |
| 2 | `not-a-timestamp` | invalid date-time format |
| 3 | `DMA-XXX-999` | not in dma_master |
| 4 | `unknown_flag` | not in the flags enum |
| 5 | `abc` | not a number |
| 6 | empty `dma_id` | required field missing |

### 2.4 The demo clock (`AS_OF`)

All ages are computed from a **simulated clock**, never the wall clock. This covers work-order age, feed delay, SLA and report recency.

- Default: `AS_OF = 2025-12-01T18:30:00Z`, which is 00:30 Dhaka time.
- Replaying a scenario moves the clock forward to that scenario's time (§6.4). The clock never moves backward. **Reset** sets it back to the default.
- Example values at the default clock: WO-8831 has been open 13.4 days; GUL's pressure feed delay is AS_OF − 14:32Z.

---

## 3. Stack and repo layout

### 3.1 Stack

| Layer | Choice |
|---|---|
| API | Python 3.11, FastAPI, Uvicorn, Pydantic v2 |
| Storage | SQLite (file in a Docker volume) through SQLAlchemy |
| Validation | `jsonschema` (Draft 2020-12) with `FormatChecker` against the **provided** schema files, plus `rfc3339-validator` |
| ML / statistics / NLP | numpy, pandas, scikit-learn (IsolationForest, TF-IDF + LogisticRegression, HistGradientBoosting), scipy (`linear_sum_assignment`), rapidfuzz |
| Frontend | React, Vite, TypeScript, TanStack Query, react-leaflet, Recharts; served by nginx |
| Observability | `prometheus-client` / `prometheus-fastapi-instrumentator`, structlog JSON logs, Prometheus, Grafana (provisioned) |
| Load test | k6 (`grafana/k6` image) |
| Deploy | `docker compose up --build`. The API seeds itself on first start. |

**Ports:**

| Service | URL |
|---|---|
| API | `http://localhost:8000` |
| UI | `http://localhost:8080` (proxies `/api` to the API) |
| Prometheus | `http://localhost:9090` |
| Grafana | `http://localhost:3000` |

### 3.2 Repo layout

```
g:\Hackathon\
├─ PLAN.md                         (this file)
├─ README.md                       setup, one command, health check, scenarios
├─ docker-compose.yml              api, web, prometheus, grafana, k6 (profile: loadtest)
├─ .env.example                    every setting; no secrets in code
├─ .gitignore  .gitattributes      (* text=auto eol=lf — Windows host, Linux containers)
├─ Data_Pack/Data_Pack/            provided data, mounted read-only at /data
├─ backend/
│  ├─ Dockerfile  requirements.txt
│  ├─ app/
│  │  ├─ main.py                   FastAPI app, routers, startup seeding
│  │  ├─ config.py                 DATA_DIR, DB_PATH, AS_OF, ADMIN_TOKEN, SEED_ON_START, FAULTS
│  │  ├─ clock.py                  simulated AS_OF clock
│  │  ├─ db.py  models.py
│  │  ├─ ingest/    loaders.py normalize.py validate.py scenarios.py
│  │  ├─ datagen/   generate_history.py  intent_seed.csv
│  │  ├─ roles/     base.py temporal.py hydraulic.py reports_nlp.py impact.py
│  │  ├─ fusion/    policy.py confidence.py
│  │  ├─ ranking/   learned.py fallback.py crew_optimizer.py
│  │  ├─ explain/   templates_en.py templates_bn.py
│  │  ├─ cases/     state_machine.py service.py audit.py
│  │  ├─ api/       health.py queue.py dma.py ingest.py scenarios.py cases.py admin.py
│  │  ├─ obs/       logging.py metrics.py redact.py
│  │  └─ cli.py
│  └─ tests/        test_ingest.py test_roles.py test_fusion.py test_scenarios.py test_safety.py
├─ frontend/
│  └─ src/  pages/{Queue,MapView,Cases,Ingest,Admin}.tsx  components/  api/  mocks/queue.json
├─ ops/
│  ├─ prometheus.yml
│  ├─ fixtures/sensor_recovery.json     (generated; used to show feed recovery)
│  └─ grafana/provisioning/{datasources,dashboards}/  nrw-dashboard.json
├─ loadtest/   queue.js  ingest.js  results/  RESULTS.md
└─ docs/       ARCHITECTURE.md DATA_NOTE.md RESPONSIBLE_DESIGN.md VALIDATION.md DEMO_SCRIPT.md img/
```

---

## 4. System workflow (end to end)

```mermaid
flowchart LR
  subgraph SRC["Sources"]
    DP["Data_Pack samples"]
    SC["Scenario bundles A-E"]
    BAD["invalid_ingest.csv"]
  end
  DP --> ING
  SC --> ING
  BAD --> ING
  ING["Ingest: parse, normalize, validate"] -->|rejected| REJ[("ingest_rejections + JSON log")]
  ING -->|accepted, with provenance| DB[("SQLite: metrics, reports, WOs, pressure, sensors, crews, sites")]
  ING -->|ground_truth_tag| VL[("validation_labels - offline only")]
  DB --> R1["R1 Temporal / NRW anomaly"]
  DB --> R2["R2 Hydraulic / stress"]
  DB --> R3["R3 Citizen reports NLP"]
  DB --> R4["R4 Impact + crew constraints"]
  R1 --> FU["Fusion policy layer"]
  R2 --> FU
  R3 --> FU
  R4 --> FU
  FU --> RK{"Learned ranker healthy?"}
  RK -->|yes| LR["Learned ranker"]
  RK -->|no| FB["Fallback MCDA ranker + manual review"]
  LR --> CO["Crew optimizer"]
  FB --> CO
  CO --> EX["Explainer EN + BN, bound to evidence IDs"]
  EX --> SNAP[("Queue snapshot cache")]
  SNAP --> API["FastAPI"]
  API --> UI["Operator UI"]
  UI -->|"assign / ack / escalate / close"| CASES[("Cases + append-only audit")]
  CASES --> API
  API --> MET["/metrics + JSON logs"]
  MET --> PROM["Prometheus"] --> GRAF["Grafana"]
```

**Key design choice:** `GET /api/queue` only reads the latest **snapshot**. The fusion pipeline rebuilds the snapshot after every ingest (debounced) or when asked. This keeps the queue fast under load, and it lets the UI keep serving the last snapshot if a model or the database fails.

---

## 5. Build workflow, step by step

### Phase 0 — Preparation before the event (do only what the event rules allow)

- [x] **0.1 Check tools.** Docker Desktop is running, plus Python 3.11, Node 20+ and git.
  - Verified: Docker 27.4.0 (8 CPUs, ~5.7 GiB), Compose v2.31, Node 26.4, npm 11.17, git 2.53.
  - ⚠ The `python` on PATH is MSYS2's build, which has **no pip**. Use the project venv instead: `.venv\Scripts\python.exe`, built from `C:\Users\user\AppData\Local\Programs\Python\Python311` (3.11.0).
  - Docker Desktop must be started manually after a reboot.
- [x] **0.2 Pull pinned images ahead of time:**
  `docker pull python:3.11-slim node:20-alpine nginx:1.27-alpine prom/prometheus:v2.55.1 grafana/grafana:11.3.1 grafana/k6:0.55.0`
- [x] **0.3 Cache dependencies.**
  - `backend/requirements.txt` and `requirements-dev.txt` are pinned and installed in `.venv`.
  - Linux wheels are in `wheels/` (49 files, 99 MB), downloaded inside `python:3.11-slim`.
  - The npm cache gets warmed in Step 1.5, when `frontend/package.json` exists.
- [ ] **0.4 Agree owners** for Tracks A, B and C (§10). Read Sections 2, 6 and 7 together. *(Team task.)*

**Done when:** `docker run --rm hello-world` works and all the images are present locally. ✅ Verified 2026-12-04: hello-world OK, 6 images present, all 18 Python libs import, CPU training of every model type takes 1.8 s, and trap T12 is confirmed (without `FormatChecker`, `not-a-timestamp` passes with 0 errors).

---

### Phase 1 — Scaffold and contract (T+0:00 → 0:30)

- [x] **1.1 Repo init.**
  - **Do:** `git init`; add `.gitignore`, `.gitattributes` (LF line endings), `.env.example`, and the folder layout from §3.2.
  - **Files:** repo root.
- [x] **1.2 Compose skeleton.**
  - **Do:** define services `api`, `web`, `prometheus`, `grafana`, and `k6` under profile `loadtest`. Mount `./Data_Pack/Data_Pack` read-only at `/data`. Add a named volume for SQLite and model files. Add healthchecks.
  - **Files:** `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `ops/prometheus.yml`.
- [x] **1.3 API shell.**
  - **Do:** FastAPI app with `/healthz`, `/readyz` and `/metrics`. Settings come from environment variables: `DATA_DIR`, `DB_PATH`, `AS_OF`, `ADMIN_TOKEN`, `SEED_ON_START`, `FAULTS`.
  - **Files:** `backend/app/main.py`, `config.py`, `api/health.py`.
- [x] **1.4 Database models.** Create these tables:
  - `dma` (includes geometry and a `geometry_generated` flag)
  - `dma_metrics`: primary key (dma_id, ts); flags stored as JSON; `source` is one of original, generated, scenario_a…e, holdout; plus `flags_applied_at` and `ingest_batch_id`
  - `citizen_reports`: adds `detected_language`, `resolved_dma_id`, `resolution_method`, `needs_review`, `intent`, `dedup_of`, `cluster_id`
  - `work_orders`, `pressure_events`, `sensors` (sensor_id, dma_id, feed_status, last_live_at), `critical_sites`, `crews`, `landmarks`
  - `validation_labels`: roles never read this table
  - `ingest_batches`, `ingest_rejections`
  - `cases`, `case_audit` (append-only)
  - `snapshots`, `events`
  - **Files:** `backend/app/models.py`, `db.py`.
- [x] **1.5 Freeze the queue-item contract.**
  - **Do:** copy §7.2 into `frontend/src/mocks/queue.json` so the UI can be built against mock data straight away.
  - **Files:** `frontend/src/mocks/queue.json`, `backend/app/contracts.py` (Pydantic models), `backend/app/api/queue.py`.

**Done when:** `docker compose up --build` starts all services, `curl localhost:8000/healthz` returns `{"status":"ok"}`, and the UI shell at `:8080` shows the mock queue.
**Milestone M1.** ✅ Verified 2026-12-04:
- All 4 services up (api and web healthy). `/healthz` works on :8000 and through the :8080 proxy. `/readyz` is 200 (database OK, 10 schemas found).
- Prometheus scrapes the API (`up` = 1), and Grafana's datasource health is OK.
- The UI bundle serves the labelled mock queue, and the SPA fallback works.
- 23 local tests pass. In the container 16 pass and the 7 mock tests skip, because the frontend isn't in that image.
- TypeScript typecheck and Vite build pass.

**How the build differs from the plan text** (decided during Phase 1):
- Scenario C flag-only overlays go in their own table, `dma_flag_overlays`, rather than a `flags_applied_at` column. This keeps original metric rows untouched.
- `policy_version` and `ranker` sit at the top level of the queue response, not on each item. Every response also carries an `X-Policy-Version` header.
- The contract enforces two guardrails itself: the confidence band must match its value, and **high** confidence is rejected while any role is degraded or down.
- Metrics come from a small custom middleware on a dedicated Prometheus registry. `prometheus-fastapi-instrumentator` was dropped because it double-registers metrics in tests.
- Until the first real snapshot exists, the UI shows the mock queue under a "MOCK DATA" banner. That fallback is removed in Phase 4.

---

### Phase 2 — Ingest and data (T+0:30 → 2:15)

- [x] **2.1 Loaders and normalisers.**
  - **Do:** read every CSV with all columns as strings. Then:
    - trim values; map `""` and `"null"` to `None` (T2)
    - split flags on the pipe character (T1)
    - convert Bangla digits to ASCII
    - coerce numbers, recording the error instead of failing
    - parse timestamps as UTC
  - Load all 8 baseline files in `samples/`, plus the GeoJSON.
  - **Files:** `ingest/loaders.py`, `ingest/normalize.py`.
- [x] **2.2 Validator.**
  - **Do:** validate each row against `/data/schemas/*.schema.json` using `Draft202012Validator(schema, format_checker=FormatChecker())` (T12). Then run:
    - referential checks: `dma_id` exists in dma_master; for WO updates, `wo_id` exists (T13)
    - semantic checks: the night-flow invariant gives a warning only (T17)
  - Write each rejected row to `ingest_rejections` and to a JSON log line with file, row, field and reason. Accepted rows are upserted by natural key with provenance.
  - Move `ground_truth_tag` into `validation_labels` (T9).
  - **Files:** `ingest/validate.py`.
- [x] **2.3 Three ways to ingest.**
  - **CLI:**
    - `python -m app.cli ingest samples`
    - `python -m app.cli ingest invalid`
    - `python -m app.cli ingest file <kind> <path>`
    - `python -m app.cli scenario <a-e>`
    - `python -m app.cli reset`
  - **API:** `POST /api/ingest/{kind}` (multipart upload), `GET /api/ingest/batches`, `GET /api/ingest/rejections`.
  - **UI:** replay buttons (Phase 6).
  - **Startup:** if `SEED_ON_START=true` and the database is empty, the API loads samples → generates history → trains models → runs fusion once.
  - **Files:** `cli.py`, `api/ingest.py`.
- [x] **2.4 History generator.** See the specification below.
  - **Files:** `datagen/generate_history.py`. (`intent_seed.csv` moves to Step 3.3, next to the R3 model that uses it.)
- [x] **2.5 Scenario replay engine.**
  - **Do:** one manifest per scenario (§6.4). Replays are idempotent, so they can be re-run safely. `POST /api/admin/reset` reloads the baseline. B and C can be combined on the same baseline.
  - Scenario C: apply sensor status and `last_live_at`, plus flag-only overlays (T7).
  - Scenario E: merge the WO update by `wo_id`, keep `assignee_role`, and write an audit entry.
  - **Files:** `ingest/scenarios.py`, `api/scenarios.py`.
- [x] **2.6 Ingest tests.** See §8.1.
  - **Files:** `tests/test_ingest.py`, `tests/test_scenarios_ingest.py`.

**History generator specification** (seeded, `source=generated`, `generator_version=gen-1.0`, seed `2026`):

- **Never overwrite real rows.** Only generate dates that have no original row for that DMA.
- **Window:** 24 Oct – 27 Nov for GUL, DHN and MDP, anchored on their clean 28 Nov values. 24 Oct – 30 Nov for the other 5 DMAs, anchored on their 1 Dec values. Every DMA ends up with 35 or more days, enough for a 28-day baseline.
- **Model:**
  - `consumption = anchor × weekday_factor × (1 + N(0, 1.5%))`. Weekday factor: Friday +3%, Saturday +2% (Bangladesh weekend; this is an assumption).
  - `inflow = consumption + anchor_loss × (1 + N(0, 8%))`
  - `NF = anchor_NF × (1 + N(0, 2%))`
  - Enforce `NF < inflow / 24`.
- **Labelled events** (labels go into `validation_labels` for training and evaluation only):
  - Billing batch on 31 Oct for every DMA: consumption +30–40%, inflow flat.
  - Heat surge on 10–11 Nov in MDP-007 and MDP-019: consumption and inflow +7%, NF flat.
  - Leak in UTT-011 from 5 Nov, repaired 12 Nov: NF +25%, loss +60 kL/day, ramping up.
  - Leak in MOT-012 from 18 Nov (3-day ramp), repaired 22 Nov.
  - About 3% of days randomly flagged `estimated` or `stale`.
- **Holdout fill rule** (documented in DATA_NOTE):
  - `metered_consumption_kl` = the previous day's value.
  - `inflow_kl` = previous inflow + (ΔNF × 24).
  - Flags = `estimated`, `source=holdout`.
  - Result: BRD-005 2 Dec → 378 / 536.8 / 14.2. UTT-011 → 398 / 402.6 / 11.1.
- **Geometry (optional):** approximate squares around the 6 missing centroids, flagged `geometry_generated=true` and shown as "approximate" in the UI.
- **Intent seed:** about 120 hand-written BN, EN and Banglish lines labelled with intents, marked generated in the data note.

**Done when:**
- `ingest invalid` rejects **6 of 6** rows (0 accepted) and logs 6 lines with the reasons from §2.3.
- Baseline row counts match the files.
- Generated rows are labelled.
- Replaying any scenario twice leaves the database unchanged after the first run.

**Milestone M2.** ✅ Verified 2026-12-04. Details are in [PROGRESS.md](PROGRESS.md).

---

### Phase 3 — Intelligence roles (T+0:30 → 3:00, Track B)

Every role implements the same interface. This makes the roles easy to point to in the architecture and in the demo.

```python
class RoleOutput(TypedDict):
    role: str              # "temporal" | "hydraulic" | "reports" | "impact"
    dma_id: str
    score: float           # 0..1 contribution to risk
    confidence: float      # 0..1, the role's own confidence
    status: str            # "ok" | "degraded" | "down"
    patterns: list[str]    # e.g. ["physical_loss"]
    hypotheses: dict       # e.g. {"physical_loss": .72, "billing_artifact": .08, ...}
    evidence: list[dict]   # {id, type, text, value, baseline, source, observed_at}
    data_as_of: str | None
    version: str           # e.g. "temporal-1.0"
```

Every role runs inside a wrapper that applies a timeout, catches exceptions and honours the fault flag. If anything fails, the wrapper returns `status="down"`.

- [x] **3.1 R1 Temporal / NRW anomaly** (`roles/temporal.py`)
  - **Baseline:** rolling 28-day median and MAD of NF, loss, consumption and inflow, excluding days flagged as artifacts.
  - **Features:** `nf_ratio`, `loss_delta` (in MAD units), `cons_ratio`, `inflow_ratio`.
  - **CUSUM** on NF ratio to find drift and the onset date. Used for the evidence text and for detection delay.
  - **IsolationForest** on the 4 features gives an anomaly score.
  - **Pattern classifier** (rules generate candidates; a LogisticRegression trained on the generated labels supplies the `hypotheses` probabilities):

    | Pattern | Rule |
    |---|---|
    | `billing_artifact` | `cons_ratio > 1.15` and inflow within ±3% and loss < 0; **or** the `billing_batch` flag is set |
    | `demand_surge` | `cons_ratio > 1.05` and `inflow_ratio > 1.05` and NF within ±5% and loss steady |
    | `physical_loss` | `nf_ratio > 1.10` and `loss_delta > 3 MAD`, or a CUSUM alarm |
    | `multi_cause` | `physical_loss` and `cons_ratio > 1.05` at the same time |

  - **Done when:**
    - GUL is classed `physical_loss` with onset around 30 Nov – 1 Dec.
    - MDP is `demand_surge` on 29 Nov and `physical_loss` from 30 Nov.
    - DHN on 30 Nov is `billing_artifact`.
    - JTR in Scenario A is `billing_artifact` **even when the flag is removed**.
    - BRD (holdout) is flagged; UTT is not.

- [x] **3.2 R2 Hydraulic / stress** (`roles/hydraulic.py`)
  - **Inputs:**
    - pressure events: severity weighted low 0.3, medium 0.6, high 1.0, with a recency decay
    - `pressure_kpa` compared with the DMA's typical value (fallback: the network median, documented)
    - NF ÷ (inflow ÷ 24)
    - WO age in days and SLA urgency = `clip(1 − sla_hours/120)`
    - whether a suspected_leak WO is open
  - **Hybrid scoring:** hand-set rule weights, blended with LogisticRegression weights learned on the generated history.
  - **Freshness:**
    - Feed `stale`: inputs are **frozen at `last_live_at`**; confidence decays with feed age; status is `degraded`.
    - Feed `offline`: status is `down` **for that DMA only**.
  - **Done when:** under Scenario C, GUL's R2 is degraded and frozen at 14:32Z, MDP's R2 is down, and DHN is unaffected.

- [x] **3.3 R3 Citizen reports NLP** (`roles/reports_nlp.py`)
  1. **Normalise:** Unicode NFC; Bangla digits to ASCII; lowercase Latin text; Banglish lexicon (`pani` = water, `kom` = low, `nai`/`nei` = none, `chap` = pressure, `ashe na` = doesn't come, `futa` = burst, `moyla` = dirty, `raat` = night).
  2. **Detect language** from the ratio of Bangla script characters plus lexicon hits, giving `bn`, `en` or `mixed`. Keep the original label alongside (T3).
  3. **Resolve location:** `dma_id_hint` → gazetteer (rapidfuzz fuzzy match on aliases, applied to both the `landmark` field and the text) → point-in-polygon on lat/lon → otherwise `needs_review`. Any ambiguous match is also `needs_review` (T5).
  4. **Classify intent:** TF-IDF on **character n-grams (2–5)**, which works across scripts, plus LogisticRegression trained on `intent_seed.csv`. Classes: `no_water`, `low_pressure`, `visible_leak`, `dirty_water`, `waterlogging`, `other`. Include a negation rule (T19).
  5. **Dedup:** honour `duplicate_of`, **or** treat two reports as duplicates when char-n-gram cosine ≥ 0.8 and they arrive within 30 minutes in the same DMA.
  6. **Incident clustering:** same resolved DMA, same or compatible intent, and arrival within a 2-hour window. This catches the cross-language duplicates.
  7. **Credibility and viral discount:**
     - Channel weights: call_center 1.0, ward_booth 1.0, app 0.9, social 0.5.
     - Duplicates contribute with diminishing weight.
     - `effective = Σ unique-report weights`; `score = 1 − exp(−effective / 3)`.
     - Confidence is lower when only one channel reports, or when the incident is social-only.
  - **Done when:**
    - Scenario B gives: 10 raw reports → 4 explicit duplicates plus at least 1 similarity duplicate → **at most 6 unique → 1 incident** in DHN-003.
    - The 3 reports without a hint are resolved through the gazetteer.
    - The channel mix (8 of 10 social) appears in the evidence.
    - A test report reading only "Mirpur" ends up `needs_review`.
    - The language labels of RPT-1010, RPT-1020 and RPT-1003 are corrected.

- [x] **3.4 R4 Impact + crew constraints** (`roles/impact.py`, `ranking/crew_optimizer.py`)
  - **Impact:**
    - critical sites within **400 m** (haversine distance from the DMA centroid or the report-cluster point), weighted hospital 1.0, clinic 0.8, school 0.6
    - normalised population
    - SLA urgency
    - **suspected-loss band** in kL/day = `loss − baseline_loss ± 1.5 × MAD`; set to 0 for artifacts; exclude the demand share in multi-cause cases
  - **Crew optimizer:**
    - Map each next step to a crew type (§7.5).
    - Keep only crews that are on shift and available at `AS_OF`. Assume shifts repeat daily (documented); `crews.csv` status applies to the shift listed in the file.
    - Capacity = `max_jobs_per_shift`.
    - Cost = −priority + distance penalty (base-zone centroid to DMA centroid, in km).
    - Solve with `scipy.optimize.linear_sum_assignment` on a matrix expanded per job slot.
    - Output either "Recommended for CREW-N1 tonight" or "Queued — no suitable crew on shift".
  - **Done when:**
    - On the night of 1 Dec, CREW-N1 is recommended for the top 2 eligible items.
    - DHN under Scenario B gets "control-room call-back verification" and no field crew.
    - JTR under Scenario A gets NRW analyst data review and no crew.

**Milestone M3:** all 4 roles produce output for all 8 DMAs.

> **Verified 2026-12-04** (32 tests in `tests/test_roles.py`; local and Docker). Differences from the plan:
> - `multi_cause` needs `cons_ratio > 1.10`, not 1.05: MDP's 1 Dec consumption sits +7.7% after the heat days and that row is tagged leak-only (PROGRESS D14).
> - R2 compares `pressure_kpa` with a nominal 150 kPa network reference (no per-DMA typical pressure in the pack, D15).
> - R3 strips place names before intent classification and calls a prediction below 0.30 `other`.
> - Scenario B gives 6 unique reports through the 4 explicit duplicates; no text-similarity duplicate reaches cosine 0.8, so incident clustering (not similarity dedup) catches the cross-language report. Still 1 incident.
> - `GET /api/roles` (read-only) and CLI `train` / `roles` added for validation and the demo.

---

### Phase 4 — Fusion, ranking, explanation (T+3:00 → 4:15, Track B)

- [x] **4.1 Fusion policy** (`fusion/policy.py`, `fusion/confidence.py`)
  - **Do:** implement rules **F1–F10** (§7.3) and the confidence formula (§7.4).
  - Every decision records the rule IDs that fired, so they appear in the UI and in the logs.
  - The policy version (`fusion-1.0.0`) is returned in every API response.
- [x] **4.2 Rankers** (`ranking/learned.py`, `ranking/fallback.py`)
  - **Learned:** `HistGradientBoostingClassifier`, trained on DMA-day feature rows from the generated history. Features are the role scores, role confidences and impact features. Label: an actionable physical loss exists.
  - Priority = `100 × P(actionable) × impact multiplier`.
  - **Evaluate on the real tagged rows and the holdout only; never train on them.**
  - **Fallback:** the MCDA formula in §7.4.
  - The fallback is used automatically on any error, on timeout, or when `FAULTS=ranker`. The response then carries `ranker: "fallback-mcda-1.0"` and every item gets `review_required=true`.
- [x] **4.3 Explainer** (`explain/templates_en.py`, `explain/templates_bn.py`)
  - **Do:** fill templates **only** from fields in the role outputs and fusion results. Every number cites an evidence ID. There is no free-text generation.
  - Produce the card in §7.6 plus Bangla and Banglish alerts. Use Bangla digits in the Bangla alert.
- [x] **4.4 Recompute pipeline**
  - Ingest triggers a debounced recompute.
  - Order: roles → fusion → ranker → crew optimizer → explainer → write snapshot → log `fusion_run` (duration, rule IDs per DMA) → update metrics.
  - `POST /api/recompute` forces a run.

**Done when:** the scenario tests for A–E (§8.2) pass, the queue JSON matches §7.2, and the GUL-014 card reads like the PDF example.
**Milestone M4 (must be reached): Scenarios B and C replay correctly end to end.** If it is not reached by T+4:30, apply the cut list (§11) at once.

> **Verified 2026-12-04: M4 reached** (29 tests in `tests/test_fusion.py`; B + C replayed through the deployed stack). Differences from the plan:
> - Files: confidence lives in `fusion/policy.py`, the MCDA fallback is `policy.mcda_priority`, and the learned ranker is `ranking/learned.py`.
> - Learned priority = `100 · evidence · impact · (0.15 + 0.85·P)` instead of `100 · P · impact`, because P saturates near 1 for every clear leak on this small history (PROGRESS D24).
> - The ranker's training co-signals (pressure, WO, reports, missing roles) are simulated on the generated days with a fixed seed (D22).
> - Agreement ignores silent roles and score spread up to 0.3 (D21). Stale data quality is 0.7, estimated 0.85, and the stale R2 confidence floor is 0.3 (D25).
> - `check_feed` uses an acoustic crew, as in the §7.5 table.
> - The scenario numbers are computed against the 28-day median, so D reads +15% / +60% / +157 kL (plan: +17% / +62%, computed against 28 Nov).

---

### Phase 5 — Case workflow (T+2:15 → 4:15, Track A)

- [x] **5.1 State machine and guards** (`cases/state_machine.py`); see §6.3.
  - Transitions are role-checked. Coordinator: assign, close. Crew lead: acknowledge, start, resolve. Analyst: false-positive, close. Escalation is open to every role.
  - Notes and reasons are required for escalation, false positives and overrides.
- [x] **5.2 Auto-open cases** in status `new` **with no owner** when an item is above the priority threshold or has an open WO. Link the WO and reports. **Opening a case is not dispatching a crew.**
- [x] **5.3 Transition endpoint and audit.**
  - `POST /api/cases/{id}/transition`.
  - Every change appends to `case_audit`: who, role, time (UTC), from → to, note, snapshot ID, policy version, and an override flag.
  - Assigning an item with `review_required=true` needs an explicit confirmation (`override_reason`).
- [x] **5.4 WO sync (Scenario E).**
  - A work-order update merges by `wo_id` and keeps the owner and `assignee_role`.
  - Audit records the status change, `closed_at`, `resolution_code` and notes, with actor `system:wo_sync`.
  - The linked case moves to `closed`; the transition is audited and shows its source.
- [x] **5.5 Analyst false positive.** Reason codes: `billing_artifact`, `demand_surge`, `report_noise`, `sensor_fault`, `other`. These are stored as feedback and counted in VALIDATION.md.
- [x] **5.6 Audit export:** `GET /api/audit/export?format=csv` or `format=json`.

**Done when:** the GUL-014 case shows owner = Coordinator, sent to CREW-N1 (`crew_lead_night`), next step = acoustic survey, status = acknowledged; the audit lists every transition; the export downloads. ✅ Verified 2026-12-04: live through :8080 (assign → acknowledge, audit of 3 rows, CSV export with attachment header), then C and E closed the case via `system:wo_sync`. Then a full live run in real Chrome (`e2e/phase5_cases.mjs`, 92/92). Deviations: WO closure closes the case from any open status (D29); escalated cases can be reassigned; priority threshold ≥ 30, with a repair-aware reopen rule (D28). Details in [PROGRESS.md](PROGRESS.md).

---

### Phase 6 — Operator UI (T+0:30 → 5:15, Track C)

- [x] **6.1 App shell and system bar.**
  - Clock in Dhaka time and UTC; global ingest status (`ok`, `degraded`, `down`).
  - Health pill for each role (R1–R4), ranker mode, policy version.
  - **Role switcher:** Coordinator, Crew lead or NRW analyst. It sets `X-Actor` and `X-Actor-Role`; this is a documented demo simplification with no real authentication.
- [x] **6.2 Ranked queue.**
  - Columns: rank, DMA, pattern chips, a **stacked factor bar** (R1/R2/R3 contributions × impact), confidence badge, `REVIEW REQUIRED` badge, data age with a stale clock icon, crew recommendation, case status.
- [x] **6.3 Evidence drawer.** Includes:
  - the §7.6 card
  - NF and loss sparklines with the baseline band
  - evidence list with IDs and source timestamps
  - **Disagreements**, **Alternatives considered** (hypothesis probabilities), **Humans decide**, **Caveats**
  - the rule IDs that fired
  - an EN / বাংলা / Banglish toggle for the alert
- [x] **6.4 Map** (react-leaflet).
  - DMA polygons (generated ones are dashed and labelled "approximate"), coloured by fused priority.
  - Critical sites with 400 m circles; report clusters; markers for unresolved reports.
  - If tiles fail to load (no internet), show the polygons only.
- [x] **6.5 Cases.**
  - Case list, case detail with owner, assignee, next step and status.
  - Action buttons for the current role; audit timeline; export button.
- [x] **6.6 Ingest and scenario panel.**
  - Replay buttons for A–E, **Reset to baseline**, file upload, last batches, and the rejections table.
- [x] **6.7 Admin and faults panel** (needs the admin token).
  - Switch any role down or up, switch the ranker down, and (stretch) switch the database to read-only.
- [x] **6.8 Degraded-state styling and wording.**
  - Stale rows are greyed or hatched, and "High" is never shown on stale data.
  - Assigning an item that needs review opens a confirmation dialog: "Low confidence — human review required. The system will not dispatch automatically."
  - All wording follows §13.

**Done when:** every mandatory UI item is visible without dev tools, and it reads clearly at 1366×768 (projector resolution).

> **Verified 2026-12-04:** every item driven by clicks in real Chrome at 1366×768 against the live stack: `e2e/phase6_ui.mjs` 157/157, `phase6_admin_token.mjs` 14/14, `phase6_map_f9.mjs` 7/7, Phase 5 regression 92/92, 0 unexpected console errors. The 6.7 database read-only switch (stretch, plan 7.6) was shown as "not built" then; it was built and verified in Phase 7.

---

### Phase 7 — Resilience and observability (T+4:15 → 5:15, Track A)

- [x] **7.1 Fault injection.**
  - The `FAULTS` environment variable (e.g. `hydraulic,ranker`) and `POST /api/admin/faults` both work.
  - Role wrappers apply a timeout and a simple circuit breaker.
- [x] **7.2 Fallback behaviour** as listed in §6.5.
- [x] **7.3 Structured logs** (structlog JSON). Events: `ingest_batch`, `ingest_reject`, `fusion_run`, `fusion_decision` (with rule IDs), `role_down`, `ranker_fallback`, `case_transition`, `wo_sync`.
  - **PII redaction:**
    - never log full report text; log `report_id` and intent instead
    - mask phone numbers (`01[3-9]\d{8}`, `+880…`) and email addresses
    - round lat/lon to 3 decimal places
- [x] **7.4 Prometheus metrics:**
  - `http_request_duration_seconds`, `http_requests_total{status}`
  - `nrw_ingest_rows_total{kind,result}`, `nrw_ingest_rejections_total{kind,reason}`
  - `nrw_fusion_runs_total`, `nrw_fusion_duration_seconds`
  - `nrw_role_up{role}`, `nrw_role_errors_total{role}`, `nrw_ranker_fallback{}`
  - `nrw_review_required_items`
  - `nrw_dma_data_age_seconds{dma_id,source}`
  - `nrw_case_transitions_total{from,to}`
  - `nrw_snapshot_age_seconds`
- [x] **7.5 Grafana provisioning** (datasource and dashboard JSON). Panels:
  - request rate and p50/p95 latency
  - error rate
  - ingest accepted vs rejected
  - role health
  - data age per DMA
  - review-required count
  - case transitions
  - fusion duration
- [x] **7.6 (Stretch) Database fault.** If the database fails, serve the last snapshot from memory or a JSON file, show a "read-only, cached at HH:MM" banner, and disable case actions.

**Done when:** switching the hydraulic role off changes the queue within one refresh and the UI shows the gap; the Grafana dashboard shows live data.
**Milestone M5.**

> **Verified 2026-12-04:** `e2e/phase7_resilience.mjs` 105/105 in real Chrome against the live stack (0 console errors):
> - hydraulic off changes the queue at once (F7, "R2 unavailable" in every row);
> - `hydraulic:error` opens the breaker after 3 failures, and it closes by itself about 30 s after the fault is cleared;
> - ranker and impact timeouts give F10 and an impact fallback;
> - database fault: read-only banner, cached queue and case, actions and uploads disabled, 503 on writes, recovery;
> - `FAULTS=db` at startup serves the snapshot file;
> - all 8 plan log events present, plus breaker and DB events; no phone, e-mail, report text or 4+-decimal coordinate in the logs;
> - all 15 Grafana panels return data, and the Database stat shows READ-ONLY during the fault.
>
> Case-transition labels are `from_status`/`to_status` (`from` is reserved in Python). Backend 151 tests (12 in `test_resilience.py`).

---

### Phase 8 — Load test and clean deploy (T+5:15 → 6:00)

- [x] **8.1 k6 script** (`loadtest/queue.js`).
  - Mix: 80% `GET /api/queue`, 20% `GET /api/dma/{random id}`.
  - Stages: ramp to 10 virtual users over 30 s, to **50** over 60 s, then down to 0 over 30 s.
  - Thresholds: `http_req_failed < 1%`, `p(95) < 300 ms`.
  - Optional `ingest.js`: 5 virtual users POSTing small metric batches. *(Not built: read paths only; see RESULTS.md "Limits".)*
- [x] **8.2 Run and record.**
  - Command: `docker compose --profile loadtest run --rm k6 run /scripts/queue.js --summary-export=/results/queue-summary.json`
  - Run it twice: once on the baseline and once with **Scenario C applied** (degraded mode).
  - `loadtest/RESULTS.md` records: machine CPU and RAM, VUs, duration, total requests, RPS, p50/p90/p95/p99/max, error %. Add a screenshot of the Grafana latency panel taken during the run.
- [x] **8.3 Clean-machine deploy check.** Clone into a new folder, run `docker compose down -v`, then `docker compose up --build`. Follow **only** the README and fix whatever breaks.

**Done when:** RESULTS.md contains real numbers and the README steps work exactly as written.
**Milestone M6.**

---

### Phase 9 — Docs and rehearsal (T+6:00 → 7:00)

- [x] **9.1 `README.md`:**
  - prerequisites and the one-command start
  - ports
  - how the Data_Pack is mounted and loaded (automatically at start, or via CLI)
  - how to confirm health (`/healthz`, `/readyz`, Grafana)
  - how to replay scenarios via CLI, API or UI
  - how to run the tests and the load test
- [x] **9.2 `docs/ARCHITECTURE.md`:** the diagrams from §4 and §6 (exported to PNG under `docs/img/`), role descriptions, fusion rules, data flow and the API list.
- [x] **9.3 `docs/DATA_NOTE.md` (required):**
  - which data is original, generated or scenario
  - the generator method, seed and parameters, and the injected events
  - the holdout fill rule and approximate geometry
  - assumptions (shift recurrence, SLA snapshot, weekday factors)
  - limitations
- [x] **9.4 `docs/RESPONSIBLE_DESIGN.md`:**
  - human review boundaries and the no-auto-dispatch rule
  - no theft or fraud verdicts, no billing or valve actions
  - safe wording
  - PII handling
  - known false positives (billing batch, demand surge, report floods)
  - limitations of synthetic data
- [x] **9.5 `docs/VALIDATION.md`:** role metrics and the **ablation table** (§8.3).
- [x] **9.6 `docs/DEMO_SCRIPT.md`:** copy §9 and add exact click paths. *(Every click path driven and checked in Chrome by `e2e/demo_rehearsal.mjs`.)*
- [ ] **9.7 Rehearse** demo B, demo C and **B+C together**, twice each, at no more than 5 minutes per demo. Tag `v1.0` and freeze. *(Click paths rehearsed twice each by `RUNS=2 npm run demo`: 143/143, 0 console errors, 17–30 s of clicking per demo; the talk track in DEMO_SCRIPT.md is budgeted at 4:40 (B) and 4:15 (C). Still for the team: a spoken, timed run-through and the `v1.0` tag.)*

**Done when:** every box in §12 is ticked.
**Milestone M7: ready to demo.**

---

## 6. Runtime workflows

### 6.1 Ingest

```mermaid
sequenceDiagram
  participant Src as CLI / API / UI replay
  participant Ing as Ingest service
  participant Val as Validator
  participant DB as SQLite
  participant Fu as Fusion pipeline
  participant Obs as Logs and metrics
  Src->>Ing: file + kind (+ scenario id)
  Ing->>Ing: read as strings, normalize flags, null text, BN digits, UTC
  Ing->>Val: row dicts
  Val->>Val: JSON schema + date-time format, refs to dma_master, semantic checks
  Val->>DB: rejected rows to ingest_rejections
  Val-->>Obs: ingest_reject (file, row, field, reason)
  Val->>DB: accepted rows upserted with provenance
  Ing->>DB: ground_truth_tag to validation_labels only
  Ing->>Fu: trigger recompute (debounced)
  Fu->>DB: new queue snapshot + fusion events
  Fu-->>Obs: fusion_run (duration, rule IDs fired)
```

### 6.2 Fusion decision for one DMA

```mermaid
flowchart TD
  S["Role outputs R1-R4 for one DMA"] --> D1{"Any role down?"}
  D1 -- yes --> F7["F7: renormalize weights, show the gap, cap confidence"]
  D1 -- no --> D2
  F7 --> D2{"Pressure feed state?"}
  D2 -- offline --> F5["F5: drop R2 for this DMA, confidence low, review"]
  D2 -- stale --> F4["F4: freeze R2 at last_live_at, max medium"]
  D2 -- live --> D3
  F5 --> D3
  F4 --> D3{"Billing artifact signature?"}
  D3 -- yes --> F3["F3: suppress loss, next step data review, no crew"]
  D3 -- no --> D4
  F3 --> D4{"Reports high while R1 and R2 flat?"}
  D4 -- yes --> F2["F2: report-driven suspicion, verify first, cap 0.5"]
  D4 -- no --> D5
  F2 --> D5{"Demand surge plus physical loss?"}
  D5 -- yes --> F6["F6: multi-cause narrative, split demand vs loss"]
  D5 -- no --> D6
  F6 --> D6{"Roles agree and data fresh?"}
  D6 -- yes --> F1["F1: agreement boost, high allowed"]
  D6 -- no --> OUT
  F1 --> OUT["Emit priority, confidence + band, review_required, next step, caveats, disagreements, alternatives"]
```

### 6.3 Case lifecycle

```mermaid
stateDiagram-v2
  [*] --> new: fusion opens case, no owner
  new --> assigned: coordinator picks crew and next step
  assigned --> acknowledged: crew lead acknowledges
  acknowledged --> in_progress: crew on site
  in_progress --> resolved: crew records resolution code
  resolved --> closed: coordinator or analyst verifies
  new --> closed: analyst marks false positive with reason
  assigned --> escalated: reason required
  acknowledged --> escalated: reason required
  in_progress --> escalated: reason required
  escalated --> assigned: coordinator reassigns
  assigned --> closed: WO closed via ingest, audited
  in_progress --> closed: WO closed via ingest, audited
  closed --> [*]
```

No transition into `assigned` happens without a human actor. The system actor may only open cases (`new`) and record WO-driven closures, and both of those are audited.

### 6.4 Scenario replays and expected results (these are the acceptance tests)

| Scenario | Files → ingest as | Clock moves to | Expected result (test assertions) |
|---|---|---|---|
| **Baseline** | samples + generated history | 1 Dec 18:30Z | MDP-007 #1, GUL-014 #2 (sanity check). DHN's 30 Nov row is classed as an artifact. All 8 DMAs have output from all 4 roles. |
| **A** billing spike | `dma_metrics_overlay.csv` → metrics (`scenario_a`) | 2 Dec 06:00Z | JTR-002 pattern is `billing_artifact` (also with the flag removed). Evidence: consumption +37.5% vs baseline, inflow +0.4%, loss −150 kL. Physical-loss score ≈ 0. Next step: NRW analyst data review, **no crew**. The spike does not raise its rank. `review_required`. |
| **B** report flood | `citizen_reports_burst.csv` → reports; `dma_metrics_overlay.csv` → metrics (`scenario_b`) | 1 Dec 18:30Z | DHN-003: 10 raw → at most 6 unique → **1 incident**; 8 of 10 social; 3 reports resolved through the gazetteer. R1 flat (NF 12.4 = baseline, loss 9.5). R2 low (feed live, no event). **F2** fires: `report_driven_suspicion`, **verify first** (control-room call-back), confidence ≤ 0.5, `review_required`. DHN ranks **below** GUL-014 and MDP-007. No acoustic or excavation dispatch is recommended. |
| **C** stale pressure | `pressure_feed_status.json` → sensors + flag-only overlay + global status | 1 Dec 18:30Z | Global banner shows "Ingest degraded". GUL-014: **F4** fires — R2 frozen at 14:32Z, caveat shows the delay, confidence **at most medium**, last-known values shown with the original `ts` (1 Dec 00:00Z), flags `stale\|estimated` applied at 18:00Z. MDP-007: **F5** fires — R2 excluded (offline since 10:05Z), the gap is shown, confidence **low**, `review_required`. DHN-003 is unchanged (live at 18:00Z). |
| **D** combined stress | `dma_metrics_overlay.csv` → metrics (`scenario_d`) | 3 Dec 06:00Z | MDP-007 pattern is `multi_cause` (**F6**). Narrative: "Consumption +17% (demand, consistent with heat) **and** night flow +62%, loss about +157 kL/day above baseline (suspected physical loss, not explained by demand)". It stays at the top; next step is an acoustic survey; the demand share is not counted in the suspected-loss band. |
| **E** case closure | `work_order_update.json` → WO merge; `dma_metrics_normalize.csv` → metrics (`scenario_e`) | 2 Dec 06:00Z | WO-8831 goes open → closed with `closed_at` 20:15Z, `leak_repaired` and notes; `assignee_role` stays `crew_lead_night`; **audit entry written**. GUL 2 Dec: NF 18.9 (+4%), loss 38 ≈ baseline, pattern `recovering` (**F8**). GUL's rank drops. The linked case is closed in the audit. CREW-N1 has a free slot for the next item. |
| **Holdout** | `holdout_injection.csv` with the fill rule (Step 2.4) | 2 Dec 06:00Z | BRD-005 is flagged `physical_loss` (NF +67%) and its rank rises. UTT-011 is **not** flagged. |
| **Invalid** | `invalid_ingest.csv` | — | 6 of 6 rejected with the reasons in §2.3. The database is unchanged. `nrw_ingest_rejections_total` rises by 6. |
| **B + C** | reset → B → C | 1 Dec 18:30Z | Both sets of effects appear together: DHN verify-first, GUL frozen, MDP offline. |

### 6.5 Resilience behaviour

| Condition | How it is detected | Behaviour | What the UI shows |
|---|---|---|---|
| Learned ranker unavailable | Exception, timeout, or `FAULTS=ranker` | **F10**: fall back to the MCDA ranker; every item `review_required`; confidence capped at 0.74 | Badge "Fallback ranker — manual review", ranker pill red |
| One role down | Wrapper returns `status=down` | **F7**: fuse the remaining roles with renormalised weights; confidence × 0.8 per missing role; review | Grey role pill, "R2 unavailable" gap note on each item |
| Invalid ingest | Validator | Reject and log each row; never stop the batch | Rejections table, counter |
| Stale or offline feed | `sensors.feed_status`, data age | **F4/F5** per DMA (not global) | Stale clock, "frozen at", caveat line |
| Low confidence | Confidence < 0.6 or a conflict | `review_required`; **never auto-dispatch** | Badge plus a confirmation dialog when assigning |
| Database or cache issue (stretch) | Database exception | Serve the cached snapshot read-only and retry with backoff | "Read-only — cached at HH:MM" banner, actions disabled |

### 6.6 Two end-to-end flows (PDF: detect → explain → prioritise → assign → monitor → recover)

**Flow 1 — DMA-GUL-014:**
1. **Detect:** R1 sees night-flow uplift; R3 sees the report cluster.
2. **Explain:** the card plus the Bangla alert.
3. **Prioritise:** rank #2; CREW-N1 recommended.
4. **Assign:** the coordinator assigns to CREW-N1; the crew lead acknowledges.
5. **Monitor:** Scenario C — feed stale, inputs frozen, confidence drops.
6. **Recover:** Scenario E — WO closed as `leak_repaired`, metrics normalise, rank drops, case closed in the audit.

**Flow 2 — DMA-MDP-007:**
1. **Detect:** Scenario D multi-cause.
2. **Explain:** demand share separated from the loss.
3. **Prioritise:** rank #1.
4. **Assign:** coordinator assigns. The existing WO-9012 belongs to an off-shift day team, so the coordinator either escalates or adds an acoustic step for CREW-N1.
5. **Monitor:** Scenario C — sensor offline, confidence low.
6. **Recover:** ingest `ops/fixtures/sensor_recovery.json` (generated). The feed returns to live and confidence comes back.

---

## 7. Contracts

### 7.1 API

| Method | Path | Purpose |
|---|---|---|
| GET | `/healthz` | Liveness |
| GET | `/readyz` | Database OK, snapshot age, role status |
| GET | `/metrics` | Prometheus |
| GET | `/api/system/status` | Clock, global ingest status, role health, ranker mode, policy version, active faults |
| GET | `/api/queue` | Ranked queue from the snapshot. **Load-test target.** |
| GET | `/api/dma/{dma_id}` | Detail: time series and baseline band, reports and clusters, WOs, pressure events, sites, evidence |
| GET | `/api/dma/{dma_id}/alert?lang=bn` (or `en`, `banglish`) | Alert text |
| POST | `/api/ingest/{kind}` | Upload CSV or JSON. `kind` is a schema name (e.g. `dma_metrics`, `citizen_reports`, `work_orders`, `pressure_events`, `pressure_feed_status`, `work_order_update`) |
| GET | `/api/ingest/batches` and `/api/ingest/rejections` | Ingest history and rejected rows |
| POST | `/api/scenarios/{a..e}/replay` | Replay a scenario |
| POST | `/api/recompute` | Force a fusion run |
| GET / POST | `/api/cases` | List cases / open a case manually |
| GET | `/api/cases/{id}` | Case detail with audit |
| POST | `/api/cases/{id}/transition` | Body: `{action, note, assignee, next_step, override_reason}`; actor taken from headers |
| GET | `/api/audit/export?format=csv` (or `json`) | Audit export |
| POST | `/api/admin/reset`, `/api/admin/clock`, `/api/admin/faults` | Need `ADMIN_TOKEN` from the environment |

Every response includes `policy_version`, `ranker` and `as_of`.

### 7.2 Queue item (frozen contract; values are illustrative)

```json
{
  "rank": 2,
  "dma_id": "DMA-GUL-014",
  "dma_name": "Mohammadpur Beribadh",
  "priority_score": 71.4,
  "patterns": ["physical_loss", "report_cluster"],
  "confidence": { "value": 0.58, "band": "medium",
                  "drivers": ["pressure feed stale 3h58m", "roles agree"] },
  "review_required": true,
  "rules_fired": ["F1", "F4"],
  "factors": [
    { "role": "temporal",  "score": 0.78, "weight": 0.45, "contribution": 0.35, "status": "ok" },
    { "role": "hydraulic", "score": 0.55, "weight": 0.30, "contribution": 0.12, "status": "degraded",
      "frozen_at": "2025-12-01T14:32:00Z" },
    { "role": "reports",   "score": 0.40, "weight": 0.25, "contribution": 0.10, "status": "ok" },
    { "role": "impact",    "multiplier": 1.32, "status": "ok" }
  ],
  "evidence": [
    { "id": "ev-nf-GUL-014-20251201", "type": "night_flow_uplift",
      "text": "Night flow 21.5 kL/h, +18% vs 28-day baseline",
      "source": "dma_metrics", "observed_at": "2025-12-01T00:00:00Z" },
    { "id": "ev-wo-8831", "type": "open_work_order",
      "text": "WO-8831 suspected_leak open 13 d, SLA 36 h left",
      "source": "work_orders", "observed_at": "2025-11-18T08:00:00Z" }
  ],
  "impact": { "suspected_loss_band_kl_day": [30, 45], "population": 42000,
              "critical_sites": [ { "site_id": "SITE-001", "type": "clinic", "distance_m": 145 },
                                  { "site_id": "SITE-002", "type": "school", "distance_m": 240 } ] },
  "next_step": { "action": "acoustic_survey",
                 "text": "Acoustic crew - verify before excavation",
                 "crew_recommendation": "CREW-N1" },
  "disagreements": [],
  "alternatives_considered": [
    { "hypothesis": "physical_loss", "p": 0.72 },
    { "hypothesis": "demand_surge", "p": 0.10 },
    { "hypothesis": "billing_artifact", "p": 0.08 },
    { "hypothesis": "report_noise", "p": 0.10 }
  ],
  "human_decides": ["Send CREW-N1 here or to DMA-MDP-007 first",
                    "Excavate only after acoustic confirmation"],
  "caveats": ["Pressure feed SNS-GUL-14A stale since 14:32Z (20:32 Dhaka); hydraulic inputs frozen"],
  "data_as_of": { "metrics": "2025-12-01T00:00:00Z", "pressure": "2025-12-01T14:32:00Z",
                  "reports": "2025-12-01T16:14:00Z" },
  "case": { "case_id": "CASE-0002", "status": "acknowledged", "owner": "coordinator",
            "assignee": "CREW-N1" }
}
```

The response wraps the items: `{snapshot_id, generated_at, as_of, policy_version, ranker, global_ingest_status, mock, items: [...]}`. The source of truth is `backend/app/contracts.py`, and the full example is `frontend/src/mocks/queue.json`.

### 7.3 Fusion rules

| ID | Trigger | Action | Effect on confidence | `review_required` |
|---|---|---|---|---|
| **F1** Agreement | At least 2 of R1–R3 score ≥ 0.5, all data fresh | Evidence × 1.15 | High is allowed | Only if another rule requires it |
| **F2** Report-only conflict | R3 ≥ 0.5 while R1 < 0.3 and R2 < 0.3 | Pattern `report_driven_suspicion`; next step **verify first**; R2 confidence × 0.5; R3 contribution capped | Cap 0.50 | Yes |
| **F3** Data artifact | R1 `billing_artifact` (flag, or negative loss with flat inflow) | Zero the loss contribution for the affected day; next step data review; no crew | Physical-loss confidence ≤ 0.2 | Yes (analyst) |
| **F4** Stale feed | Sensor `stale`, or metric flags include `stale` or `estimated` | Freeze R2 at `last_live_at`; caveat with the delay | Cap 0.74 (**never high**), × freshness | Yes if the delay is over 60 min |
| **F5** Offline feed | Sensor `offline` | Drop R2 for this DMA; renormalise weights; show the gap | Cap 0.44 (low) | Yes |
| **F6** Multi-cause | R1 sees `demand_surge` and `physical_loss` together | Split the narrative; the loss band excludes the demand share | None | No |
| **F7** Role down | Any role `status=down` | Renormalise over the remaining roles; show the gap | × 0.8 per missing role, cap 0.74 | Yes |
| **F8** Recovery | Linked WO closed and R1 back inside the baseline | Pattern `recovering`; rank drops; case closure audited | n/a | No |
| **F9** Ambiguous location | Report DMA not resolved | Not counted toward any DMA; listed as an unresolved report | n/a | Yes, for those reports |
| **F10** Fallback ranker | Learned ranker unavailable | MCDA ranker; badge shown | Cap 0.74 | Yes |

### 7.4 Scoring and confidence (starting values; tune in validation)

```
Weights:      w = { temporal: 0.45, hydraulic: 0.30, reports: 0.25 }   # only roles that are available
evidence    = Σ w_r · s_r / Σ w_r        (after the F-rule adjustments)
impact      = 1 + 0.30·site + 0.15·population_norm + 0.15·sla_urgency + 0.10·loss_band_norm
priority    = 100 · evidence · impact · (0.2 if F3 else 1)               # fallback MCDA ranker
            = 100 · P_learned(actionable) · impact                       # learned ranker

fresh_r     = 1                                  if age_r <= expected_r
            = exp(-(age_r - expected_r) / tau_r) otherwise
              expected: metrics 30 h, pressure 15 min;  tau: metrics 24 h, pressure 60 min
role_conf_r = base_conf_r · fresh_r              # missing role -> 0
agreement   = 1 - 0.5 · (max(s_r) - min(s_r))    # over the available R1..R3
history     = min(1, baseline_days / 28)
confidence  = (Σ w_r · role_conf_r / Σ w_r over ALL expected roles) · agreement · history
              then apply the F-rule caps
band:  high >= 0.75   ·   medium 0.45-0.74   ·   low < 0.45
review_required = confidence < 0.6  OR  any of F2, F3, F5, F7, F9, F10 fired  OR  stale delay > 60 min
```

### 7.5 Next safe step

| Fused pattern | Next safe step | Who acts | Crew type |
|---|---|---|---|
| `physical_loss`, confidence ≥ medium | Acoustic survey — verify before excavation | Crew lead | `acoustic_survey` |
| `physical_loss`, low confidence or stale data | Check the sensor feed, then an acoustic survey when a crew is available | Coordinator | `acoustic_survey` |
| `report_driven_suspicion` | Verify the reports: control-room call-back, check a nearby pressure logger, field look only if a crew is idle | Coordinator | none, or `pressure_survey` |
| `billing_artifact` | DMA and meter data review — **no field dispatch** | NRW analyst | `meter_audit` (desk work) |
| `demand_surge` only | Monitor; no dispatch | — | — |
| `multi_cause` | Acoustic survey; note the demand component | Crew lead | `acoustic_survey` |
| `recovering` | Monitor for 48 h; confirm the closure | Analyst | — |
| Excavation or repair | **Only** after acoustic confirmation is recorded on the case. This is a human decision. | Coordinator | `excavation_repair` |

### 7.6 Explanation outputs

**English card** (target format; values are illustrative):
```
PRIORITY CASE: DMA-GUL-014 | Rank #2 | Confidence: MEDIUM | REVIEW REQUIRED
Pattern:   Night-flow uplift + report cluster (suspected physical loss)
Evidence:  Night flow 21.5 kL/h, +18% vs 28-day baseline            [ev-nf-GUL-014-20251201]
           Apparent loss 72 kL/day vs baseline ~36                   [ev-loss-GUL-014-20251201]
           2 unique reports in 6 h near Beribadh (3 raw, 1 duplicate) [ev-rc-GUL-014-01]
           WO-8831 suspected_leak open 13 d, SLA 36 h left           [ev-wo-8831]
           Pressure event PE-4401 medium, 142 kPa since 14:00Z       [ev-pe-4401]
Impact:    Suspected loss ~30-45 kL/day; clinic 145 m, school 240 m; pop 42,000
Next step: Acoustic crew (CREW-N1) - verify before excavation
Caveat:    Pressure feed SNS-GUL-14A stale since 14:32Z (20:32 Dhaka); hydraulic inputs frozen
Humans decide: CREW-N1 here or MDP-007 first; excavate only after acoustic confirmation
```

**Bangla template** (numbers rendered in Bangla digits):
```
{landmark_bn} এলাকায় গত {hours} ঘণ্টায় পানির চাপ কম থাকার {n}টি অভিযোগ এসেছে।
{dma_id} এলাকায় রাতে পানির প্রবাহ স্বাভাবিকের চেয়ে {pct}% বেশি।
{caveat_bn}তাই এই মূল্যায়নের ওপর আস্থা {conf_bn}। পরবর্তী নিরাপদ পদক্ষেপ হলো {step_bn}।
```
- `conf_bn`: উচ্চ (high), মাঝারি (medium), কম (low)
- `caveat_bn` (stale): `পানির চাপ মাপার সেন্সর থেকে তথ্য আসতে {delay} দেরি হচ্ছে। `
- `step_bn` (acoustic): `শব্দ শনাক্তকারী যন্ত্র দিয়ে পাইপে লিক আছে কি না যাচাই করতে মাঠে দল পাঠানো`
- `step_bn` (verify): `অভিযোগগুলো যাচাই করা (ফোনে বা সরেজমিনে); এখনই খনন নয়`
- `step_bn` (data review): `মিটার ও বিলিং তথ্য পর্যালোচনা করা; মাঠে দল পাঠানোর দরকার নেই`
- Report-only template (B): `{landmark_bn} এলাকা থেকে {n_raw}টি অভিযোগ এসেছে, তবে অনেকগুলো একই অভিযোগের পুনরাবৃত্তি (স্বতন্ত্র {n_unique}টি)। প্রবাহ ও চাপের তথ্য স্বাভাবিক আছে। তাই এটি যাচাই-প্রয়োজন সন্দেহ; আস্থা কম। পরবর্তী নিরাপদ পদক্ষেপ: অভিযোগ যাচাই করা।`

**Banglish example:**
`Beribadh elakay gotto 6 ghontay pani kom thakar 7ti obhijog esheche. DMA-GUL-014 e raate panir probaho shabhabik er cheye 18% beshi. Pressure sensor er data 45 min deri hocche, tai astha majhari. Porer nirapod podokkhep: acoustic team pathiye leak jachai kora.`

No LLM is used. If any generic text is ever added, it must be labelled "General guidance — not based on readings".

---

## 8. Test and validation plan

### 8.1 Ingest tests (`tests/test_ingest.py`)
- [ ] `invalid_ingest.csv` rejects 6 of 6 with the expected reasons, and the database is unchanged.
- [ ] Flags split on the pipe character; `"null"` becomes `None`; Bangla digits are converted.
- [ ] `ground_truth_tag` is never stored on metric rows, only in `validation_labels`.
- [ ] Re-ingesting the same file is idempotent.
- [ ] Generated rows never overwrite original rows.
- [ ] Scenario C keeps the last-known values and their original `ts`.
- [ ] Scenario E keeps `assignee_role`.

### 8.2 Scenario tests (`tests/test_scenarios.py`)
- [ ] One test per row of §6.4, asserting the expected results: pattern, rule IDs, confidence band and cap, `review_required`, next step, relative rank, audit entries.

### 8.3 Role validation → `docs/VALIDATION.md`

| Role | Validation | Metric |
|---|---|---|
| R1 | Generated labelled events; the real tagged rows (GUL 1 Dec, DHN 30 Nov, MDP 29 Nov – 1 Dec, D rows); holdout | Precision and recall per pattern; CUSUM detection delay in days; holdout BRD flagged and UTT not |
| R2 | Generated history labels | AUC of the hydraulic score; learned vs hand-set weights |
| R3 | `duplicate_of` labels in B; hand-labelled language and intent for the 15 real reports | Dedup precision and recall; DMA resolution accuracy; language-fix accuracy; intent accuracy |
| R4 / ranker | Days in the generated history with a known leak | Precision@2 and MRR; learned vs fallback ranker |
| **Fusion** | **Ablation:** rerun the baseline and scenarios with each role removed in turn | Table of rank changes. **This proves that every role affects the ranking** (25-point criterion) |

### 8.4 Safety tests (`tests/test_safety.py`)
- [ ] The feature builder never reads `validation_labels` or `ground_truth_tag`.
- [ ] No DMA shows the `high` band when any of its inputs is stale or offline.
- [ ] No code path moves a case into `assigned` without a human actor.
- [ ] Banned-word scan of templates and frontend strings (list in §13).
- [ ] No full report text appears in the logs (redaction test).

---

## 9. Demo scripts

Prepare both demos. The judge picks one, and may ask for **B + C together**.

### Demo B — report flood (about 5 min)
1. **Reset.** Show the baseline queue: MDP-007 #1, GUL-014 #2, with the factor bars. Open the GUL card briefly.
2. **Replay B** from the UI. Show the ingest result (accepted rows) and the queue refreshing.
3. Open **DHN-003 → Reports**: 10 raw → N unique → **1 incident**; 8 of 10 from social; 3 reports resolved by landmark; the original language labels corrected.
4. Show the **fusion conflict**: "Reports up, meters and pressure flat → verify first". Point out rule F2, the confidence badge, REVIEW REQUIRED, the alternatives (report noise, supply issue, leak) and what humans decide.
5. Show that DHN is **still below** GUL and MDP. Crew recommendation: CREW-N1 goes to GUL/MDP; DHN gets a control-room call-back.
6. **Case flow:**
   - Coordinator assigns GUL-014 to CREW-N1 and confirms.
   - Switch role to Crew lead → **Acknowledge** → **In progress**.
   - Open the audit timeline and export it.
7. Show the **Bangla alert** for DHN (report-only) and for GUL.
8. Show **Grafana and the logs**: the ingest counter, and a `fusion_decision` event containing rule F2.

### Demo C — stale pressure feed (about 5 min)
1. **Reset.** Note GUL-014's and MDP-007's current confidence.
2. **Replay C.** The global banner shows "Ingest degraded".
3. **GUL-014:** stale clock icon, "hydraulic inputs frozen 14:32Z (20:32 Dhaka)", the feed delay, confidence drops to **at most medium**, and last-known readings with their original timestamps.
4. **MDP-007:** R2 pill grey ("offline since 10:05Z"), the gap note, confidence **low**, review required.
5. **DHN-003:** unaffected, because its feed is live.
6. Try to assign MDP-007. The confirmation dialog says "the system will not dispatch automatically". Assign with an override note, and show the override recorded in the audit.
7. Show the Bangla alert ("আস্থা মাঝারি").
8. **Resilience extra:**
   - Switch the hydraulic role off globally → F7 gap shown.
   - Switch the ranker off → fallback badge.
   - Switch both back on.
9. Show `loadtest/RESULTS.md` and the Grafana latency panel.

### Demo B + C
Reset → replay B → replay C. Show DHN verify-first, GUL frozen and MDP offline **at the same time**, on the same baseline.

---

## 10. Timeline and team split

| Time | Track A — Data / Backend / Ops | Track B — Intelligence / Fusion | Track C — UI | Milestone |
|---|---|---|---|---|
| 0:00–0:30 | 1.1–1.4 | 1.5 contract (with C) | 1.5 + Vite scaffold | **M1** compose up, `/healthz` green, contract frozen |
| 0:30–1:30 | 2.1–2.3 ingest, rejections, CLI | 2.4 generator (paired with A), start 3.1 | 6.1–6.2 shell and queue (mock data) | **M2** baseline and history loaded; invalid 6 of 6 |
| 1:30–2:15 | 2.5 scenario replay, reset, clock | 3.1 finish, 3.2 | 6.3 evidence drawer | |
| 2:15–3:00 | 2.6 tests, 5.1 case model | 3.3 R3 NLP, 3.4 R4 and crews | 6.4 map | **M3** all 4 roles produce output |
| 3:00–4:15 | 5.2–5.6 cases, audit, WO sync | 4.1–4.4 fusion, rankers, explainer, snapshot | 6.5 cases UI; switch to the real API | **M4** B and C correct end to end (**must reach**) |
| 4:15–5:15 | 7.1–7.5 faults, logs, metrics, Grafana | 8.2 scenario tests, tune weights | 6.6–6.8 panels, BN toggle, degraded styling | **M5** resilience demo works |
| 5:15–6:00 | 8.1–8.3 load test, clean deploy | 9.5 VALIDATION and ablation | UI polish at 1366×768 | **M6** RESULTS.md and clean deploy OK |
| 6:00–6:40 | 9.1, 9.3, 9.4 docs | 9.2 architecture | 9.6 demo script | |
| 6:40–7:00 | **Everyone:** rehearse B, C, B+C; freeze; tag v1.0 | | | **M7** ready to demo |

- **With 4 people:** the fourth owns tests, load testing, docs and demo rehearsal from T+2:00.
- **Solo (with Claude):** work in this order: 1 → 2.1–2.5 → 3.1 → 3.3 → 3.2 → 3.4 → 4 → 5 → 6 (minimal) → 7 → 8 → 9. Keep the M4 gate at T+4:30.
- **Integration points:** at T+1:30, T+3:00 and T+4:15, pull everything, run `docker compose up --build`, and run the scenario tests.

---

## 11. Cut list

If M4 is late, cut in this order, **first to last**:

1. Database-fault read-only mode (7.6)
2. Banglish alert (keep the Bangla one)
3. Generated polygons for the 6 DMAs (show centroid markers instead)
4. IsolationForest (keep robust z-scores and CUSUM)
5. Learned ranker (keep MCDA). The "model down" demo is then replaced by the "role down" demo.
6. Grafana (keep `/metrics`, the JSON logs, and a small metrics table in the UI)
7. Map (keep a DMA table with critical sites; the map is recommended, not mandatory)

**Never cut:**
- fusion rules F2, F4, F5 and F7
- scenarios B and C
- rejection logging
- the case workflow and audit
- the ranked queue with factors
- the data note
- the load-test report
- the one-command deploy

---

## 12. Final pre-demo checklist

Each item from PDF §14, with the evidence that covers it:

| PDF checklist item | Evidence | Where |
|---|---|---|
| [x] At least 2 ingest source types work | metrics, reports, WOs, pressure, sensors, crews | Ingest panel, `/api/ingest/batches` |
| [x] At least 3 roles named and demonstrated | R1–R4 pills, factor bars, ablation table | Queue, `docs/VALIDATION.md` |
| [x] Fusion shown on conflicting or multi-role signals | F2 (B), F4/F5 (C), F6 (D) | Evidence drawer "Disagreements", log rule IDs |
| [x] Ranked queue with visible factors | Stacked factor bars and impact multiplier | Queue |
| [x] At least 2 risk pattern types with evidence | `physical_loss`, `billing_artifact`, `demand_surge`, `report_driven_suspicion`, `multi_cause` | Pattern chips and evidence list |
| [x] Case owner, status and at least one transition | GUL-014 → CREW-N1, acknowledged | Cases and audit export |
| [x] Stale or missing data handled safely (C) | Demo C | §9 |
| [x] Report flood without over-certainty (B) | Demo B | §9 |
| [x] Deploy works on a clean machine | Step 8.3 | README |
| [x] Architecture diagram and load-test results | Diagram, p50/p95/p99, error % | `docs/ARCHITECTURE.md`, `loadtest/RESULTS.md` |
| [x] Operator-facing app | React UI | `:8080` |
| [x] Safe language, no theft claims | Wording table, banned-word tests, rendered-screen scan | §13, `test_fusion.py::test_no_banned_words_in_templates_and_ui`, `e2e/safe_wording.mjs` |
| [x] Resilience and load-test evidence ready live | Admin faults panel, Grafana | `:8080/admin`, `:3000` |

Also check the recommended extras:
- [x] automated ingest tests
- [x] model and policy version in the API
- [x] case audit export
- [x] Bangla alert sample
- [x] map or ward context

---

## 13. Guardrails and safe wording

| Use | Avoid |
|---|---|
| suspected loss | theft, stealing, fraud |
| needs verification | illegal use, illegal connection (as a finding) |
| unusual pattern | confirmed leak (unless a crew recorded it in a WO resolution) |
| possible data artifact | certain, definitely, proven |
| report-driven suspicion | "dispatching automatically" |
| confidence: low / medium / high | any wording that implies the system acts on its own |
| review required | |

- WO type `illegal_connection_review` is displayed as **"Connection review (category only, not a finding)"**.
- **No punitive automation:**
  - no billing changes
  - no service cut-offs
  - no valve control
  - no automatic dispatch
- All IDs and people in the demo are synthetic. Use role names (Coordinator-A, Crew lead N1), never real names.
- Generated text cites evidence IDs, or is labelled as generic guidance.
- Document the known false positives honestly in RESPONSIBLE_DESIGN.md and VALIDATION.md: billing batches, demand surges, report floods, and stale feeds.
