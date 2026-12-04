# Operator UI: design principles

The operator UI is a control-room tool. A coordinator has seconds to decide where a crew goes next, so each screen answers one question. Anything that supports the answer sits one click away.

## Principles

1. **One question per screen.**

   | Screen | Question it answers |
   |---|---|
   | Queue | Where should we look first, and why? |
   | Map | Where is it? |
   | Cases | What is being done about it? |
   | Data | What data is loaded? |
   | Admin | How do I simulate failures? |

2. **Progressive disclosure.** The queue row shows the decision: the rank, the area, what we see, the confidence and the next safe step. The rest is one step away:
   - rule IDs, scores, multipliers and evidence IDs are in the evidence drawer;
   - versions, breaker states and the clock in UTC are in the health panel;
   - exact numbers are in tooltips.

3. **Colour only for meaning.** Surfaces are neutral. Red, amber and green mark priority, confidence and health, and nothing else. The three evidence roles always use the same three colours: blue for flow anomalies (R1), violet for pressure and work orders (R2), amber for citizen reports (R3).

4. **Plain words first, codes second.** The UI says "Flow anomalies", not "R1 temporal". It says "Acoustic survey", not `acoustic_survey`, and "Needs review", not `REVIEW REQUIRED`. The codes stay visible as secondary labels for analysts. The wording stays safe: "suspected loss" and "needs verification". The UI never says "confirmed leak" and never claims theft.

5. **Show problems, hide normality.**
   - The health indicator says "All systems normal" until something is wrong. Then it names the most important problem first.
   - Data-age chips appear only when data is late.
   - A row with nothing unusual says so in one muted line.
   - Problems are never hidden. A degraded input is striped in the factor bar, and the row is hatched. An unavailable role is named in the row. The fallback ranker and read-only mode get a banner on every page.

6. **Humans decide.** Every next step is a suggestion ("Suggested crew …"). Opening, assigning and closing a case are explicit button presses. Overriding a review-required item asks for a reason and a confirmation.

7. **One rhythm.** The layout uses an 8 px spacing scale, a single radius (10 px), one type scale, a light 56 px top bar, and tables without vertical rules. Hovering a row highlights it, and the selected row is outlined.

## Layout map

- **Top bar:** brand, the five tabs, the health indicator (it opens the health panel), "As of … Dhaka", and the "Acting as" role switcher.
- **Banners**, only when needed: API unreachable, read-only database, fallback ranker.
- **Queue:**
  - three summary figures: act now, need review, with data issues;
  - the ranked table;
  - a one-line legend for the factor bar.
- **Evidence drawer**, with three tabs:
  - *Summary*: next safe step and case, why it ranks #N, impact, alert text in English, Bangla and Banglish, and data freshness;
  - *Evidence*: trend sparklines, rules applied, disagreements, alternatives and evidence IDs;
  - *Context*: work orders, the pressure feed and citizen reports.
- **Case page:**
  - a status stepper (New → Assigned → Acknowledged → In progress → Resolved → Closed; Escalated marks the step red);
  - "What happens next", with only the actions the current role may take;
  - the audit timeline;
  - a facts panel.

## Mandatory signals and where they live

| Signal | Where |
|---|---|
| Ranking factors (explicit) | Factor bar in each row, with the numbers in its tooltip. "Why it ranks #N" in the drawer, per role, with value and note. |
| Confidence and review | The "High / Medium / Low" badge and the "Needs review" badge in each row. Repeated in the drawer header. |
| Data degradation | Age chips in the row; hatched row; striped bar segment; health indicator; data freshness in the drawer. |
| Never HIGH on stale data | Rows with stale data never carry a High badge. The e2e suite checks this on the queue. |
| Fallback ranker | Banner on every page, and the health indicator leads with it. |
| Read-only database | Banner with the cache time and the retry countdown. Action buttons are hidden, and upload, replay and reset are disabled. |

## Screen sizes and keyboard

- **Screen sizes:** the UI is built for 1366×768 and checked at 1024×768, 1280×720 and 1920×1080. The checks are:
  - no sideways scrolling;
  - the top bar stays one row;
  - the queue table fits;
  - the drawer and the map legend stay inside the window.

  Below 1240 px the "Acting as" text and the "AS OF" label hide. Below 1100 px the brand name hides. The as-of time stays visible, and a long health message is truncated with the full text in its tooltip.
- **Keyboard:**
  - every control is reachable with Tab and shows a focus ring;
  - queue rows open with Enter or Space;
  - opening the drawer moves focus to its close button;
  - Esc closes the drawer and returns focus to the row that opened it;
  - Esc also closes the health panel and dialogs.

`e2e/ui_viewports_keyboard.mjs` (`npm run ui-a11y`) checks all of this in Chrome.

