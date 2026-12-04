# Architecture

NRW Command turns raw utility data (DMA metrics, pressure feeds, work orders, citizen reports) into a ranked,
explained investigation queue. Humans then work that queue as cases. This document describes how the parts fit
together, what each intelligence role does, the fusion rules, and the API.

The diagrams are rendered from the sources in [`diagrams/`](diagrams/) (mermaid) to [`img/`](img/) by
`node docs/diagrams/render.mjs`. The command is at the top of that file.

## 1. System overview

![System overview](img/01_system_overview.png)

| Container | Image | Role |
|---|---|---|
| `api` | Python 3.11, FastAPI, one uvicorn process | Ingest, the recompute pipeline, cases, read API, `/metrics`. SQLite database and trained models on the `nrw-data` volume. `Data_Pack` mounted read-only at `/data`. |
| `web` | nginx | Serves the React UI and proxies `/api` to `api` (port 8080) |
| `prometheus` | prom/prometheus | Scrapes `api:8000/metrics` every 5 s |
| `grafana` | grafana 11.3 | Provisioned "NRW Command — platform overview" dashboard (anonymous read-only) |
| `k6` | grafana/k6 (profile `loadtest`) | Load test only |

**Why one API process.** Circuit breakers, fault switches, the read-only cache and the response cache live in process
memory. One process serves about 150 requests/s ([load test](../loadtest/RESULTS.md)), far above what one control
room needs. Several processes would need that state moved to a shared store, such as Redis (decision D48).

**Why SQLite.** One file, no extra service, and WAL mode lets readers run while a write is in progress. Every table
stores where each row came from (`source`) and in which ingest batch ([DATA_NOTE.md](DATA_NOTE.md)).

## 2. Data flow

### 2.1 Ingest

![Ingest sequence](img/02_ingest_sequence.png)

- One file is one **batch**: `ingest_batches` records its kind, source, file name and counts.
- A bad row never stops the batch. Each row is validated on its own, and rejected rows go to `ingest_rejections` with a fixed reason code (`below_minimum`, `invalid_format`, `invalid_enum`, `invalid_type`, `missing_required`, `unknown_dma`, `unknown_wo`, `would_overwrite_original`).
- Validation uses the **provided** JSON schemas, with `date-time` format checking switched on, plus the checks the schemas cannot express: is the `dma_id` in the master list, and would the row overwrite an original row?
- `ground_truth_tag` goes to `validation_labels` and is removed from the data row (trap T9).
- Ways in: startup seeding (empty database), UI upload, `POST /api/ingest/{kind}`, scenario replay, the CLI (`python -m app.cli`), and the public citizen form (`POST /api/citizen/reports`, `app/citizen.py`), which sends one `citizen_reports` row per complaint (channel `app`, source `citizen_web`) and then triggers a recompute.
- Schema changes: `create_all` creates missing tables only, so columns added after the first release (`citizen_reports.reported_intent`) are added at startup by `db._add_missing_columns()`, additive and idempotent.

### 2.2 Recompute pipeline

After every ingest, scenario replay, reset and clock change, and at startup, `app/fusion/recompute.py` runs:

1. **Roles R1–R4** for every DMA, each with a timeout and a circuit breaker (section 3). A failed role returns `status: down`; it never stops the run.
2. **Fusion** (section 4): rules F1–F9, confidence, review flag, next safe step, caveats, disagreements, alternatives.
3. **Ranking**: the learned ranker, or the fallback MCDA ranker if the learned one fails (F10).
4. **Crew suggestion**: an assignment problem over the crews on shift and their free job slots, minus crews already committed on open cases.
5. **Explanation**: plain-language alerts in English, Bangla and Banglish (same facts in each) plus the English analyst card with evidence IDs, all templates filled from the decision.
6. **Snapshot**: the queue is validated against the frozen contract (`app/contracts.py`) and stored in `snapshots`, and also written to `last_snapshot.json` for read-only mode.
7. **Side effects**:
   - R3 annotations (detected language, resolved DMA, intent, duplicate of, cluster) are saved on the reports;
   - cases are opened for items above the threshold or with an open work order (status `new`, no owner);
   - `fusion_run` and `fusion_decision` events are written; metrics are updated.

A run takes 150–400 ms. Triggers that arrive while a run is in progress are merged into one more run (D23).
`GET /api/queue` only reads the latest snapshot. It never runs the models.

### 2.3 Simulator (read-only "what if")

