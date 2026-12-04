# Demo script

Three live demos for the judges: **B** (report flood), **C** (stale pressure feed) and **B + C together**. The judge picks one. Each demo is about 5 minutes and starts from a reset, so they can run in any order.

Every click path below was driven in real Chrome by [`e2e/demo_rehearsal.mjs`](../e2e/demo_rehearsal.mjs) (`cd e2e && npm run demo`). That script checks that each step shows what this page says it shows. The numbers quoted here are the ones it saw.

## Before the session

1. Start Docker Desktop, then run `docker compose up -d` in the repo. Wait until `docker compose ps` shows `api` and `web` as `healthy` (about 30 s on a warm machine).
2. Open three browser tabs:
   - **App:** <http://localhost:8080>. Use full screen, or a 1366 × 768 window to match the projector.
   - **Grafana:** <http://localhost:3000/d/nrw-overview>. No login is needed to view it. Set the time range to "Last 30 minutes".
   - **Load test results:** [`loadtest/RESULTS.md`](../loadtest/RESULTS.md), open on GitHub or in the editor.
3. Open a terminal in the repo for the log step (Demo B, step 8).
4. In the app, check the top right shows **Acting as: Control room coordinator**.
5. Do one reset (**Data → Reset to baseline → Reset everything**). The status pill should read **All systems normal**.

### Moves used in every demo

| Move | Click path |
|---|---|
| **Reset** | **Data** tab → **Reset to baseline** (top right) → **Reset everything** in the dialog. Wait for the green notice "Reset to baseline: database re-seeded…". |
| **Replay a scenario** | **Data** tab → the **Replay** button on the scenario's row (B is "Many duplicate reports, stable DMA metrics"; C is "Stale / delayed pressure ingest"). Wait for the green notice "Scenario B replayed: … rows accepted, 0 rejected". |
| **Open an area's card** | **Queue** tab → click the row. The evidence drawer opens on the right with three tabs: **Summary**, **Evidence**, **Context**. Close it with ✕ or Esc. |
| **Open a case** | **Cases** tab → click the case ID (for example `CASE-0002`). Alternatively, click the case link in the drawer's Summary tab. |
| **Switch role** | Top right, **Acting as** → choose a role. |

Case IDs after a reset are always `CASE-0001` (MDP-007), `CASE-0002` (GUL-014), `CASE-0003` (JTR-002) and `CASE-0004` (DHN-003).

### Words to use

Say "suspected loss", "needs verification" and "unusual pattern". Do **not** say "confirmed leak", "definitely", "proven", "theft" or "fraud". The screen never uses those words; the e2e wording suite checks this. If a judge asks why, see [RESPONSIBLE_DESIGN.md](RESPONSIBLE_DESIGN.md).

---

## Demo B: report flood (about 5 min)

The story: ten citizen reports arrive from one neighbourhood in 18 minutes, mostly from social media, while flow and pressure stay flat. The platform should notice the reports, count them honestly, and recommend verifying them first, not sending a crew.

