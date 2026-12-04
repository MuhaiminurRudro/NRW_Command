# NRW Command — Water Loss & Leak Prioritization Platform

A decision-support tool for a water utility's control room. It brings together district (DMA) flow and billing
figures, pressure sensors, work orders and citizen reports. It ranks the areas most likely to be losing water, explains
each ranking in plain words (English, Bangla and Banglish), and tracks what people decide to do about it.

**It advises; people decide.** The system never sends a crew, changes a bill or operates a valve. Every
assignment is a human decision that is recorded with a reason, and every finding is worded as a *suspected* loss
that needs verification.

Built for the NeuraHack 2026 final. Runs on any laptop with Docker, on CPU only. After the first build it works offline
(only the map's street basemap needs internet).

![The investigation queue with the evidence drawer open](docs/img/ui_queue.png)
*The investigation queue after two problems are replayed: a flood of duplicate citizen reports (Dhanmondi, #3) and
failed pressure sensors (Mirpur and Mohammadpur). The drawer explains why Mohammadpur ranks #2, what is stale, and
what a person has to decide.*

## Contents

- [Quick start](#quick-start)
- [Architecture](#architecture)
- [Using the operator UI](#using-the-operator-ui)
- [Data and scenarios](#data-and-scenarios)
- [How the ranking works](#how-the-ranking-works)
- [Safety by design](#safety-by-design)
- [Resilience and monitoring](#resilience-and-monitoring)
- [Configuration](#configuration)
- [Testing](#testing)
- [API](#api)
- [Troubleshooting](#troubleshooting)
- [Local development](#local-development)
- [Repository layout](#repository-layout)
- [Documents](#documents)

---

## Quick start

**You need:** Docker Desktop (Compose v2) with at least 4 CPUs and 4 GB of memory. Nothing else.

```bash
git clone https://github.com/MuhaiminurRudro/Hackathon.git
cd Hackathon
docker compose up --build
```

Then open:

| What | Where |
|---|---|
| **Operator UI** (start here) | <http://localhost:8080> |
| API and its interactive docs | <http://localhost:8000/docs> |
| Grafana dashboard (view without login) | <http://localhost:3000> |
| Prometheus | <http://localhost:9090> |

**The first start takes longer:**
- The first build downloads Python and npm packages, so it needs internet. It takes about 4 minutes on a 4-core laptop; later builds use the cache.
- The API loads the provided data, generates about five weeks of history and trains its models (about 3 seconds). It is ready when <http://localhost:8000/readyz> answers `ok`.
- Grafana needs up to a minute before its dashboard opens.

**Check that it is healthy:**

```bash
curl localhost:8000/healthz            # {"status":"ok"}
curl localhost:8000/readyz             # database and data pack checks
curl localhost:8000/api/system/status  # clock, roles, ranker, faults, scenarios applied
```

**Stop or start fresh:** `docker compose down` stops everything and keeps the data. `docker compose down -v` also
deletes the database, so the next `docker compose up` starts from the original data again.

---

## Architecture

![System overview](docs/img/01_system_overview.png)

Data moves through five stages, numbered as in the diagram:

1. **Sources.** The provided data pack (mounted read-only), scenario bundles A–E and the holdout, files uploaded
   through the UI, API or CLI, and a seeded generator that fills in about five weeks of history.
2. **Ingest.** Every row is normalised and validated against the provided JSON schemas. Rejected rows are kept with a
   reason. Ground-truth tags go to a separate table that the intelligence roles can never read.
3. **Recompute.** After every ingest, replay, reset or clock change:
   - four roles score each area (R1 flow anomalies, R2 pressure and work orders, R3 citizen reports, R4 impact);
   - fusion rules combine them and set confidence and the review flag;
   - a learned ranker orders the queue (a simpler fallback takes over if it fails);
   - a crew is suggested;
   - the explainer writes the card and alerts.

   The result is saved as a queue snapshot, and cases are opened automatically, with no owner.
4. **API.** One FastAPI process serves the snapshot through a read cache, and keeps serving cached answers if the
   database fails.
5. **Operator UI.** People review, assign, acknowledge, resolve and close cases. Metrics and JSON logs (with personal
   data masked) feed Prometheus and Grafana.

| Layer | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, SQLite (WAL), scikit-learn (CPU only, no LLM), structlog, prometheus_client |
| Frontend | React, Vite, TanStack Query, Leaflet, served by nginx (which also proxies `/api`) |
| Operations | Docker Compose, Prometheus, Grafana, k6 for load tests |

More diagrams (the ingest sequence, one fusion decision, the case life cycle and the read path) are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Using the operator UI

Open <http://localhost:8080>. The top bar shows:
- a **status pill**: "All systems normal", or the most important problem first; click it for details;
- the simulated clock (**As of … Dhaka**);
- **Acting as**, which picks your role: control room coordinator, crew / leak detection lead, or NRW analyst.

### A five-minute tour

1. **Queue.** Areas are ranked by suspected loss, confidence and impact. Each row shows:
   - the pattern ("Suspected physical loss", "Report-driven suspicion", …);
   - a bar showing which signals contribute (blue flow, purple pressure, orange reports; striped means degraded);
   - the confidence ("Needs review" when a person must check);
   - the next safe step.
2. **Click a row.** The evidence drawer has three tabs:
   - **Summary:** what to do next and who decides it, why the area ranks where it does, its impact, a plain-language alert in EN / বাংলা / Banglish (the same facts in each, including any doubt about the data), and data freshness.
   - **Evidence:** trend charts against the normal band, every evidence item with its ID and timestamp, the fusion rules applied, disagreements between signals, alternative explanations, and the full analyst card (collapsed).
   - **Context:** work orders, pressure sensors and citizen reports. Each report shows its language, intent, how it was placed on the map, and whether it is a duplicate.
3. **Data → Replay** a scenario, for example **B**. Wait for the green notice, go back to the queue and see what changed. **Reset to baseline** undoes all replays.
4. **Cases → open a case → Assign crew.**
   - Assigning a low-confidence item, or a crew other than the suggested one, needs a written reason and a confirmation: *"The system will not dispatch automatically."*
   - Switch **Acting as** to the crew lead to acknowledge and start the work.
   - Every step appears in the audit timeline, which you can export as CSV or JSON.
5. **Admin → Simulate failures.** Switch off a role or the ranker and watch the queue keep working with less, and say so.
6. **Simulator.** Try "what if" changes without touching live data. Pick a preset (hidden leak, viral rumour, billing glitch, sensor offline, leak repaired, flow analysis down) or move the sliders for any area: night flow, demand, billing, late data, pressure sensor state, a pressure drop, an open work order, extra citizen reports (with duplicate share, language channel and intent), population and critical sites. The same engine re-ranks every area in about 0.2 s and shows the rank change, the new pattern, confidence and next step, which rules fired, what evidence is new or gone, and the alert in all three languages.

7. **Citizen form.** Open <http://localhost:8080/report> (best on a phone, or a narrow window). Pick an area, a problem type and optionally write a few words in Bangla, Banglish or English. You get a reference number; the report appears in that area's **Context** tab within a few seconds, marked *web form*. Look the reference up again after assigning a crew to the area's case: the citizen now sees "A crew has been assigned".

### The citizen complaint form

`/report` is a separate public page, not part of the operator console:
- **Anonymous.** No login, name, phone number or address. The page asks people not to type personal details.
- **Bangla first,** with an English switch. Area names are shown in both languages. "Not sure" is allowed if a nearby landmark is given; the landmark is then matched to an area (or left for a person to place on the map).
- **The same path as every other report.** The complaint is stored as one `citizen_reports` row (channel `app`, source `citizen_web`) through the normal ingest and validation, and the queue is recomputed at once.
- **The citizen's own choice of problem type is used as the intent** instead of a guess from the text. Several web-form reports share the form's wording, so they are not marked as copies of each other; they are still grouped into one incident.
- **Honest replies.** The confirmation says the report is evidence for the control room, that several reports may count as one problem, and that not every report leads to a crew visit. The status lookup tells where the area stands: added as evidence, under review, crew assigned, work finished, or investigation closed.
- **Abuse limits.** At most 5 stored reports per device in 10 minutes (counted in memory with a salted hash of the address; never stored). Text is limited to 500 characters and the landmark to 80. A report-only signal can never skip human review (rule F2).

### The six tabs

| Tab | What it is for |
|---|---|
| **Queue** | The ranked list and the evidence drawer (above). |
| **Map** | Areas coloured by priority, critical sites (hospitals, clinics, schools), report clusters, and reports with no known area. Click an area to open its drawer. Without internet the basemap is missing, but the areas still show. |
| **Cases** | All cases with status filters and false-positive feedback. Each case page shows its progress (steps it skipped are marked), the actions your role may take, and the full audit timeline. |
| **Data** | Replay scenarios, reset to baseline, upload a CSV or JSON file, and see recent ingest batches and rejected rows with reasons. |
| **Simulator** | Change the inputs of any area and see how the ranking, confidence, next step and alert change. Read-only: nothing is saved, no case is opened, the live queue is unchanged. |
| **Admin** | Simulate failures per component (switched off / raises errors / times out), see each circuit breaker, put the database in read-only mode, recompute, and see versions. |

### Who can do what

| Action | Who | Status change |
|---|---|---|
| Assign a crew | Coordinator | new / escalated → assigned (a reason is needed for low-confidence items or a non-suggested crew) |
| Acknowledge, start work | Crew lead | assigned → acknowledged → in progress |
| Resolve | Crew lead | in progress → resolved (with a resolution code) |
| Close | Coordinator or analyst | resolved → closed |
| Mark false positive | NRW analyst | new → closed (with a reason code and a note) |
| Escalate | Any role | assigned / acknowledged / in progress → escalated (with a note) |

A closed work order that arrives through ingest closes its case automatically. The audit shows `system:wo_sync`.
The role switcher is a demo convenience; there is no real login.

---

## Data and scenarios

On first start the API loads the provided data from `Data_Pack/Data_Pack/samples` and generates history for the days the pack
does not cover (35–38 days per area, 295 rows, seed 2026), so each area has a 28-day baseline. [docs/DATA_NOTE.md](docs/DATA_NOTE.md) explains what is original, what is generated and why.

Scenarios are loaded only when you replay them. A replay can move the simulated clock forward, so **reset before
starting a new demonstration**.

| Scenario | What happens | What you should see |
|---|---|---|
| **A** Billing-cycle spike | A consumption spike caused by the billing cycle | Jatrabari is "Possible billing artifact": data review only, no crew, not in the top two |
| **B** Report flood | 10 citizen reports in 18 minutes, mostly social media, flow and pressure flat | Dhanmondi: 10 reports → 6 unique → 1 incident; "verify the reports first", medium confidence, needs review, still below the metered losses |
| **C** Stale / offline pressure | One pressure sensor freezes, another goes offline | Mohammadpur: inputs frozen at 14:32Z, never high confidence. Mirpur: pressure unavailable, low confidence, "check the sensor first" |
| **D** Heat + leak | Hot-weather demand and a real leak in the same area | Mirpur: "Multi-cause"; extra demand is kept out of the suspected-loss estimate |
| **E** Work order closed | The repair is recorded and the flow returns to normal | Mohammadpur: "Recovering", monitor for 48 h; its case is closed by the work order |
| **Holdout** | A leak injected into rows the models never trained on, plus a control area | Johnson Road rises to #3 as suspected physical loss; Uttara stays normal |

Three ways to replay and reset:

| Way | Replay scenario B | Reset to baseline |
|---|---|---|
| UI | **Data** tab → **Replay** on B | **Data** tab → **Reset to baseline** → **Reset everything** |
| API | `curl -X POST localhost:8080/api/scenarios/b/replay` | `curl -X POST localhost:8080/api/admin/reset` |
| CLI | `docker compose exec api python -m app.cli scenario b` | `docker compose exec api python -m app.cli reset` |

Other CLI commands: `ingest samples`, `ingest invalid` (all 6 bad rows are rejected and logged),
`ingest file <kind> <path>`, `status`, `train` and `roles`.

---

## How the ranking works

| Role | Question it answers | How |
|---|---|---|
| **R1** Flow anomalies | Is this area's water balance unusual? | Rules on a 28-day baseline (night flow, loss, CUSUM drift), plus a classifier and an anomaly detector |
| **R2** Pressure + work orders | Is there physical stress on the network? | Pressure events, open leak work orders and their age, and night-flow share; frozen or dropped when a sensor is stale or offline |
| **R3** Citizen reports | What are people reporting, and how much does it add up to? | Language detection (fixes wrong labels), place lookup by landmark, intent, duplicate and incident grouping, with a discount for social-media floods |
| **R4** Impact | Who is affected? | Hospitals, clinics and schools within 400 m, population, work-order deadlines, and the suspected-loss band |

**Fusion rules** (F1–F10) decide how the roles combine. For example:
- F2 caps confidence when only reports are high;
- F4 and F5 handle stale and offline sensors;
- F7 handles a role that is down;
- F10 switches to the fallback ranker.

The full table is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#4-fusion).

- **Evidence** = weighted mean of the available role scores (R1 0.45, R2 0.30, R3 0.25).
- **Priority** = `100 × evidence × impact × (0.15 + 0.85 × P(actionable))`, where P comes from a gradient-boosting
  model that can only rise with more evidence. If that model fails, the fallback is `100 × evidence × impact` and
  every item needs review.
- **Confidence** is high (≥ 0.75), medium (≥ 0.45) or low. It is never high while any input is late or missing, and
  anything below 0.60 needs a human review.
- **Next safe step** is always one of: acoustic survey, check the sensor feed, verify the reports, data review, or
  monitor. Digging is never suggested before acoustic confirmation.

How well each role and the ranking perform, and what changes when each role is removed, is in
[docs/VALIDATION.md](docs/VALIDATION.md).

---

## Safety by design

- **Never acts on its own:** no automatic dispatch, billing change or valve control. Assigning a low-confidence item
  needs a written reason and a confirmation, and both are kept in the audit trail.
- **Careful wording:** "suspected loss", "needs verification", "unusual pattern". Words such as "confirmed leak",
  "theft" or "fraud" never appear. This is checked by unit tests and by a browser test that reads every screen in
  every scenario.
- **Honest about data:** stale or missing inputs are shown with their exact age and lower the confidence.
- **Private data protected:** report text is never logged, phone numbers and e-mail addresses are masked, and
  coordinates are rounded.
- **Labels kept apart:** ground-truth tags are stored separately and never feed the models' decisions; a test enforces it.

Details: [docs/RESPONSIBLE_DESIGN.md](docs/RESPONSIBLE_DESIGN.md).

---

## Resilience and monitoring

- **A failing part does not stop the queue.**
  - Each role has a 5-second time limit and a circuit breaker: after 3 failures in a row it is skipped, then retried after 30 s, backing off to 120 s.
  - A missing role's weight is shared among the others and confidence drops.
  - If the learned ranker fails, the fallback ranks and everything is marked for review.
- **Database failure → read-only mode.** The API keeps answering from its last good data, even after a restart. All
  changes are refused with a clear message, the UI shows a red "Read-only" banner, and it recovers by itself.
- **Logs** are JSON lines: `docker compose logs api --no-log-prefix`. Each queue decision is a `fusion_decision`
  event with its rules, so you can trace why an area ranked where it did.
- **Grafana** opens on the *NRW Command — platform overview* dashboard: ranker, database, open breakers, items
  needing review, request rate and latency, errors, ingest, role health, data age, case transitions.
- **Live updates:** every screen refreshes itself every 5 seconds, so a change made elsewhere (another user, the CLI)
  appears without reloading.

Try it in **Admin → Simulate failures**, or at start-up with `FAULTS=hydraulic:error,ranker` in `.env`.

---

## Configuration

Every setting is optional. To change one, copy `.env.example` to `.env` and edit it (never commit `.env`).

| Setting | Default | Meaning |
|---|---|---|
| `AS_OF` | `2025-12-01T18:30:00Z` | The simulated "now" (UTC) that all ages and delays are measured from |
| `ADMIN_TOKEN` | empty | When set, reset, clock and fault controls need this token (the UI asks for it on the Admin tab) |
| `SEED_ON_START` | `true` | Load the data pack and generated history when the database is empty |
| `FAULTS` | empty | Faults to switch on at start-up, e.g. `hydraulic:error,ranker` or `db` |
| `ROLE_TIMEOUT_S` | `5` | Time limit for each role (the ranker has 2 s) |
| `BREAKER_THRESHOLD` | `3` | Failures in a row before a circuit breaker opens |
| `BREAKER_COOLDOWN_S` | `30` | Wait before the first retry (doubles on each failed retry, up to 120 s) |
| `CITIZEN_RATE_LIMIT` | `5` | Reports one device may send through the citizen form per window |
| `CITIZEN_RATE_WINDOW_S` | `600` | Length of that window in seconds |
| `LOG_LEVEL` | `INFO` | Log detail |
| `GRAFANA_ADMIN_PASSWORD` | `admin` | Grafana admin login (viewing needs no login) |

---

## Testing

**Backend tests** (192 tests):

```bash
docker compose exec api python -m pytest      # inside the container (7 frontend-mock tests are skipped there)
```

**End-to-end tests in a real Chrome browser** against the running stack. Each resets the data at the start and the
end. Chrome must be installed; set `CHROME_PATH` if it is not in the usual place.

```bash
cd e2e && npm install
npm run phase6     # the whole operator UI by clicks: queue, drawer, cases, override dialog, exports, upload, faults, map, outage
npm run phase5     # every case action and refusal, scenarios, export downloads, an API restart
npm run phase7     # faults, circuit breakers, read-only database, log redaction, Grafana panels (~4 min)
npm run sweep      # scenarios A, D, E and the holdout, checked where an operator looks
npm run demo       # the three live demos in docs/DEMO_SCRIPT.md, step by step, timed
npm run realtime   # an untouched window updates by itself when another user or the CLI changes data
npm run wording    # no verdict words on any screen in any scenario
npm run ui-a11y    # four screen sizes and keyboard-only use
npm run phase6-token  # the admin token flow
npm run phase6-f9     # a report with no known area appears on the map
npm run simulator     # presets and sliders re-rank the queue; the live queue is unchanged afterwards
npm run citizen       # phone-sized citizen form: report, status lookup, read-only database, device limit; an operator's open drawer updates by itself
npm run shots      # screenshot tour of every screen (no checks)
```

- `HEADED=1` shows the browser window, and `SLOWMO=300` slows each action so you can follow it.
- `VIDEO=1 npm run realtime` records a video. It needs Playwright's ffmpeg once: `npx playwright-core install ffmpeg`.
- Screenshots, downloads and videos go to `e2e/results/`.

**Load test** (k6, inside the compose network). It reads the queue and area details, ramping to 50 virtual users over
2 minutes. Measured: p95 6.1 ms at baseline and 10.4 ms with scenario C, with 0 errors. The method and the bottleneck
the first run found are in [loadtest/RESULTS.md](loadtest/RESULTS.md).

```bash
curl -X POST http://localhost:8080/api/admin/reset
docker compose --profile loadtest run --rm --no-deps k6 run /scripts/queue.js --summary-export=/results/queue-baseline.json
```

In Git Bash on Windows, put `MSYS_NO_PATHCONV=1` in front of the `docker compose … k6` command.

**Validation report:** `docker compose exec api python -m app.evaluation` reproduces every number in
[docs/VALIDATION.md](docs/VALIDATION.md). It takes about a minute and does not touch the running data.

---

## API

The full, interactive reference is at <http://localhost:8000/docs>. The main endpoints:

| Endpoint | What it does |
|---|---|
| `GET /api/queue` | The ranked queue, from the latest snapshot |
| `GET /api/queue/{dma_id}/explanation` | English, Bangla and Banglish alerts, the English analyst card, and the fusion decision record |
| `GET /api/dma/{dma_id}` | History with the normal band, reports, work orders, pressure events and sensors for one area |
| `GET /api/map` · `GET /api/crews` | Map layers · crew board with shifts and cases held |
| `GET /api/roles[?dma_id=]` | Live output of the four roles |
| `GET /api/reports/unresolved` | Reports whose area could not be found |
| `POST /api/ingest/{kind}` | Upload a CSV or JSON file; the queue is recomputed when rows are accepted |
| `POST /api/scenarios/{a..e,holdout}/replay` | Replay a scenario |
| `GET /api/citizen/areas` · `POST /api/citizen/reports` · `GET /api/citizen/reports/{ref}` | Public citizen form: area list · send an anonymous complaint (returns a reference number) · check its status |
| `GET /api/simulate/inputs` · `POST /api/simulate` | Live slider values per area · run a "what if" on a copy of the data and return the baseline and simulated queues (read-only, nothing is saved) |
| `GET /api/cases` · `GET /api/cases/{id}` | Cases, and one case with its audit trail and the actions your role may take |
| `POST /api/cases/{id}/transition` | Take a case action. The actor comes from the `X-Actor` and `X-Actor-Role` headers |
| `GET /api/audit/export?format=csv\|json[&case_id=]` | Download the audit trail |
| `GET /api/system/status` | Clock, role health, ranker, faults, breakers, database state |
| `POST /api/admin/reset` · `POST /api/admin/faults` · `POST /api/admin/db-fault` | Demo controls (need `X-Admin-Token` when `ADMIN_TOKEN` is set) |

---

## Troubleshooting

| Symptom | What to do |
|---|---|
| "No queue snapshot yet" | The API is still starting. Wait 10 s, or check `docker compose ps` until `api` is `healthy`. |
| Red "API unreachable" banner | `docker compose up -d api`. The page keeps the last data and recovers by itself. |
| Red "Read-only" banner | The database fault is on: **Admin** → untick "fail every database call". |
| Numbers differ from the scenario table | An earlier scenario is still applied: **Data → Reset to baseline**, then replay again. |
| Grafana panels are empty | Counters start when the API starts. Do one replay and wait about 10 seconds. |
| The map has no streets | The basemap needs internet. The areas, sites and reports still show. |
| Bangla text shows as boxes | The computer has no Bangla font. The Banglish tab has the same facts. |
| A case button is missing | Check **Acting as**: only some roles may take each action (see [Who can do what](#who-can-do-what)). |
| Port already in use | Another program uses 8080, 8000, 3000 or 9090. Stop it, or change the port in `docker-compose.yml`. |

---

## Local development

```bash
# Backend (on Windows use .venv\Scripts\python.exe)
python -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/python -m pytest

# Frontend (the dev server proxies /api to localhost:8000)
cd frontend && npm install && npm run dev
```

To regenerate the architecture diagrams after editing `docs/diagrams/*.mmd`:
`cd e2e && npm install && npm install --no-save mermaid@11 && cd .. && node docs/diagrams/render.mjs`.

---

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | FastAPI app: ingest, the four roles, fusion, ranking, explanations, cases, resilience, tests |
| `frontend/` | React operator UI (served by nginx in Docker) |
| `e2e/` | Real-browser end-to-end tests and the demo rehearsal |
| `loadtest/` | k6 script and results |
| `ops/` | Prometheus and Grafana provisioning |
| `docs/` | Architecture, data note, responsible design, validation, demo script, diagrams |
| `Data_Pack/Data_Pack/` | The provided data (mounted read-only) |

## Documents

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data flow, the four roles, fusion rules, cases, resilience, API, with diagrams |
| [docs/DATA_NOTE.md](docs/DATA_NOTE.md) | Where every row comes from, the history generator, the holdout, assumptions and limits |
| [docs/VALIDATION.md](docs/VALIDATION.md) | How well each role and the ranking perform, and what each role adds |
| [docs/RESPONSIBLE_DESIGN.md](docs/RESPONSIBLE_DESIGN.md) | What the system never does, when a person must review, wording, personal data, known false alarms |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | The three live demonstrations step by step |
| [loadtest/RESULTS.md](loadtest/RESULTS.md) | Load test method and results |
