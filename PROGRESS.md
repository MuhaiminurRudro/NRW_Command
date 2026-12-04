# PROGRESS — Build tracker

Work log for [PLAN.md](PLAN.md). The plan says **what** to build; this file records **what is done**, how it was verified, the decisions made along the way, and what is still open.

**How to update:** when a phase finishes, set its status, add a log entry (date, what was built, verification evidence), and move any loose ends to *Open items*.

---

## Status board

| Phase | Name | Status | Verified | Notes |
|---|---|---|---|---|
| 0 | Preparation | ✅ Done | 2026-12-04 | 0.4 (team owners) is a team task |
| 1 | Scaffold and contract | ✅ Done | 2026-12-04 | Milestone **M1** reached |
| 2 | Ingest and data | ✅ Done | 2026-12-04 | Milestone **M2** reached |
| 3 | Intelligence roles R1–R4 | ✅ Done | 2026-12-04 | Milestone **M3** reached |
| 4 | Fusion, ranking, explanation | ✅ Done | 2026-12-04 | Milestone **M4** reached |
| 5 | Case workflow | ✅ Done | 2026-12-04 | 13 unit tests + 92/92 live end-to-end checks in Chrome (`e2e/phase5_cases.mjs`) |
| 6 | Operator UI | ✅ Done | 2026-12-04 | All of 6.1–6.8 driven by clicks in Chrome at 1366×768: `e2e/phase6_ui.mjs` 157/157, admin token 14/14, F9 map 7/7, Phase 5 regression 92/92 |
| 7 | Resilience and observability | ✅ Done | 2026-12-04 | Milestone **M5** reached. `e2e/phase7_resilience.mjs` 105/105 in Chrome; 7.6 stretch (database read-only) built too |
| 8 | Load test and clean deploy | ⏳ Not started | — | |
| 9 | Docs and rehearsal | 🟡 Partial | — | README started |

Legend: ✅ done · 🔄 in progress · 🟡 partly done · ⏳ not started · ❌ blocked

## Test count

| Date | Local tests | In-container tests | Frontend build |
|---|---|---|---|
| 2026-12-04 (Phase 1) | 23 passed | 16 passed, 7 skipped (mock not in image) | typecheck and build OK |
| 2026-12-04 (Phase 2) | 56 passed | 49 passed, 7 skipped (mock not in image) | typecheck OK |
| 2026-12-04 (Phase 3) | 88 passed | 81 passed, 7 skipped (mock not in image) | unchanged |
| 2026-12-04 (Phase 4) | 117 passed | 110 passed, 7 skipped (mock not in image) | typecheck and build OK |
| 2026-12-04 (Phase 5) | 130 passed | 123 passed, 7 skipped (mock not in image) | typecheck and build OK; e2e 92/92 in Chrome, run twice |
| 2026-12-04 (Phase 6) | 139 passed | 132 passed, 7 skipped (mock not in image) | typecheck and build OK; e2e in Chrome: phase6 157/157, token 14/14, F9 7/7, phase5 92/92 |
| 2026-12-04 (Phase 7) | 151 passed | 144 passed, 7 skipped (mock not in image) | typecheck and build OK; e2e in Chrome: phase7 105/105, regressions phase6 164/164, token 14/14, F9 7/7, phase5 92/92 |

---

## Log

### 2026-12-04 — Phase 0: Preparation ✅
**Built**
- Pinned `backend/requirements.txt` and `requirements-dev.txt`.
- Project venv at `.venv`.
- Linux wheels cached in `wheels/` (49 files, 99 MB).
- All 6 Docker images pulled, at pinned versions.

**Verified**
- Docker 27.4 (8 CPUs, ~5.7 GiB), Compose 2.31, Node 26.4, git 2.53.
- `hello-world` runs, and all 18 Python libraries import.
- CPU training of every planned model type takes 1.8 s.
- Trap T12 confirmed: without `FormatChecker`, `not-a-timestamp` passes the schema.

**Found**
- The `python` on PATH is an MSYS2 build with no pip. Use `.venv\Scripts\python.exe` (built from the official Python 3.11.0).
- Docker Desktop has to be started by hand.

### 2026-12-04 — Phase 1: Scaffold and contract ✅
**Built**
- Repo files: `.gitignore`, `.gitattributes` (LF), `.env.example`, `git init` (nothing committed yet), `README.md`, VS Code interpreter setting.
- Compose: api, web, prometheus, grafana, plus k6 under profile `loadtest`. Data_Pack mounted read-only at `/data`; a named volume holds the database.
- API: `/healthz`, `/readyz`, `/metrics`, `/api/system/status`, `/api/queue` (served from snapshot).
- Database: 18 tables.
- Simulated `AS_OF` clock that only moves forward unless reset.
- JSON logging; Prometheus metrics on a dedicated registry.
- Non-root API image.
- Frozen contract in `backend/app/contracts.py`, mirrored in `frontend/src/api/types.ts`.
- Mock queue with 4 items (MDP-007, GUL-014, DHN-003, JTR-002).
- UI shell: system bar, role switcher, ranked queue with factor bars, confidence and review badges, case column.

**Verified**
- `docker compose up --build`: all 4 services up; api and web healthy.
- `/healthz` works on :8000 and through the :8080 proxy. `/readyz` is 200 (10 schemas).
- Prometheus `up{job="nrw-api"}` = 1, and Grafana datasource health is OK.
- The UI bundle contains the labelled mock data, and the SPA fallback returns 200.

**Decisions**

| # | Decision | Reason |
|---|---|---|
| D1 | Scenario C flag-only overlays go to their own table, `dma_flag_overlays` | Keeps original metric rows untouched (trap T7) |
| D2 | `policy_version` and `ranker` sit at the top of the queue response, plus an `X-Policy-Version` header on every response | Avoids repeating them on every item |
| D3 | The contract itself rejects a band that doesn't match its value, and **high** confidence while any role is degraded or down | Enforces the "no high confidence on stale data" rule (PDF §3) at the API boundary |
| D4 | Custom metrics middleware instead of `prometheus-fastapi-instrumentator` | The library double-registers metrics when tests create several apps |
| D5 | The UI shows the mock queue under a "MOCK DATA" banner until the first real snapshot exists | Lets the UI be built in parallel; the fallback is removed in Phase 4 |
| D6 | The API image includes pytest and httpx | So `docker compose exec api python -m pytest` can verify a clean machine |

### 2026-12-04 — Phase 2: Ingest and data ✅
**Built**
- `ingest/normalize.py`: handles traps T1 (flags split on the pipe character) and T2 (`"null"` → None), and converts Bangla digits. Values that can't be converted stay as strings, so the schema reports a precise type error.
- `ingest/validate.py`: Draft 2020-12 validation with `FormatChecker` (T12) against the **provided** schema files. Errors map to fixed reason codes: `below_minimum`, `invalid_format`, `invalid_enum`, `invalid_type`, `missing_required`, `unknown_dma`, `unknown_wo`, `would_overwrite_original`.
- `ingest/service.py`: one batch per file; per-row reject-and-log; upsert by natural key with provenance.
  - Checks `dma_id` against the master list (T13).
  - Moves `ground_truth_tag` to `validation_labels` (T9).
  - Treats a broken night-flow invariant as a warning, not a rejection (T17).
  - Handles document kinds: `pressure_feed_status` (T7) and `work_order_update` (merge by `wo_id`, keep the owner, log a `wo_update` event).