| # | Time | Click path | Point at | Say |
|---|---|---|---|---|
| 1 | 0:30 | **Reset.** **Queue** tab. Click the **Mohammadpur Beribadh** row (GUL-014). Close the drawer. | Queue: **#1 Mirpur-10 Block A (MDP-007)**, **#2 Mohammadpur Beribadh (GUL-014)**, each with a coloured factor bar under "What we see". In the drawer: **High confidence**, "Why it ranks #2" with one bar per role, and "Next safe step: Acoustic survey". | "Two areas show a suspected physical loss. The bar shows which signals agree: flow anomalies, pressure, and reports." |
| 2 | 0:30 | **Replay B.** Stay on the **Data** tab for a moment, then go to **Queue**. | The notice "Scenario B replayed: 11 rows accepted, 0 rejected" and the row's **Applied** tag. Scroll down: under "Recent ingest batches", `citizen_reports_burst.csv` shows **10 accepted**. In the queue, **Dhanmondi Rd 27 West (DHN-003)** moves up to **#3**. | "Ten reports just came in through the same ingest path a live feed would use. The queue recomputed by itself." |
| 3 | 0:45 | Click the **DHN-003** row → **Evidence** tab, then the **Context** tab. Scroll the "Citizen reports" list. | Evidence: "**10 reports in 18 min near Dhanmondi 27: 6 unique, 4 duplicates; channels: social 8, app 1, call center 1**". Context: all ten `RPT-B-…` lines carry the same incident ID `INC-DHN-003-202512011700`. Four say "duplicate of RPT-B-0001". Three say "**placed by landmark**": they named no area, so the gazetteer placed them. The older `RPT-1020` shows "**mixed (file said en)**": the detected language corrects the label in the file. | "10 raw reports become 6 unique reports and **1 incident**. 8 of the 10 are from social media, so they are discounted." |
| 4 | 0:45 | Still in the drawer: **Evidence** tab, scroll to "Rules applied". Then **Summary** tab. | Evidence: rule **F2** ("Reports only… Verify first; confidence capped at 0.50"). Under Disagreements: "Citizen reports elevated (R3 0.65) while flow and pressure are flat (R1 0.00, R2 0.03)". Alternatives considered: **report noise 57%, supply interruption 40%, physical loss 3%**. Summary: badges **Medium confidence** and **Needs review**. Next safe step: "**Verify reports** – control-room call-back and a nearby pressure logger; field look only if a crew is idle". Then the **Humans decide** list. | "The roles disagree, so the system says so and caps its confidence. It recommends checking the reports, not digging. A person decides whether a field check is needed." |
| 5 | 0:20 | Close the drawer. Look at the queue. | DHN is **#3, below MDP and GUL** (priority 2.6 against about 104 and 103). MDP and GUL show "Suggested crew CREW-N1". DHN shows **Verify reports** and no crew. | "The single night crew still goes to a metered loss. DHN gets a call-back from the control room." |
| 6 | 1:00 | **Cases** → `CASE-0002` (GUL-014) → **Assign crew**. The crew is already set to **CREW-N1 · … · recommended**. Click **Confirm: Assign crew**. Switch **Acting as** to **Crew / leak detection lead**. Click **Acknowledge** → **Confirm: Acknowledge**, then **Start work** → **Confirm: Start work**. Click **Export audit CSV** (top right). | No dialog appears, because GUL is not review-required and the crew is the recommended one. The stepper moves through New → Assigned → Acknowledged → **In progress**. **Audit timeline (4)**: Opened (system:fusion), Assign crew (Coordinator-A), Acknowledge and Start work (Crew lead N1), each with its snapshot. The CSV downloads with those 4 rows. | "Every step is a person's action, and each is recorded with who, when and which queue snapshot they saw." |
| 7 | 0:20 | Switch **Acting as** back to **Control room coordinator**. **Queue** → the DHN row → **Summary** → "Alert text" → **বাংলা**. Then do the same for GUL. | DHN: "…১০টি অভিযোগ এসেছে, তবে এর মধ্যে ৪টি আগের অভিযোগের পুনরাবৃত্তি (স্বতন্ত্র ৬টি)… আস্থা মাঝারি…". GUL: "…আস্থা উচ্চ…". The **Banglish** and **EN** tabs show the same facts. | "The alert for field staff gives the same facts in Bangla, with the confidence stated." |
| 8 | 0:30 | Switch to the **Grafana** tab. Then, in the terminal: `docker compose logs api --no-log-prefix \| grep fusion_decision \| grep DHN-003 \| tail -1` | Grafana: the "Ingest rows since API start" panel (citizen_reports accepted), and the **REVIEW REQUIRED** tile at 1. Log line: `{"component": "fusion", "dma_id": "DMA-DHN-003", "rank": 3, … "rules": ["F2"], "band": "medium", "review": true, "next_action": "verify_reports", …, "event": "fusion_decision"}` | "Each decision is a structured log event, so you can trace why an area ranked where it did." |

**End: reset** (if another demo follows).

---

## Demo C: stale pressure feed (about 5 min)

The story: two pressure loggers fail at night. One (GUL) freezes and keeps repeating its last value. The other (MDP) goes offline. The platform should keep ranking, but say what it can no longer see and lower its confidence.