`POST /api/simulate` (`app/simulate.py`) takes per-area changes and runs the **same** roles, fusion, ranker, crew
suggestion and templates on an in-memory copy of the data:
- The live inputs are loaded once per snapshot (keyed by snapshot id, creation time and crew commitments) and reused.
- The changes are applied to the copy as raw inputs: flow rows (night flow, demand, billing, late or flagged rows), a pressure sensor and an ongoing pressure event, a work order, generated citizen reports in English, Bangla and Banglish, population and a critical site.
- The pipeline then runs in **isolated mode** (`run_roles_on_bundle(..., isolated=True)`, `build_queue(..., isolated=True)`): no circuit breakers, no metrics, no snapshot, no events, no cases, no database writes. A part switched off in the simulator is reported as down, exactly as in production.
- Two runs at most at once; a run takes about 0.2 s. With no changes the simulated queue equals the live queue.

### 2.4 Read path

![Read path](img/05_read_path.png)

The two endpoints every operator screen polls, `/api/queue` and `/api/dma/{id}`, are served from a response cache
(`app/readcache.py`):
- The cache is invalidated by **any committed write from any process**. The engine's commit hook writes a fresh random data token in the same transaction, and every request reads that token before using the cache. This covers the CLI, which writes from a separate process (D47, D50).
- The token read is a real table read, so a broken database still fails the request. The DB guard then switches the API to read-only mode (section 6).

## 3. Intelligence roles

Each role takes the data as of the simulated clock and returns the same contract (`app/roles/base.py`):
`status` (ok / degraded / down), `score` 0–1, `confidence` 0–1, `patterns`, `evidence` (each item has an ID and a
timestamp), `data_as_of`, `note`. The roles never read `validation_labels`; a test enforces this.