- `datagen/generate_history.py`: seed 2026, version `gen-1.0`. Generates 295 rows, anchored on each DMA's first original row. Injects labelled events: billing on 31 Oct, heat on 10–11 Nov, leaks in UTT-011 and MOT-012. Also fills the holdout rows by the documented rule, and generates approximate geometry for the 6 DMAs without boundaries.
- `ingest/seed.py`: baseline load in dependency order, GeoJSON boundaries, `seed_if_empty` at startup, `reset_and_seed`.
- `ingest/scenarios.py`: manifests for A–E and holdout. Replays are idempotent; the clock only moves forward; applied scenarios are tracked.
- **Ways in:**
  - CLI: `python -m app.cli ingest samples|invalid|file`, `scenario <id>`, `reset`, `status`. JSON result on stdout, logs on stderr.
  - API: `POST /api/ingest/{kind}`, `GET /api/ingest/{kinds,batches,rejections}`, `GET /api/scenarios`, `POST /api/scenarios/{id}/replay`, `POST /api/admin/{reset,clock}`.
  - Startup: seeds automatically when the database is empty.
- `obs/redact.py`: masks phone numbers and email addresses, truncates text to 40 characters, rounds lat/lon to 3 decimal places.

**Verified** (local and Docker, fresh volume)
- On first start the API seeds itself: 55 baseline rows, 0 rejected, 295 generated rows, 2 provided boundaries plus 6 generated.
- `invalid_ingest.csv` is rejected **6 of 6** through the CLI and through an HTTP upload, with the exact reasons predicted in PLAN §2.3. Six `ingest_reject` JSON log lines appear, and `nrw_ingest_rejections_total` rises by one per reason code.
- Scenarios B and C replay correctly through the API proxy:
  - B: 10 reports plus 1 overlay row.
  - C: 3 sensors and 2 overlays, ingest status `degraded`, and the last-known readings untouched.
- Reset restores the baseline, clock and `ok` status.
- Every replay is idempotent, a second Scenario E replay logs `no_change`, and B then C compose correctly.
- The holdout fill gives BRD-005 378 / 536.8 / 14.2 (estimated) and UTT-011 398 / 402.6 / 11.1.
- No Bangla report text appears in the API logs.

**Decisions**

| # | Decision | Reason |
|---|---|---|
| D7 | Admin endpoints need `X-Admin-Token` only when `ADMIN_TOKEN` is set. If it is empty, demo mode allows them and logs each call. | A one-command demo needs reset and fault controls; production sets a token |
| D8 | A bad `dma_id_hint` on a citizen report is a **warning**: the hint is cleared and R3 resolves the location | One wrong hint shouldn't drop a real complaint |
| D9 | Original rows cannot be overwritten by generated, scenario or upload rows; such rows are rejected as `would_overwrite_original` | PDF §12: keep original rows unchanged |
| D10 | Baseline sensors are created from `pressure_events` with `feed_status=live` and an empty `last_live_at`, meaning they report continuously | The baseline gives no feed timestamps; Scenario C supplies them |
| D11 | Status field renamed from `admin_enabled` to `admin_protected`; `scenarios_applied` added | Clearer meaning |
| D12 | `intent_seed.csv` moves to Phase 3 | It is training data for the R3 model |
| D13 | Replays only move the clock forward, so **reset before each demo**. B and C share the same clock time, so they compose. | Ages must never jump backwards mid-demo |

### 2026-12-04 — Phase 3: Intelligence roles R1–R4 ✅
**Built**
- `roles/base.py`: the common `RoleOutput` contract, plus `run_role`, which applies fault injection, a 10 s timeout and exception isolation. A failed role is `down` for every DMA; the others keep running. Sets `nrw_role_up` and `nrw_role_errors_total`.
- `roles/data.py`: `DataBundle`, a single read of everything up to `AS_OF`. It has no access to validation labels (T9).
- `ml/features.py`: 28-day robust baseline (median and MAD, excluding billing, stale and estimated days); NF, loss, consumption, inflow and NF-share ratios; a one-sided CUSUM on night flow with onset and alarm dates.
- `ml/training.py` and `ml/store.py`, all on CPU:
  - temporal LogisticRegression (4 classes), IsolationForest and hydraulic LogisticRegression, trained on **generated** labels only (237 DMA-days);
  - intent model: char n-gram TF-IDF + LogisticRegression on `datagen/intent_seed.csv` (127 BN/EN/Banglish lines);
  - trained at startup (about 3 s locally, 10 s in the container), saved with joblib to `MODEL_DIR`, reused on restart.
- **R1 temporal:**
  - rule candidates: `billing_artifact`, `physical_loss`, `multi_cause`, `demand_surge`, `recovering`, `normal`;
  - LR hypotheses; IsolationForest anomaly score;
  - confidence × history × data quality (stale and estimated overlays) × freshness, and × 0.8 when rule and model disagree;
  - evidence IDs such as `ev-nf-GUL-014-20251201`.
- **R2 hydraulic:**
  - pressure events (severity × recency × kPa depth), open suspected-leak / pressure-survey WOs (age plus SLA urgency) and the learned NF-share probability; weights renormalised when there is no sensor;
  - a stale feed freezes inputs at `last_live_at` and decays confidence;
  - an offline feed makes R2 `down` for that DMA only.
- **R3 reports NLP:**
  - language detection that fixes wrong labels (T3);
  - location resolution: hint → gazetteer (token-start match, fuzzy ≥ 92) → point-in-polygon → `needs_review`; a bare "Mirpur" is never guessed (T5);
  - place-stripped, negation-aware intent (T19);
  - explicit and similarity dedup, then 2 h incident clustering (T6);
  - credibility- and viral-weighted score;
  - per-report annotations and an unresolved list (F9).
- **R4 impact:** critical sites within 400 m of the centroid or a report cluster; population; SLA urgency; suspected-loss band = loss above baseline ± 1.5σ (physical patterns only); impact multiplier.
- `ranking/crew_optimizer.py`: next step → crew type; daily-repeating shifts with file status for the listed shift; capacity slots; `linear_sum_assignment`. Desk actions get no crew; excavation is never recommended.
- **Ways to see it:**
  - `roles/pipeline.py` (`run_roles`);
  - `GET /api/roles[?dma_id=]`: read-only, includes the crew board;
  - CLI `python -m app.cli train | roles [--full]`;
  - `roles_run` JSON log line.

**Verified** (local and Docker; numbers at the default clock)
- **M3:** all 4 roles give output for all 8 DMAs.
- **Baseline:**
  - GUL `physical_loss`: R1 0.64, CUSUM onset 29 Nov, alarm 30 Nov, NF +18%.
  - MDP `physical_loss`: R1 1.00 (above GUL); **not** multi-cause.
  - All other DMAs are `normal`.
- **History:** DHN 30 Nov → `billing_artifact`; MDP 29 Nov → `demand_surge`; MDP 30 Nov → `physical_loss`.
- **Scenarios:**
  - A: JTR → `billing_artifact`, **including with the flag removed**.
  - D: MDP → `multi_cause`.
  - E: GUL → `recovering`, and R2 falls 0.73 → 0.22 once WO-8831 closes.
  - Holdout: BRD flagged (estimated, so degraded); UTT normal.
- **R2:**
  - Baseline: GUL, MDP and DHN `ok`; the 5 DMAs without a sensor are `degraded`; GUL 0.73, DHN 0.03.
  - Scenario C: GUL degraded and frozen at 14:32Z, with the caveat "20:32 Dhaka", delay 238 min, confidence 0.85 → 0.085. MDP `down` ("offline since 10:05Z"). DHN unchanged.
