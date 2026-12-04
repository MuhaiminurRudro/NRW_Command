# Responsible design

NRW Command is **decision support**. It ranks areas where water loss is suspected, explains why, and suggests a
safe next step. People decide everything else. This document lists the boundaries, how each one is enforced in
code, and the test that proves it.

## 1. What the system never does

| Boundary | How it is enforced | Proof |
|---|---|---|
| **Never dispatches a crew.** | A case reaches `assigned` only through a human action. The `system` actor may only open cases (unowned) and record a closure that comes from an ingested work-order update (`system:wo_sync`). The crew optimiser only *recommends*. | `tests/test_cases.py::test_no_assignment_without_a_human`; e2e `phase5_cases` |
| **Never changes billing, never controls valves.** | There is no endpoint, job or integration that writes to a billing system or a network device. A billing anomaly leads to "NRW analyst desk review – no field dispatch". | code review; `test_artifact_alert_mentions_no_field_dispatch` |
| **Never names a person or calls anything theft or fraud.** | Patterns are physical (`physical_loss`, `billing_artifact`, `demand_surge`, `multi_cause`, `recovering`, `report_cluster`). Nothing is attributed to a customer, and the data has no customer records. | banned-word tests (section 3) |
| **Never presents a connection review as a finding.** | The work-order type `illegal_connection_review` is shown as **"Connection review (category only, not a finding)"**. It is not used as a leak or pressure signal, so it cannot raise a priority. | e2e `safe_wording` (upload, priority unchanged, drawer wording) |
| **Never recommends digging on the model's word.** | Excavation is never an automatic next step. The plan always says "Excavate only after acoustic confirmation", and the decision is made on the case. | `test_fusion.py` (no item has `excavation_repair` as next step) |
| **Never hides uncertainty.** | Section 2. | — |

Every screen carries the footer *"Decision support only. The system never dispatches crews, changes billing or
controls valves."*

## 2. When a human must look first

An item is marked **REVIEW REQUIRED** (the UI shows "Needs review") whenever the evidence is weak, conflicting or
out of date. Assigning a crew to such an item needs an **override reason**, plus a confirmation dialog that says:
*"Low confidence — human review required. The system will not dispatch automatically."* The override and its reason
are written to the case audit.

| Situation | Rule | Effect |
|---|---|---|
| Citizen reports with no support from flow or pressure (report flood, Scenario B) | F2 | Report signal capped; next step "verify reports" (a call-back, not a crew); review required |
| A billing batch makes loss look negative or spiky (Scenario A) | F3 | That day's loss signal does not count; next step is an analyst desk review |
| Pressure feed stale for more than 60 min, or a metric flagged `stale` (Scenario C) | F4 | Caveat with the exact delay; confidence capped (never "high"); review required |
| Metric flagged `estimated` (including the holdout rows) | F4 | Caveat; confidence never "high" |
| Pressure feed offline | F5 | Pressure role weight shared out over the other roles; confidence capped; review required |
| An intelligence role fails or times out | F7 | Its weight is shared out; confidence capped; review required; the health indicator shows "R2 unavailable ⚡" |
| The learned ranker is unavailable | F10 | Transparent fallback ranking (MCDA); **every** item requires review |
| Confidence below 0.60 for any other reason | — | Review required |
| Database unavailable | read-only mode | Cached answers labelled with their time; every change refused; the UI disables actions |

"High" confidence is only possible when every input is fresh and the roles agree. An extra override is also needed
to assign a crew other than the suggested one, or a crew that is off shift or of the wrong type (a warning is shown).

**Analyst feedback.** An NRW analyst can close a new case as a **false positive** with a reason code
(`billing_artifact`, `demand_surge`, `report_noise`, `sensor_fault`, `other`) and a note. The counts by reason are
in `GET /api/cases/stats` and the audit export, ready to tune thresholds. A case closed as a false positive is not
reopened just because the same metrics are still there. It reopens only if a new work order appears, or the area is above the case threshold and its priority has risen by 25%
or more since the close.

## 3. Wording

The system's text says what the data shows, how sure it is, and what a person should check:

| Use | Never |
|---|---|
| suspected loss · needs verification · unusual pattern · possible billing data artifact · REVIEW REQUIRED · "Humans decide:" | confirmed leak · definitely · proven · certain · theft · stealing · fraud · illegal use · auto-dispatch |