| Role | Question it answers | Method | Main inputs |
|---|---|---|---|
| **R1 Flow anomalies** (temporal) | Is this DMA's water balance unusual, and how? | Rules on the 28-day baseline (night-flow ratio, loss z-score, consumption and inflow ratios, CUSUM on night flow) give the pattern. A LogisticRegression trained on the generated history gives class probabilities, and an IsolationForest gives an anomaly score. Without models it runs rules-only, with lower confidence. | `dma_metrics`, data-quality flags |
| **R2 Pressure + work orders** (hydraulic) | Is there physical stress on the network? | Pressure events (severity, recency, kPa below a 150 kPa reference); open suspected-leak and pressure-survey work orders (age, SLA urgency); a small LogisticRegression on the night-flow share of inflow. A stale feed freezes the inputs at the last live time (degraded); an offline feed makes the role `down` for that DMA only. | `pressure_events`, `sensors`, `work_orders` |
| **R3 Citizen reports** (NLP) | What are people reporting, and how much does it add up to? | Normalise → detect language (script ratio + Banglish lexicon, fixes wrong labels) → resolve DMA (hint → gazetteer → point-in-polygon → needs review; a bare "Mirpur" is never guessed) → intent (TF-IDF character 2–5-grams + LogisticRegression, negation-aware; a problem type the citizen picked on the web form is used as is) → duplicates (explicit, or near-identical text within 30 min; two web-form reports are not compared, as they share the form's wording) → incidents (same DMA, compatible intent, 2-hour window; catches cross-language duplicates). The score is a credibility-weighted count that discounts duplicates and social-only floods. | `citizen_reports`, landmark gazetteer, polygons |
| **R4 Impact** | Who is affected, and how much water is plausibly being lost? | Critical sites within 400 m (hospital 1.0, clinic 0.8, school 0.6), population, SLA urgency of open work orders, and a suspected-loss band (kL/day, only for physical-loss patterns, net of demand). Output is a multiplier: `1 + 0.30·site + 0.15·population + 0.15·SLA + 0.10·loss band`. | `critical_sites`, `dma`, `work_orders`, R1 |

R1 patterns: `physical_loss`, `billing_artifact`, `demand_surge`, `multi_cause` (loss and demand together), `recovering`,
`normal`. R3 adds `report_cluster`.

**Models.** All are scikit-learn, CPU only, about 2.5 MB in total, and train in about 3 s at first start (`app/ml/training.py`).
There is no LLM or transformer anywhere. What each model is trained on is in [DATA_NOTE.md §6](DATA_NOTE.md#6-what-trains-the-models).

## 4. Fusion

![Fusion decision for one DMA](img/03_fusion_decision.png)

`app/fusion/policy.py`, policy version `fusion-1.0.0`. The rules run in the order shown.

| Rule | When | Effect |
|---|---|---|
| **F1** agreement | At least two of R1–R3 ≥ 0.5 and all data fresh | Evidence × 1.15; "high" confidence becomes possible |
| **F2** report-only conflict | R3 ≥ 0.5 while R1 and R2 < 0.3 | Report score capped at 0.5; next step "verify reports" (call-back); confidence ≤ 0.50; review |
| **F3** data artifact | R1 pattern `billing_artifact` | That day's loss signal counts as 0; next step "analyst data review", no crew; review |
| **F4** stale data | Pressure feed stale, or the metric flagged `stale` / `estimated` | Caveat with the exact delay; confidence ≤ 0.74; review if stale > 60 min or metric `stale` |
| **F5** feed offline | The DMA's pressure sensor is offline | R2 dropped for this DMA, weights renormalised; confidence ≤ 0.44; review |
| **F6** multi-cause | R1 pattern `multi_cause` | Narrative separates the demand share from the suspected loss |
| **F7** role down | Any role down (except the F5 case) | Weights renormalised; confidence × 0.8 per missing role, ≤ 0.74; review |
| **F8** recovery | R1 `recovering` and the linked work order closed | Next step "monitor 48 h"; the case can be closed |
| **F9** unresolved report | A report's DMA cannot be resolved | Counts toward no DMA; listed at `/api/reports/unresolved` and as a grey marker on the map |
| **F10** fallback ranker | The learned ranker fails or is switched off | MCDA ranking; confidence ≤ 0.74; **every** item requires review |

**Evidence score:** the weighted mean of the role scores over the roles available. Weights: R1 0.45, R2 0.30, R3 0.25.

**Confidence:** the weighted mean of the role confidences, × an agreement factor that drops when role scores
spread by more than 0.3, then the rule caps above. It is **never "high" while any input is degraded or down**.
Below 0.60, the item requires review. Bands: high ≥ 0.75, medium ≥ 0.45, low below that.

**Priority** (learned ranker, D24): `100 × evidence × impact × (0.15 + 0.85 × P(actionable))`, where `P(actionable)` comes from a
HistGradientBoosting classifier with monotonic constraints. More R1, R2 or R3 evidence never lowers P; an artifact,
demand or recovery pattern never raises it.
**Fallback (MCDA):** `100 × evidence × impact`, × 0.2 for a data artifact.

**Next safe step** (one per item): `acoustic_survey`, `check_feed`, `verify_reports`, `data_review` or `monitor`. Excavation is never
suggested; the card always says it needs acoustic confirmation first. The crew suggestion is only a suggestion.

## 5. Cases

![Case lifecycle](img/04_case_lifecycle.png)

- The rules are pure functions in `app/cases/state_machine.py`; persistence and audit are in `app/cases/service.py`.
- The actor and role come from the `X-Actor` / `X-Actor-Role` headers. This is a demo simplification with no real authentication (O16).
- Every change appends one `case_audit` row: who, role, simulated time, from → to, note, override flag, snapshot ID, policy version.
- The `system` actor can only open cases and record a closure that comes from an ingested work-order update (`system:wo_sync`). **No case reaches `assigned` without a human.**
- Assigning a crew to a review-required item, or a crew other than the suggested one, needs an override reason. An off-shift or wrong-type crew draws a warning.
- A closed case reopens only if a new work order appears, or the priority stays above the threshold and has risen 25% since the close. A repair closure also reopens if newer metrics still put the DMA above the threshold.

## 6. Resilience

| Failure | Detected by | Behaviour |
|---|---|---|
| A role errors or is too slow | Exception, or timeout (`ROLE_TIMEOUT_S`, default 5 s; ranker 2 s) | Role `down` → F7. After 3 failures in a row its circuit breaker opens and the role is skipped. After 30 s (doubling up to 120 s) one trial call runs; success closes the breaker. |
| Learned ranker fails | Same | F10 fallback, every item review required |
| Pressure feed stale / offline | `sensors.feed_status`, `last_live_at` | F4 / F5 for that DMA only |
| Bad input rows | Validator | Row rejected and logged; the rest of the batch continues |
| Database fails | SQLite error, or the injected `db` fault | **Read-only mode** (`app/dbguard.py`): GETs served from the last good answers (queue and status also from `last_snapshot.json`, so this survives a restart), marked with `read_only` and `X-NRW-Read-Only`; every POST refused with 503 `read_only`; retries back off from 1 s to 30 s |
| API unreachable | Browser fetch fails | UI keeps the last data on screen and shows "Server unreachable" |

Faults can be injected for demos and tests: `FAULTS=` at startup, or the Admin tab / `POST /api/admin/faults` at
runtime. Each component can be switched off, made to raise, or made to time out (`app/faults.py`). The tested walk-through
is `e2e/phase7_resilience.mjs`.

## 7. Observability

- **Logs:** JSON lines (structlog). Events include `ingest_batch`, `ingest_reject`, `fusion_run`, `fusion_decision`, `role_down`, `ranker_fallback`, `case_transition`, `wo_sync`, `circuit_open` / `circuit_closed`, `db_unavailable` / `db_recovered`, `http_request`. A last-stage processor redacts report text, phone numbers and e-mail addresses, and rounds coordinates.
- **Metrics** (`/metrics`):
  - request rate and latency by route;
  - ingest accepted and rejected (by reason);
  - fusion duration;
  - role status and breaker state;
  - ranker in use;
  - REVIEW REQUIRED count;
  - data age per DMA;
  - case transitions;
  - read-cache hits and misses;
  - database state.
- **Grafana:** the "NRW Command — platform overview" dashboard, generated by `ops/grafana/build_dashboard.py`.

## 8. API

All under port 8000 directly, or `/api` through the UI on 8080. OpenAPI docs: `http://localhost:8000/docs`.

| Method and path | Purpose |
|---|---|
| `GET /healthz` · `GET /readyz` · `GET /metrics` | Liveness · readiness (database + Data_Pack) · Prometheus |
| `GET /api/system/status` | Clock, ingest status, role and breaker states, ranker, database, versions |
| `GET /api/queue` | Ranked queue from the latest snapshot (cached; frozen contract) |
| `GET /api/queue/{dma_id}/explanation` | English, Bangla and Banglish alerts, English analyst card, fusion decision record |
| `GET /api/dma/{dma_id}` | 35-day series with the baseline band, reports, work orders, pressure events, sensors (cached) |
| `GET /api/map` · `GET /api/crews` | Map layers · crew board |
| `GET /api/roles` | Live R1–R4 outputs (read-only) |
| `GET /api/reports/unresolved` | Reports with no DMA (F9) |
| `GET /api/ingest/kinds` · `POST /api/ingest/{kind}` | Upload kinds · upload a CSV or JSON file |
| `GET /api/ingest/batches` · `GET /api/ingest/rejections` | Recent batches · rejected rows with reasons |
| `GET /api/scenarios` · `POST /api/scenarios/{id}/replay` | Scenarios A–E and holdout · replay one |
| `GET /api/simulate/inputs` · `POST /api/simulate` | Live slider values per area · read-only what-if run (section 2.3) |
| `GET /api/citizen/areas` · `POST /api/citizen/reports` · `GET /api/citizen/reports/{ref}` | Public, anonymous citizen form: areas · complaint (rate-limited per device) · status by reference |
| `GET /api/cases` · `POST /api/cases` · `GET /api/cases/stats` | List · open manually · counts and false-positive reasons |
| `GET /api/cases/{id}` · `POST /api/cases/{id}/transition` | Detail with audit and allowed actions · act on a case |
| `GET /api/audit/export?format=csv\|json` | Audit trail download |
| `POST /api/recompute` | Run the pipeline now |
| `POST /api/admin/reset` · `POST /api/admin/clock` | Reset to baseline · move the simulated clock |
| `GET/POST /api/admin/faults` · `GET/POST /api/admin/db-fault` | Fault injection · database fault |

Admin endpoints need `X-Admin-Token` when `ADMIN_TOKEN` is set (D7).

## 9. Code map

| Path | Contents |
|---|---|
| `backend/app/ingest/` | normalise, validate, service (batches, upserts, provenance), seed, scenarios |
| `backend/app/datagen/` | synthetic history generator, intent seed lines |
| `backend/app/roles/` | R1–R4, the shared contract and fault-tolerant runner, geometry helpers |
| `backend/app/ml/` | features and model training |
| `backend/app/fusion/` | rules and confidence (`policy.py`), the recompute pipeline |
| `backend/app/ranking/` | learned ranker, crew suggestion |
| `backend/app/explain/` | English, Bangla and Banglish templates |
| `backend/app/cases/` | state machine and case service |
| `backend/app/api/` | FastAPI routers |
| `backend/app/obs/` | logging and redaction, metrics |
| `backend/app/simulate.py` | read-only what-if simulator (section 2.3) |
| `backend/app/citizen.py` | public citizen complaint form: validation, stored text, per-device limit, status lookup |
| `backend/app/resilience.py` · `dbguard.py` · `faults.py` · `readcache.py` | breakers · read-only mode · fault injection · response cache |
| `frontend/src/` | React UI (`pages/`, `components/`, `format.ts` for plain-language labels) |
| `e2e/` | Chrome end-to-end suites |
| `loadtest/` | k6 script and results |
| `ops/` | Prometheus config, Grafana provisioning and dashboard generator |