- **R3:**
  - RPT-1010 and RPT-1020 corrected en → mixed; RPT-1003 corrected mixed → bn.
  - Scenario B: 10 raw → 4 explicit duplicates → 6 unique → **1 incident**. B-0005, B-0007 and B-0009 resolved through the gazetteer. Evidence shows "social 8". Score 0.65 with confidence 0.54 (viral discount), while DHN R1 and R2 stay below 0.3 (the F2 setup).
  - Intent accuracy: **15 of 15** real reports match the hand labels (the seed contains none of them).
  - "Mirpur e pani nai" → `needs_review` ("could be DMA-MDP-007 or DMA-MDP-019"). An unresolved report counts towards no DMA.
- **R4:** GUL clinic 147 m and school 228 m; loss band 32–43 kL/day (PDF example: ~30–45). MDP band ~150. DHN has no band. JTR has a hospital at 143 m.
- **Crews:**
  - Night of 1 Dec: CREW-N1 is recommended for MDP and GUL ("Recommended for CREW-N1 tonight"); a third acoustic item is "Queued — crew capacity full".
  - DHN verify → "control-room call-back"; JTR data review → "NRW analyst desk review"; neither gets a crew.
  - Next morning, CREW-D1 and CREW-D2 are available.
- **Resilience:** `FAULTS=hydraulic` → R2 `down` everywhere while the other roles are unaffected. An exception inside R3 → R3 `down` and everything else `ok`.
- **Safety:** a static scan confirms that roles, features and the crew optimizer never reference validation labels or `ground_truth`. The training set contains no real or holdout rows.
- **Docker:**
  - The model file is saved in the volume.
  - `/api/roles` returns 200 in about 0.25–0.34 s through the proxy.
  - Scenario C via the API gives the same results; reset works.
  - `nrw_role_up` = 1 for all 4 roles.
- **Tests:** 88 local; 81 passed + 7 skipped in the container.

**Found and fixed**
- Place names inside report text swayed the intent model ("Dhanmondi 27 no water" → dirty_water). Fixed by stripping gazetteer aliases before classifying. Added 5 generic "trickle" lines to the seed.
- `backend/.dockerignore` only excluded the top-level `__pycache__`, so Windows `.pyc` files were copied into the image. Changed to `**/` patterns.

**Decisions**

| # | Decision | Reason |
|---|---|---|
| D14 | `multi_cause` needs consumption > +10% (plan said +5%) on top of physical loss | MDP 1 Dec consumption is +7.7% after the heat days and the row is tagged leak-only. Scenario D 3 Dec (+17%) is the real multi-cause case. |
| D15 | R2 measures pressure depth against a nominal 150 kPa network reference | The pack has no per-DMA typical pressure; only 3 events exist |
| D16 | Crew shifts repeat daily. The file status applies to the listed shift only; `off_shift` means "not on shift at load time"; other instances default to available | Lets the crew board work after the clock moves (Scenarios A, D, E) |
| D17 | Models are trained only on `validation_labels.source == "generated"`. Real tags and the holdout are evaluation-only. | Honest validation (PLAN 4.2 and 8.3); T9 |
| D18 | `run_roles` accepts an injected model bundle; tests train once per session | Keeps the suite fast (about 1 min) |
| D19 | `GET /api/roles` computes on demand and persists nothing. R3 annotations are written to `citizen_reports` in the Phase 4 recompute. | A GET must not change state |
| D20 | An ongoing pressure event (no `ts_end`) counts as current (age 0) | PE-4401 is "ongoing since 14:00Z" in the PDF example |

### 2026-12-04 — Phase 4: Fusion, ranking, explanation ✅
**Built**
- `fusion/policy.py`: rules **F1–F10** and the §7.4 confidence formula with every cap.
  - Each decision records the rule IDs that fired, the adjusted role scores, renormalised weights, confidence drivers, caveats, disagreements, alternatives, "humans decide" points, data ages and the next safe step (§7.5).
  - The contract guard stays: never `high` while any input is degraded or down.
- `ranking/learned.py`: a `HistGradientBoostingClassifier` (monotonic constraints, NaN for missing roles) that gives P(actionable physical loss).
  - Trained at startup inside the model bundle (`models-1.1`), on 237 generated days × 8 simulated co-signal draws = 1,896 rows.
  - Fallback MCDA (`policy.mcda_priority`) and F10 apply on `FAULTS=ranker`, on a missing model, on an exception, or after a 2 s timeout.