- **Alerts (English, Bangla, Banglish) and the English analyst card are templates** filled from stored metrics (`app/explain/`). No text is generated freely by a model, so an alert cannot state a number or a claim that is not in the evidence. The English card cites the evidence IDs (with timestamps) behind its numbers, and a test checks that every cited ID exists in the item's evidence.
- **Bangla alerts use Bangla digits** and the same safe phrases. For example, "আস্থা মাঝারি" (confidence medium), and "মাঠে দল পাঠানোর দরকার নেই" (no need to send a field crew) for a billing artifact.
- **Enforcement:**
  - `tests/test_fusion.py::test_no_banned_words_in_templates_and_ui` scans every template, fusion and role module and the whole frontend source.
  - `test_generated_text_has_no_banned_words` scans every generated card after Scenarios B + C.
  - e2e `safe_wording` scans what Chrome actually renders: the queue, all three drawer tabs for all 8 areas, the map, the case list and every case page. It does this at baseline and after each of Scenarios A–E and the holdout (226 screen reads per run).

## 4. Personal data

The provided data has **no reporter identity**: a citizen report has a channel, text, language, landmark,
optional DMA hint and optional coordinates. All IDs are synthetic. Still, free text can contain personal details, so:

| Where | What happens |
|---|---|
| **Logs** | One structlog processor, applied last, scrubs every log line, including tracebacks: report text is never logged (`[redacted N chars]`); Bangladeshi phone numbers (`01[3-9]…`, `+880…`) become `[phone]`; e-mail addresses become `[email]`; latitude / longitude are rounded to 3 decimals (about 100 m). Tested by `test_redaction` / `test_logs_are_redacted`, and end to end by `phase7` with a fixture report containing a phone number and an e-mail address. |
| **Metrics** | Prometheus labels are limited to role, route, method, status, ingest kind, reason code, case status and DMA ID. No text, no coordinates. |
| **Citizen form** (`/report`) | Anonymous by design: no name, phone, address or account fields (extra fields are refused). The page asks people not to type personal details. The client address is used only in memory, as a salted hash, to limit each device to 5 reports in 10 minutes; it is never written to the database or logs. The log line for a complaint has its reference, problem type and area, not its text. |
| **Operator screens** | Report text is shown in full inside the tool, because the control room needs it to call back and verify. |
| **Audit** | Records the actor name and role, the action, the reason and the note, so every decision can be traced to a person. Exports are CSV / JSON for the utility's own records. |

## 5. Known false positives and how the system handles them

| Cause | What it looks like | Handling | Demo |
|---|---|---|---|
| Billing batch | Metered consumption jumps 30–40%, inflow flat, loss goes negative | F3: pattern `billing_artifact`, desk review, no field crew | Scenario A (JTR-002) |
| Hot-weather demand | Consumption and inflow up together, night flow flat | Pattern `demand_surge`, not a loss signal; when a leak is also present the narrative names both | generated history; Scenario D (MDP-007) |
| Report flood | Many duplicate or social-media reports, metrics flat | Two-level de-duplication (same text, then same incident), F2 cap, "verify reports" | Scenario B (DHN-003: 10 reports → 6 unique → 1 incident) |
| Stale or offline sensor | Frozen pressure readings | F4 / F5, caveat with the delay, confidence capped, "check feed" | Scenario C (GUL-014, MDP-007) |
| Many web-form reports | Several people press the same problem type for one area | Each counts (web-form reports are not marked as copies of one another), but they form one incident and a report-only signal is capped by F2 with "verify reports"; 5 reports per device per 10 min | `npm run citizen` |
| Ambiguous place name | "Mirpur" fits two areas | Marked "needs review", never guessed | baseline reports |
| Repaired leak | Night flow back to baseline | Pattern `recovering`, case closed by the work-order update, rank drops | Scenario E (GUL-014) |

## 6. Limits that operators should know

- **All data is synthetic** and the history is mostly generated. The models are trained on patterns we planted. See [DATA_NOTE.md](DATA_NOTE.md) for what this means.
- **The demo has no real authentication.** The role switcher sets the role header on every request. The API checks the role for each action, but does not check *which* crew a crew lead belongs to (open item O16). A real deployment needs a single sign-on in front of the API.
- **The intent classifier is small** (127 seed lines) and handles Bangla, English and Banglish only as well as that seed allows. Report-driven items always go to verification first, so a misread report costs a phone call, not a crew trip.
- **Confidence is a rule-based score,** not a probability that a leak exists. It reflects data freshness and quality, agreement between roles, history length, and the caps in section 2.
- **The citizen form's device limit is simple.** It counts per network address in memory (reset on restart), so people behind one address share a limit and a determined sender can change address. Rule F2 and human review are the real safeguard against a report flood.
- **What a citizen is told is coarse on purpose:** the stage of the area's latest case, not its notes, crew or audit trail.
- **Six of eight area boundaries are approximate** and drawn dashed on the map.