| # | Time | Click path | Point at | Say |
|---|---|---|---|---|
| 1 | 0:20 | **Reset.** **Queue** tab. | GUL-014 confidence **High** (0.75); MDP-007 **Medium** (0.74). Hover a badge to see the number. The status pill reads **All systems normal**. | "Note these two confidence levels." |
| 2 | 0:20 | **Replay C.** Go to **Queue**. Click the status pill (top right). | The pill turns amber: **R2 degraded +1**. The panel shows **Data ingest: degraded** and **Pressure & work orders R2: degraded**. The queue chips read "2 need review · 2 with data issues". Close the panel with Esc. | "Five feed-status rows arrived; two loggers are no longer live." |
| 3 | 0:40 | Click the **GUL-014** row. **Summary** → "Why it ranks #2". Then scroll to "Data freshness". | **Medium confidence** (0.47; F4 caps it at 0.74, so it is never high). **Needs review**. Under the R2 bar: "**Pressure feed SNS-GUL-14A stale since 14:32Z (20:32 Dhaka); hydraulic inputs frozen, delay 238 min**". In the queue row, hatched bar segments mark degraded inputs. Caveat: "last known values from 2025-12-01T00:00:00Z are shown". | "It still uses the last real reading, says how old it is, and will not call this high confidence." |
| 4 | 0:30 | Close the drawer. Click the **MDP-007** row. | **Low confidence** (0.43, F5 cap 0.44). **Needs review**. R2 reads **unavailable**: "Pressure feed SNS-MDP-07B **offline since 10:05Z (16:05 Dhaka)**; hydraulic role unavailable for this DMA". Next safe step: "**Check sensor feed** – check pressure feed SNS-MDP-07B, then an acoustic survey when a crew is available". In the queue row, the R2 segment is missing from the bar. | "MDP is still #1 on flow alone, but with low confidence. The first step is to fix the sensor." |
| 5 | 0:15 | Close the drawer. Click **DHN-003** → **Context**. | DHN is unchanged: #4, **High**, Monitor. Pressure feed `SNS-DHN-03` **live**. | "Only the two affected areas changed." |
| 6 | 0:45 | **Cases** → `CASE-0001` (MDP-007) → **Assign crew**. Crew: **CREW-N1** (recommended). Type an override reason, for example "Night flow +56% two nights running; acoustic check while the feed is repaired". Click **Confirm: Assign crew**. Read the dialog, then click **Assign CREW-N1 anyway**. | Before the dialog: "Override reason **required** – the item is REVIEW REQUIRED". The dialog **Confirm a manual assignment** reads: "**Low confidence — human review required. The system will not dispatch automatically.**" and repeats the reason. After you confirm, the audit timeline marks the assign step as an **override** and shows the reason. | "A person can still send a crew, but has to say why, and that is recorded." |
| 7 | 0:15 | **Queue** → **GUL-014** → **Summary** → Alert text → **বাংলা**. | "…সর্বশেষ প্রবাহের রিডিং আনুমানিক ও বিলম্বিত হিসেবে চিহ্নিত। পানির চাপ মাপার সেন্সর থেকে তথ্য আসতে ৩ ঘণ্টা ৫৮ মিনিট দেরি হচ্ছে। তাই এই মূল্যায়নের ওপর **আস্থা মাঝারি**…" ("the latest flow reading is marked estimated and late; pressure sensor data is 3 h 58 min late, so confidence is medium"). | — |
| 8 | 0:50 | **Admin** → "Simulate failures": set **Pressure & work orders (hydraulic · R2)** to **switched off**. Open **Queue** → **GUL-014** → **Evidence**. Back to **Admin**: set **Learned ranker** to **switched off**. Then click **Clear runtime faults**. | With hydraulic off, rule **F7** ("Role unavailable: weights renormalised…; confidence x0.8 per missing role") appears under Rules applied. With the ranker off, a red banner reads "**Fallback ranker in use.** … every item needs a manual review", and the pill reads "Fallback ranker — manual review". After **Clear runtime faults** both are gone and the ranker is `learned-hgb-1.0` again. | "Any part can fail. The queue keeps working with less, and says so." |
| 9 | 0:20 | Open the **RESULTS.md** tab, then **Grafana** → the "Latency p50 / p95" panel. | RESULTS.md: queue read at 50 virtual users, 0% errors, p95 about 6 ms. Grafana: live request rate and latency. | Note: during a demo, the Grafana p95 reads near 1 s because each reset and replay recomputes the whole queue (about 1 s each). The steady-state read numbers are the ones in RESULTS.md. |

**End: reset.**

---

## Demo B + C together (about 2 min, or as an extension)

1. **Reset**, then **Replay B**, then **Replay C** (Data tab, wait for each notice).
2. **Queue** tab. All three effects show at the same time, on the same baseline:
   - **#1 MDP-007:** **Low**, Needs review, "Check sensor feed" (the feed is offline).
   - **#2 GUL-014:** **Medium**, Needs review, inputs frozen at 14:32Z.
   - **#3 DHN-003:** **Medium**, Needs review, "Verify reports" (rule F2), no crew.
   - The status pill reads **R2 degraded +1**.
3. Open each of the three drawers if time allows, using the same points as B steps 3–4 and C steps 3–4.

Say: "Three different problems, each handled by its own rule, without one hiding another."

---

## If something goes wrong

| Symptom | What to do |
|---|---|
| The queue shows "No queue snapshot yet" | The API is still starting. Wait 10 s, or run `docker compose ps` and check that `api` is healthy. |
| Red banner "API unreachable" | Run `docker compose up -d api` and wait for healthy. The page keeps the last data and recovers by itself. |
| A replay or reset button does nothing | Check for a read-only banner. If one shows, clear the database fault under **Admin** (untick "fail every database call"). |
| Numbers differ from this page | A scenario is probably still applied. **Reset** and start the demo again. |
| Grafana panels are empty | Its counters only cover the time since the API started. Do one replay, then wait about 10 s (Prometheus scrapes every 5 s). |
| The Bangla text shows boxes | The machine lacks a Bangla font. Show the **Banglish** tab instead, which has the same facts. |
| A case action button is missing | Check **Acting as**. A coordinator assigns; the crew lead acknowledges and starts work; the analyst marks false positives. |

## Rehearsal

`npm run demo` resets, runs all three demos in order, checks every "Point at" item above, and resets again at the end. Useful options:

- `DEMO=B` (or `C`, `BC`) runs one demo.
- `RUNS=2` repeats the demos.
- `HEADED=1 PAUSE=6000` shows the browser and holds each step for 6 s, so a presenter can practise talking over it.

Screenshots of every step are saved to `e2e/results/demo_*.png`. The script times the clicks only; the 5-minute budget above is for clicks plus talking.