- `explain/templates_en.py`: the §7.6 card; every evidence line cites its ID.
- `explain/templates_bn.py`: Bangla alert (Bangla digits, the plan's phrases, and a report-only template for F2) plus a Banglish alert. Template text only.
- `fusion/recompute.py`: roles → fusion → ranker → crew optimizer → explainer, then:
  - validated `QueueResponse`;
  - snapshot (also stores role status, explanations, fusion records, crew plan and unresolved reports);
  - R3 annotations written to `citizen_reports` (**O8**);
  - `fusion_run` and `fusion_decision` events and JSON logs;
  - metrics (`nrw_fusion_*`, `nrw_ranker_fallback`, `nrw_review_required_items`, `nrw_dma_data_age_seconds`);
  - only the last 200 snapshots are kept.
- **Triggers (O4):**
  - startup (after the model warm-up), scenario replay, accepted upload, reset, clock change, `POST /api/recompute`, and CLI ingest, scenario and reset;
  - concurrent triggers coalesce into one extra run;
  - a fully rejected file does not recompute.
- **New endpoints:**
  - `GET /api/queue/{dma_id}/explanation`
  - `GET /api/reports/unresolved` (F9)
  - `POST /api/recompute`
- **UI (O1):** the mock fallback is removed. The UI shows an honest "no snapshot yet" state and an F10 banner when the fallback ranker is in use.
- README "Main API" table.

**Verified** (§6.4 acceptance table, local and Docker)

| Scenario | Result |
|---|---|
| Baseline | **MDP-007 #1, GUL-014 #2** (priority 104.5 / 103.1, both F1, CREW-N1 recommended for both, "Send CREW-N1 here or to DMA-MDP-007 first") |
| A | JTR `billing_artifact`, F3, R1 contribution zeroed, consumption +38% / inflow flat / loss −150 in the evidence, physical-loss p ≤ 0.2, data review, no crew, review required, rank not raised |
| B | DHN F2 `report_driven_suspicion`, R3 capped 0.65 → 0.50, confidence 0.50, review required, verify first (call-back), no crew, rank #3 below MDP and GUL. Alternatives: report noise, supply interruption, physical loss |
| C | Ingest `degraded`. GUL F4, confidence **medium** 0.47, R2 frozen at 14:32Z, caveat "20:32 Dhaka", metrics `ts` still 00:00Z, review required, acoustic survey with CREW-N1. MDP F4 + F5, confidence **low** 0.43, R2 down "offline since 10:05Z", check feed. DHN unchanged |
| D | MDP #1, F6 `multi_cause`, narrative "Consumption +15% … night flow +60% … +157 kL/day … demand share not counted", band 155–158, acoustic survey |
| E | GUL F8 `recovering`, priority 103 → 3, rank below MDP, monitor for 48 h, no review |
| Holdout | BRD `physical_loss` rises to #3 (F4, estimated); UTT normal |
| B + C | Both sets of effects together |
| Faults | `hydraulic` → F7 on every item, confidence ≤ 0.74, review required, MDP/GUL order kept. `ranker` (or an exception) → `fallback-mcda-1.0`, F10 everywhere |

- **Safety:** no `high` band on any degraded input across 7 scenario and fault combinations; no excavation ever recommended. The banned-words scan covers templates, roles, fusion, the crew optimizer, the frontend and the generated text.
- **GUL card under C** matches the PDF example: "Rank #2 | Confidence: MEDIUM | REVIEW REQUIRED", cited `ev-*` IDs that all exist, "clinic 147 m", "pop 42,000", "CREW-N1", "20:32 Dhaka". The Bangla alert reads "বেড়িবাঁধ … ১৮% বেশি … ৩ ঘণ্টা ৫৮ মিনিট দেরি … আস্থা মাঝারি", with no ASCII digits apart from the DMA ID.
- **Docker:**
  - The `models-1.0` file was replaced by an automatic retrain to `models-1.1` (10 s).
  - The startup snapshot puts MDP, GUL and JTR on top.
  - Reset → B → C through the :8080 proxy gives the expected queue.
  - `GET /api/queue` answers in 13 ms (served from the snapshot).
  - The `fusion_decision` log line for DHN carries `["F2"]`.
  - Metrics are exposed; the web UI returns 200.
- **Tests:** 117 local; 110 passed + 7 skipped in the container.

**Found and fixed**
- **Ranker saturation.** P = 0.999 for both leaks, so impact alone set the order (GUL above MDP despite 4× less water). Fixed with the evidence-weighted priority (D24).
- **Stale scored worse than offline.** GUL in C (stale) came out at 0.29 while MDP (offline) got 0.36. The stale R2 confidence hit its 0.1 floor, and the agreement term treated GUL's weaker reports as conflict. Recalibrated (D21, D25).
- **Place names in intent classification:** fixed in Phase 3. Here: an en dash in the R2 evidence (ASCII now), a doubled "তাই" in the Bangla F2 alert, and a test path that assumed the repo layout inside the container.

**Decisions**

| # | Decision | Reason |
|---|---|---|
| D21 | Agreement uses only roles with a signal (score ≥ 0.1) and ignores spread up to 0.3 | An underground leak with no reports is not a disagreement; weaker supporting evidence is not a conflict |
| D22 | Ranker training: each generated day ×8 with simulated pressure, WO, report and missing-role signals (seed 2026); leak days get support more often, ordinary days get noise including floods | The generated history has metrics only; without this the ranker would ignore R2 and R3 |
| D23 | Recompute runs synchronously after the triggering request; concurrent triggers coalesce into one more run | Deterministic demo and tests: the queue is fresh when the replay call returns (~0.3 s) |
| D24 | Learned priority = `100 · evidence · impact · (0.15 + 0.85·P)` | P saturates near 1 for every clear leak; evidence keeps signal strength in the order; non-actionable items keep a small, ordered residual |
| D25 | R1 quality: stale 0.7, estimated 0.85. Stale R2 confidence floor 0.3. | Frozen last-known inputs carry some information; offline carries none. Keeps stale above offline, as F4/F5 intend |
| D26 | `check_feed` uses an acoustic crew | Plan §7.5 table ("check the feed, then an acoustic survey") |
| D27 | Startup recompute runs only when `SEED_ON_START=true` (the default in compose) | Tests control recompute explicitly; production always starts with a fresh snapshot for the current clock and faults |

### 2026-12-04 — Real-browser check of the operator UI ✅

**How it was tested**
- Claude in Chrome was not connected, so the UI was driven in **Microsoft Edge** (headless, Playwright `channel: "msedge"`). The script was kept outside the repo, in the session scratchpad.
- Steps: open `:8080`; reset; replay B, C, D and E through the API. After each step the script waited for the new snapshot and then for the UI's own 5 s poll (no reload). Each state was screenshotted, the rows were dumped as text, and the page was checked at 1280 px for horizontal overflow.
- Results:
  - The queue renders live data and updates on its own after every replay.
  - 0 console errors, 0 failed requests, 0 HTTP errors.
  - No horizontal overflow at 1280 px.
  - The ranking matches the Phase 4 results (baseline MDP / GUL; B DHN F2 #3; C GUL F4 0.47 and MDP F4+F5 0.43 `check_feed`; D MDP F6; E GUL F8).

**Found and fixed (frontend only)**
- **False "degraded" rows.** At baseline, 5 of 8 DMAs were hatched with "⏱ pressure —" only because they have no pressure sensor. "No pressure sensor" is now a neutral structural state (hollow dot, no hatching). A row is hatched only when live data is late, frozen or missing (`hasLiveDataIssue`).
- **Offline feed showed as "—".** The Data age column now shows the pressure state: *offline* (red), *stale Xh Ym* since the frozen time (amber), *no pressure sensor*, or age. It also shows **metrics age**, amber when the reading is over 30 h old or R1 is degraded. Before this, the age of the metrics feed was not shown at all.
- **Only 1 caveat was shown**, so MDP's offline caveat was hidden under C. The column now shows up to 2 caveats, each clamped to 3 lines with the full text on hover, plus "+N more" with the rest in a tooltip.
- **Columns jumped** between snapshots (auto table layout). Column widths are now fixed.
- **Factor bar had no key.** Added a legend (R1, R2, R3 colours; hatched = degraded; ×N = impact). The bar's tooltip now includes each role's note.
- Typecheck is clean. The web image was rebuilt and the check was re-run: same queue, 0 problems. The stack was reset to the baseline afterwards.

**Second pass in real Google Chrome 153** (`C:\Program Files (x86)\Google\Chrome`, driven by Playwright with a temporary profile; the Claude in Chrome extension tools were not loaded in this session)
- The full sweep reset → B → C → D → E → reset gave the same queue as in Edge: 0 console errors, 0 failed requests, live updates without a reload, no overflow at 1280 px.
- **Role switcher:** choosing "Crew / leak detection lead" sends `X-Actor-Role: crew_lead` / `X-Actor: Crew lead N1` on the next poll and survives a reload.
- The factor-bar tooltip shows each role's score × weight and its note.
- **API outage test** (stop api, then `up --force-recreate api`):
  - **Bug: nginx pinned the api IP at startup.** With the api stopped, proxied requests hung for **60 s** and then returned a 504, so the UI showed no outage for a minute. A recreated api on a new IP would never have been reached again.
    - Fixed in `frontend/nginx.conf`: Docker DNS `resolver 127.0.0.11 valid=10s` with a variable `proxy_pass`, and `proxy_connect_timeout 3s`.
    - Backstop in `client.ts`: an 8 s `AbortSignal.timeout` on every fetch.
  - **Bug: the outage view looked healthy.** The R1–R4 pills stayed green, and the banner didn't say how old the data was.
    - The pills now turn grey ("unknown (API unreachable)") and the queue is faded.
    - The banner reads "showing the last known queue, received at HH:MM:SS (browser time). Do not act on it without checking."
  - After the fixes the outage banner appears in about 10 s (5 s poll + 3 s connect timeout + 1 retry). The page recovers by itself after the api is recreated.
- Typecheck is clean, `nginx -t` passes, and the web image was rebuilt. The stack was reset to the baseline afterwards.

**Observations (not changed)**
- After D moves the clock forward 35.5 h, every DMA without new metrics is (correctly) REVIEW REQUIRED, because its metrics are 54 h old. This is right, but busy for the demo; see O15.
- DHN's live pressure sensor shows "0m" at any clock, because a live sensor is treated as current. See O15.

### 2026-12-04 — Phase 5: Case workflow ✅

**Built**
- `app/cases/state_machine.py`: the §6.3 lifecycle as pure rules (role per action, allowed source statuses, required fields, reason and resolution codes) plus `allowed_actions(status, role)` for the UI's buttons. The `system` role can never take a human action, so no case reaches `assigned` without a human.
- `app/cases/service.py`:
  - **Auto-open (5.2).** After each fusion run, a case is opened in status `new` with **no owner** when priority ≥ 30 or the DMA has an open work order. Opening a case is not a dispatch.
    - The case links its open WOs and the reports R3 resolved to the DMA.
    - Each opening writes an audit row: actor `system:fusion`, the snapshot id, and the reasons.
    - There is only one active case per DMA.
  - **Transitions with audit (5.3).** Every change appends one `case_audit` row: actor, role, simulated time, from → to, note, override flag, snapshot id, policy version and details. Each change also emits a `case_transition` event, a log line (note length only, no text) and `nrw_case_transitions_total{from,to}`.
  - **Overrides.** Assigning an item that is REVIEW REQUIRED, or a crew other than the recommended one, needs an `override_reason`. Without it the API answers *"Low confidence or a deviation from the recommendation - human review required. The system will not dispatch automatically."*
  - **Warnings, not blocks.** A crew that is off shift or busy, or of the wrong type, draws a warning; the human still decides.
  - **WO sync (5.4).** A work-order update ingested through the platform writes to the linked case's audit as `system:wo_sync`, with the changes, source, batch and the preserved owner and assignee. A closure closes the case and carries over `closed_at` and `resolution_code`.
  - **False positives (5.5).** Stored as `resolution_code = false_positive:<reason>`. `GET /api/cases/stats` counts them by reason, for VALIDATION.md.
  - **Audit export (5.6).** CSV or JSON download. Free text is protected against CSV formula injection.
- `app/api/cases.py`:
  - `GET/POST /api/cases`, `GET /api/cases/{id}` (includes the audit and the caller's allowed actions), `POST /api/cases/{id}/transition`, `GET /api/cases/stats`, `GET /api/audit/export`.
  - The actor comes from the `X-Actor` / `X-Actor-Role` headers: missing → 400, unknown or `system` role → 403, wrong status → 409, missing fields → 422.
- **Crew capacity respects real commitments.** Cases that are assigned, acknowledged or in progress hold a slot of their crew until they close. The DMA keeps showing its assigned crew. After Scenario E closes the GUL case, CREW-N1's slot is free again (plan §6.4 E).
- `GET /api/queue` reads case references live, because cases change between fusion runs. The snapshot also stores the refs as they were when it was built.
- **UI.** The Case column shows a status chip, the owner (or "unassigned") and the assigned crew. The full cases screen comes in Phase 6.5.

**Verified**
- **Tests:** `tests/test_cases.py` has 11 tests:
  - state machine rules and refusals;
  - auto-open set, audit and no duplicates;
  - the done-when GUL flow and both export formats;
  - the full lifecycle with escalation and reassignment;
  - header and role guards (refusals write nothing);
  - overrides and warnings;
  - no `assigned` row without a human actor;
  - false positive, stats and no reopen;
  - manual open;
  - Scenario E WO sync;
  - crew slots held by commitments.
- Totals: 128 local; 121 passed + 7 skipped in the container. All earlier tests still pass.
- **Live through the :8080 proxy:**
  - reset auto-opened CASE-0001…0004 for MDP, GUL, JTR and DHN, all `new` and unowned;
  - the coordinator assigned CASE-0002 (GUL) to CREW-N1 (`crew_lead_night`, acoustic survey) and the crew lead acknowledged;
  - the audit shows 3 rows and the CSV downloads as an attachment;
  - a crew lead trying to assign got 403;
  - replaying C then E closed the case: `system:wo_sync`, `wo_closed`, acknowledged → closed, `leak_repaired`, `closed_at` 20:15Z, owner kept;
  - GUL dropped to priority 3.1 and was not reopened.
- Checked in Chrome at 1366 px: case chips render, 0 console errors. The stack was reset to the baseline afterwards.

**Decisions**

| # | Decision | Reason |
|---|---|---|
| D28 | Auto-open threshold: priority ≥ 30, or an open WO. A DMA whose last case is closed gets a new case only for (a) a new open WO, (b) **after a repair** (any closure that is not a false positive): metrics that arrived after the close still at or above the threshold, or (c) priority ≥ 1.25 × its value at close. | On the demo data leaks score 90–105 and everything else < 5. Without a rule, a case an analyst just closed as a false positive would reopen on the next fusion run. Rule (b) came from the browser test: a repair that did not hold must not leave the #1 item without a case. A false positive is not reopened by the same signal level, because the analyst already judged it. |
| D29 | A WO closure closes the linked case from **any** open status, not only `assigned` / `in_progress` as drawn in §6.3. | Flow 1 has the case `acknowledged` when Scenario E closes WO-8831. The field work is done whatever the case status says. The transition is audited with its source. |
| D30 | Committed cases (assigned, acknowledged, in progress) hold a crew slot in the optimizer. | Recommendations must not double-book a crew a human already sent. This also makes "CREW-N1 has a free slot" after E true. |
| D31 | Every successful transition triggers a (coalesced) fusion run. | Crew commitments change the recommendations. A run takes about 0.2–0.3 s, and the queue stays consistent. |
| D32 | Overrides: assigning a REVIEW REQUIRED item **or** a crew other than the recommended one needs `override_reason`. An off-shift or wrong-type crew only draws a warning. | Plan 5.1/5.3: reasons are required for overrides. The human stays in charge, and the system explains rather than blocks. |

**Full live + browser verification** (after the user's rule "no step is finished until fully tested, including a real browser")
- `e2e/phase5_cases.mjs` (Playwright driving real Chrome 153, through the :8080 proxy, UI open the whole time) runs 92 checks in 15 sections:
  1. reset and auto-open;
  2. 9 refusal cases that write no audit;
  3. the GUL done-when flow (assign → acknowledge → start);
  4. override with Scenario B;
  5. crew capacity full;
  6. escalation (with a CSV-injection note) releasing a slot, then reassignment;
  7. the MDP full lifecycle up to close;
  8. analyst false positive and stats;
  9. manual open;
  10. C then E: WO sync closes GUL;
  - 10b. D reopens MDP after a repair that did not hold;
  11. CSV and JSON exports **downloaded by Chrome**: same 20 rows, columns, injection neutralised, every action present, no system assignment;
  12. Prometheus counters;
  13. `docker compose restart api`: cases and audit persist, no duplicates, UI recovers, only the expected 502s while the API was down;
  14. reset back to the baseline.
- Every UI change was checked in the page without a reload (the UI's 5 s poll). Result: **92 passed, 0 failed, 0 console errors**, on two consecutive runs.

**Found and fixed during that run**
- **Reopen gap (D28 revised).** A case closed as `leak_repaired` while the data still showed the loss left the #1 item (MDP, priority 95) with no active case, for good. It now reopens when metrics newer than the close still put it at or above the threshold. Unit tests cover both branches: a repair that did not hold reopens; a false positive is not reopened by the same signal level.
- **Misleading crew line in the queue.** When capacity was full the UI said "No crew", and an area already assigned still said "Recommend CREW-N1". It now shows "Queued – crew capacity full this shift" (red), "Assigned → CREW-N1 (status)", "Recommend …", or "No crew needed" for desk actions.
- **Two test-harness mistakes**, not app bugs: an off-by-one expected row count, and the 502s during the deliberate restart, which are now expected only inside that window.

**Not testable in the browser yet (at Phase 5):** case actions from UI buttons. Now covered by `e2e/phase6_ui.mjs` (Phase 6).

**Open items from this phase:** see O16 (crew leads can act on any crew's case: role check only, a demo simplification).

### 2026-12-04 — Phase 6: Operator UI ✅

**Built**
- **Backend support.**
  - `app/faults.py`: runtime faults stored in `app_state`, combined with the `FAULTS` env var. Switchable: temporal, hydraulic, reports, impact, ranker. Reset clears them.
  - `GET/POST /api/admin/faults` (POST needs the admin token when one is set, and triggers a recompute).
  - `GET /api/dma/{id}`: 35-day series, R1 baseline band (median ± 2σ over clean days), reports, WOs, pressure events, sensors.
  - `GET /api/crews`: shift status now, cases held.
  - `GET /api/map`: polygons with priority, sites, report clusters from the snapshot, unresolved reports.
  - The recompute payload now carries `report_points`.
  - 9 tests in `tests/test_ui_api.py`.
- **App shell (6.1).**
  - Tabs: Queue / Map / Cases / Data & scenarios / Admin. A small history-API router (`src/router.ts`); nginx already serves `index.html` for every path.
  - The role switcher moved into the tab row, so the system bar stays on one line at 1366 px even with the red "Fallback ranker — manual review" pill.
- **Queue (6.2).**
  - Rows are clickable and keyboard-focusable and open the drawer.
  - The factor bar says "R2 unavailable" for a role that is down.
  - Data age says "R2 unavailable" (role fault, F7) or "pressure offline" (feed offline, F5) instead of treating both as a sensor problem.
- **Evidence drawer (6.3).**
  - Card in EN / বাংলা / Banglish.
  - Night-flow and apparent-loss sparklines with the baseline band and median; flagged days are hollow, the latest day is red when outside the band.
  - Rules fired with their meaning; disagreements, caveats, alternatives (bars), humans decide.
  - Evidence IDs with Dhaka time and age; impact; WOs, pressure feed, reports.
  - "Open a case" (coordinator or analyst).
  - It opens through `?dma=` (deep links and Back work) and sits below the header, so AS OF, role health and the role switcher stay visible.
- **Map (6.4).** react-leaflet and OSM tiles (`VITE_TILE_URL` overrides):
  - polygons coloured by priority, dashed when approximate, with rank labels;
  - 400 m site rings, report clusters, grey F9 markers; a layer toggle;
  - click opens the drawer;
  - fits all DMAs plus unresolved reports;
  - if a tile fails it shows the polygons only, with a note.
- **Cases (6.5, 6.8).**
  - List with status filters and FP feedback; detail with facts and current queue state.
  - Action buttons = the API's `allowed_actions` for the current role, each with its form:
    - assign: crew list with shift and load, defaulting to the recommendation; next step; override reason when needed; off-shift warning;
    - resolve: code; false positive: reason + required note; escalate: required note.
  - In-page confirmation dialog: "Low confidence — human review required. The system will not dispatch automatically." Cancel and Esc write nothing.
  - Audit timeline (override marked); CSV / JSON export, all or one case.
- **Data & scenarios (6.6).** Replay A–E and holdout with an applied state; Reset to baseline (confirmation dialog); upload by kind; recent batches; rejected rows with reasons.
- **Admin (6.7).**
  - Fault switches (env faults locked; db shown as a stretch item, not built); clear; recompute.
  - Admin token in `sessionStorage` only; a 401 tells the user to set it.
  - Versions panel.

**Decisions**
- **D33.** The evidence drawer is driven by the `?dma=` query parameter, not component state, so a DMA can be linked and Back closes it.
- **D34.** Confirmations (override assign, reset) are in-page dialogs, never `window.confirm`, which blocks the page and browser automation.
- **D35.** Runtime faults live in the database (`app_state`) and are combined with `FAULTS=`. Env faults cannot be switched off from the UI.
- **D36.** The basemap is public OSM tiles by default. The map must work without them: polygons and markers are vector layers drawn from our own data.
- **D37.** Reset clears rows in one transaction instead of dropping tables (see the fix below).

**Verified (stack rebuilt, real Chrome 153, 1366×768, through :8080)**
- `e2e/phase6_ui.mjs`, **157/157**, every step by clicks:
  1. shell: tabs, clock in Dhaka and UTC, pills, versions, no horizontal scroll;
  2. queue: columns, API order, bars, badges, ages;
  3. drawer: URL, highlight, all three languages, sparklines with the band, rules = API, evidence IDs = API, context, Esc, deep link, Back, unknown DMA;
  4. cases list, filters and empty state; coordinator assign, defaults, override field for an off-recommendation crew, off-shift warning;
  5. role switch: crew lead acknowledge / start / resolve (escalate needs a note); coordinator close; 6-step timeline;
  6. replay B by button, then DHN REVIEW REQUIRED: override reason required, dialog text exact, Cancel and Esc write nothing, confirm gives `override=true`; crew lead escalates;
  7. analyst false positive and the feedback count;
  8. CSV, JSON and per-case exports downloaded by clicking;
  9. replay C, then upload `invalid_ingest.csv`: 0/6 accepted, 6 rejections listed with reasons; hatched rows never HIGH;
  10. hydraulic fault: red R2 pill, "R2 unavailable" in all 8 bars, F7; ranker fault: fallback pill and banner, 8 × REVIEW REQUIRED, no HIGH; clear; recompute;
  11. map: 8 polygons, 6 dashed, colours, sites, clusters, click opens the drawer, layer toggle, tiles blocked → note and polygons still drawn;
  12. every page fits 1366 px;
  13. API stopped on the Cases page: banner and grey pills, then recovery;
  14. Reset by button: Cancel keeps state; confirm gives the baseline.
- `e2e/phase6_admin_token.mjs`, **14/14**: the api restarted with a random token. The UI refuses fault switch and reset with a clear message, the checkbox reverts, and nothing changes. With the token entered, the actions work; the token sits in sessionStorage only; then the api is back in demo mode.
- `e2e/phase6_map_f9.mjs`, **7/7**: a synthetic report with no DMA uploaded through the UI is unresolved, gets a grey marker inside the visible map, and all DMAs stay in view.
- Phase 5 regression **92/92**. Backend **139** local, **132 + 7 skipped** in the container. Every screenshot was reviewed by eye (`e2e/results/phase6_*.png`).

**Found and fixed during testing**
- **Reset race (real bug, from Phase 2).** `reset` dropped and recreated the tables, so a UI poll during a reset got HTTP 500 "no such table: cases" (seen in Chrome). It now deletes rows in one transaction. The regression test `test_reads_during_reset_never_fail` fails on the old code and passes now.
- **Missing success message.** After an action that leaves the role with no further actions (resolve, close, escalate, false positive), the success message was not shown. Fixed.
- **Map.** The initial fit ran before layout, leaving the view zoomed out to the whole region; it now fits after mount, with fractional zoom. The F9 marker was off-screen; bounds now include unresolved reports. Rank labels were added, because 500 m squares are small at city zoom.
- **Layout and wording.**
  - The drawer covered the system bar.
  - The system bar wrapped at 1366 px in fallback mode.
  - "pressure offline" was shown for a role fault.
  - The fault checkboxes lagged the click (now optimistic).
  - The form hints sat on their own lines, and the dialog title repeated its own body text.
- **Test-harness mistakes, not app bugs:** a missing role header on a cross-check, non-exact button names, CSS-uppercased text, and 6 scenarios (holdout included), not 5.

**Not tested:** the database read-only switch (6.7 stretch / plan 7.6), which is not built. The UI shows it as "not built".

---

### 2026-12-04 — Phase 7: Resilience and observability ✅

**Built**
- **Fault modes (7.1).**
  - `FAULTS=` and `POST /api/admin/faults` accept `name` (switched off), `name:error` (the role raises) and `name:slow` (the role sleeps past its timeout), for temporal, hydraulic, reports, impact and ranker. Each component takes at most one mode.
  - `db` is separate: it is set by `FAULTS=db` or by `POST /api/admin/db-fault` and kept in memory, because a database fault cannot be stored in the database.
- **Timeouts and circuit breakers (7.1).**
  - The breaker lives in `app/resilience.py`, and `run_role` wraps every role call. The timeout is `ROLE_TIMEOUT_S` (5 s); the ranker gets 2 s.
  - After 3 failures in a row the breaker opens and the role is skipped, with the note "circuit open after N failures (…); next trial in about Xs".
  - After the cooldown (30 s, doubling after each failed trial, max 120 s) a half-open trial runs. Success closes the breaker.
  - A timer schedules that trial recompute, so recovery needs no click.
  - Breaker state appears in `/api/system/status`, the Admin table, a ⚡ on the system-bar pill and `nrw_circuit_open{name}`.
- **Fallbacks (7.2, per §6.5).**
  - A role that is down, erroring or open: its weight is renormalised (F7), confidence drops, and "R2 unavailable" is shown.
  - Ranker error or timeout: MCDA fallback, every item REVIEW REQUIRED (F10), and a `ranker_fallback` warning with the reason.
  - Impact down: multiplier 1.0 with a caveat.
- **Database fault (7.6 stretch).** `app/dbguard.py`:
  - A middleware keeps the last good JSON answer of every GET; the queue and status also go to `last_snapshot.json` next to the database.
  - On a database error, it answers from that cache with a `read_only` block (`cached_at`, `cached_at_dhaka`, reason, `retry_in_s`) and an `X-NRW-Read-Only` header. It forces `allowed_actions` to `[]` and refuses every change with 503 `{"code": "read_only"}`.
  - Errors that trigger it: a real `OperationalError`, or the injected fault, which fails every SQL statement through `before_cursor_execute`.
  - Its own breaker backs off from 1 s to 30 s.
  - UI: a red banner "Read-only — database unavailable. Showing data cached at HH:MM Dhaka…" and a "DB read-only" pill. Case actions, "Open a case", uploads, replays, reset and the role switches are disabled with a hint.
- **Structured logs (7.3).**
  - All 8 plan events, plus `circuit_open` / `circuit_half_open` / `circuit_closed`, `db_unavailable` / `db_recovered` and `breaker_trial_scheduled`.
  - `app/obs/redact.py` is a structlog processor, so it covers every event:
    - free-text keys (`text`, `notes`, `note`, `body_text`, `report_text`) become `[redacted N chars]`;
    - phones (`01[3-9]\d{8}`, `+880…`) and e-mails are masked in any string;
    - `lat` / `lon` are rounded to 3 decimals, recursively.
- **Metrics (7.4).**
  - Every metric in the plan list, plus `nrw_circuit_open{name}`, `nrw_db_read_only` and `nrw_cached_responses_total{route}`.
  - Case-transition labels are `from_status` / `to_status`.
- **Grafana (7.5).**
  - `ops/grafana/build_dashboard.py` generates `nrw-overview.json` (15 panels, 5 s refresh). It is the Grafana home dashboard.
  - Stat panels: ranker, database (OK / READ-ONLY), open breakers, REVIEW REQUIRED, snapshot age, requests/s.
  - Request rate by route, p50/p95, error rate (5xx share and 4xx/5xx per status), ingest accepted vs rejected, role health and breakers (state timeline), data age per DMA, REVIEW REQUIRED over time, case transitions (table), fusion duration and runs.
- **Tests:** `tests/test_resilience.py`, 12 tests:
  - the breaker unit and the role-error open/recover cycle;
  - the automatic trial, slow-role timeout, and ranker error fallback with its log line;
  - fault-mode validation (API and env);
  - DB fault: cached reads, refused writes, and route labels in metrics; the snapshot file after a restart; a real DB error backs off and recovers;
  - switching the DB fault off always logs `db_recovered`;
  - log redaction and metrics exposure.
  - 5/5 stable runs.
- **e2e:** `e2e/phase7_resilience.mjs` (`npm run phase7`), plus the fixture `e2e/fixtures/pii_report.csv`, which has a synthetic phone number and e-mail and an invalid row.

**Decisions**
- **D38.** Three fault modes. "Switched off" tests the planned F7 path. "Raises" and "times out" test the real failure path through the timeout and the breaker. Each component takes at most one mode, so a fault is always clear about what it does.
- **D39.** Breakers run on real monotonic time, not the simulated `AS_OF` clock: they protect the running process, not the data. A timer runs the half-open trial, so the demo recovers without a click.
- **D40.** Read-only mode is an in-process cache of the last good GET answers plus a snapshot file, not a replica database. It needs no extra infrastructure, survives an api restart (queue and status), and is honest: every answer says when it was cached. Writes are refused, never queued, so no change is applied later without a human seeing it.
- **D41.** PII redaction is one structlog processor, not code at each call site, so a new log call cannot leak report text, phones, e-mails or exact coordinates.
- **D42.** The Grafana dashboard is generated from a Python script, so changes are small reviewable diffs rather than hand-edited JSON.

**Verified (stack rebuilt, real Chrome 153, 1366×768, through :8080)**
- `e2e/phase7_resilience.mjs` **105/105**, 0 console errors:
  0. baseline: 5 breakers closed, db ok, Admin shows 5 components and db with the four modes;
  1. **done-when:** hydraulic switched off → "R2 unavailable" in all 8 rows and a red R2 pill. It was visible 9 ms after opening the queue (the UI polls every 5 s);
  2. `hydraulic:error`: 2 failures keep the breaker closed, and the 3rd opens it. The Admin row shows "breaker OPEN · trial in N s", the pill shows ⚡, and Prometheus `nrw_circuit_open{hydraulic}=1`. While open, the role is skipped (note "circuit open"), F7 applies and every item is REVIEW REQUIRED; the drawer explains it. After the fault is cleared the role stays down until the trial, then **recovered by itself 26 s later** with no click;
  3. `ranker:slow`: fallback ranker, pill and banner. One failure is below the threshold, so the learned ranker is back on the next run. `impact:slow` times out after 5 s, giving R4 down, then back;
  4. **database fault from the Admin switch:**
     - the read-only banner appears within one refresh, with "cached at HH:MM Dhaka", and the DB read-only pill shows;
     - the role switches are disabled and the queue still shows 8 cached rows, with no "API unreachable" banner;
     - the case page has no action buttons; replay and reset are disabled;
     - the API refuses an assign with 503 `read_only`, counted under its route;
     - Prometheus `nrw_db_read_only=1`, and Grafana's Database stat shows READ-ONLY;
     - switching it off removes the banner within one refresh and brings the actions back; the refused assign wrote nothing;
  5. **`FAULTS=db` at startup:** after the api restart the memory cache is empty. The queue (8 items) comes from `last_snapshot.json` with `read_only`, and the UI shows the banner and the queue. Then a normal restart;
  6. **logs:** all 8 plan events plus the circuit, DB and `http_request` events are present, and every line is JSON. After uploading the PII fixture and replaying E, the logs contain no phone number, no e-mail, no report text and no lat/lon with more than 3 decimals. `ranker_fallback` is a warning with a reason;
  7. **Grafana:** 15 panels provisioned, and every query of every panel returns data from Prometheus. The dashboard renders with no "No data" panel and is the Grafana home.
- **Live, headed and slowed run** (`HEADED=1 SLOWMO=300 npm run phase7`, a visible Chrome window): 105/105, 0 console errors from the UI. The queue showed the R2 gap 6 ms after opening; the breaker recovered 27 s after clearing. This run found the `db_recovered` bug below. Console errors now carry the failing URL. The two 404s in one slowed run were not URL-tagged then; the URL-tagged rerun shows only Grafana's own page errors and none from the UI. `lib.mjs` takes `SLOWMO=<ms>`.
- Regressions on the final build: `phase6_ui` 164/164 (the total varies with the number of expected outage console lines), `phase6_admin_token` 14/14, `phase6_map_f9` 7/7, `phase5_cases` 92/92, all with 0 unexpected console errors. Phase 7 was re-run after the last web change: 105/105 (recovery 23 s after clearing).
- Backend **151** local, **144 + 7 skipped** in the container.
- Screenshots reviewed by eye (`e2e/results/phase7_*.png`): Admin fault table, the R2 gap in the queue, breaker ⚡ and drawer caveat, read-only Admin, read-only case page, Grafana READ-ONLY, snapshot queue after the restart, full Grafana dashboard.

**Found and fixed during testing**
- **Metrics mislabelled in read-only mode (real bug).** Guarded answers (cached GETs, 503 refusals) never reach the router, so they were all counted as `route="unmatched"`. `observe` now resolves the route template itself; there is a regression assertion in `test_db_fault_serves_cached_reads_and_refuses_writes` and an e2e Prometheus check.
- **`db_recovered` was logged only by luck (found in the live, slowed browser run).**
  - Switching the fault off reset the breaker to closed, and the guard logs a recovery only when it sees a success while the breaker is not closed. The fast runs passed only because a poll in flight failed after the reset and reopened the breaker.
  - Now the switch logs `db_recovered` (reason "fault switched off"), once per switch-off. An injected error from a request that started before the switch-off no longer reopens the breaker.
  - The regression test is `test_db_fault_switch_off_always_logs_recovery`.
  - The cached-response counter used the raw path as its label, for example `/api/cases/CASE-0004`. It now uses the route template, through a shared helper `app/obs/routes.py`.
- **Injected DB error not caught.** A `sqlite3.OperationalError` raised in `before_cursor_execute` is not wrapped by SQLAlchemy; the guard catches both types.
- **Outage pills lagged the banner (found by the Phase 6 regression).** The "API unreachable" banner used `status.isError || queue.isError`, but the role pills used only `status.isError`. If the queue poll failed first, the banner said the API was down while the pills were still green. Both now use the same signal.
- **Admin "Fault db" checkbox flipped back while the request was in flight.** react-query's `isPending` and `variables` update one render late, so the controlled checkbox briefly showed the old value (Playwright: "Clicking the checkbox did not change its state"). It now uses local state set in the click handler.
- **Grafana.**
  - Error rate was empty with no 5xx (`or vector(0)`).
  - The axis ran to 10000% when every value was 0 (soft max 5% and 0.5 req/s).
  - The case-transitions bar gauge hid the name when there was only one transition type; it is now a table.
- **Flaky tests.** A coalesced recompute raced with the breaker-trial timer. The test helper now waits for the recompute lock instead of re-requesting.
- **Test-harness mistakes, not app bugs.**
  - The api restart in section 5 recreates the container, which drops its logs and resets counters. The script now keeps the logs from before the restart and polls Prometheus (5 s scrape).
  - An escaped newline in a patched script.

**Not tested:** a real disk failure under the database (only SQL errors, injected or real `OperationalError`, are exercised). The breaker on R1 and R3 with `:error` / `:slow` is covered by the unit tests (it is the same wrapper), not separately in the browser.

**Open items from this phase:** O19.

---

## Open items

| # | Item | Owner phase | Status |
|---|---|---|---|
| O1 | Remove the UI mock fallback once real snapshots exist | Phase 4 | **done** (Phase 4) |
| O2 | Decide who owns Tracks A, B and C | Team (0.4) | open |
| O3 | First git commit, when the user asks | — | **done**: the user committed and pushed `ea06468` to a private GitHub repo (2026-12-04). Clean check: no secrets, databases, models or node_modules tracked |
| O4 | After each ingest, trigger a fusion recompute (debounced) | Phase 4 (4.4) | **done** (Phase 4) |
| O5 | Turn `wo_update` events into case-audit entries | Phase 5 (5.4) | **done** (Phase 5) |
| O6 | Write the generator method, seed, events and holdout fill rule into `docs/DATA_NOTE.md` | Phase 9 (9.3) | open (the content is in the generator docstring) |
| O7 | UI ingest panel: replay buttons, reset, upload, rejections table | Phase 6 (6.6) | **done** (Phase 6) |
| O8 | Write R3 annotations (detected_language, resolved_dma_id, intent, dedup_of, cluster_id, needs_review) to `citizen_reports` during recompute | Phase 4 (4.4) | **done** (Phase 4) |
| O9 | Model training takes about 10 s in the container (feature loop). Fine at startup; vectorise if it ever matters. | Phase 8 | open (low) |
| O10 | Role validation tables (precision/recall, CUSUM delay, R2 AUC, dedup and intent metrics) for `docs/VALIDATION.md` | Phase 9 / §8.3 | open (numbers are in the Phase 3 log) |
| O11 | Ranker evaluation on real tagged rows and the holdout (precision@2, MRR, learned vs fallback) plus the **ablation table** (each role removed in turn) | Phase 9 / §8.3 | open |
| O12 | Queue items carry `case: null` until the case workflow exists; auto-open cases above threshold or with an open WO | Phase 5 (5.2) | **done** (Phase 5) |
| O13 | UI: explanation drawer (card, Bangla alert), crew column, F2/F4/F5 visuals, unresolved-reports list | Phase 6 | **done** (Phase 6): drawer, crew line, F2/F4/F5/F7/F10 visuals, F9 markers on the map |
| O14 | Add the Chrome/Edge Playwright UI smoke scripts (scenario sweep + role switcher + API outage) to the repo for the Phase 9 demo check | Phase 9 | mostly done: `phase5_cases`, `phase6_ui` (role switcher, scenarios B/C, API outage), `phase6_admin_token`, `phase6_map_f9`; a sweep of A, D, E and holdout through the UI is still open |
| O15 | Demo realism after the D clock jump: no-signal DMAs all go REVIEW REQUIRED (metrics 54 h old), and live sensors always read "0m". Consider having scenario D also append same-day metrics for every DMA. | Phase 5 / 8 | open (low) |
| O16 | Crew leads may act on any crew's case: the API checks the role, not which crew the lead belongs to (no real auth in the demo). Tie the actor to a crew when real auth exists. | Post-demo | open (documented) |
| O17 | The basemap loads public OSM tiles from the browser (needs internet). The map works without them, but for an offline venue set `VITE_TILE_URL` to a local tile server or accept polygons only. | Phase 8 / 9 | open (low) |
| O18 | The apparent-loss sparkline's scale includes flagged outlier days (e.g. a near-zero estimated day for GUL), which flattens the recent trend. It is honest and drawn hollow; consider clamping flagged points to the band edge. | Phase 9 | open (low) |
| O19 | Prometheus `rate()` cannot see the first increment of a brand-new series, so a single isolated 4xx/5xx (for example one refused write) does not show in the error-rate graph; repeated errors do (the UI polls every 5 s in read-only mode). The counters themselves are correct. | Phase 8 | open (low) |
