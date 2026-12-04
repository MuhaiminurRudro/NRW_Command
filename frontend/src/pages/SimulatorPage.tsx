// What-if simulator: change the raw inputs of any area and watch the real engine re-rank (POST /api/simulate).
// Nothing is saved; the live queue, cases and audit trail are untouched.
import { useEffect, useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type {
  AreaChange,
  QueueItem,
  ReportIntent,
  SensorState,
  Severity,
  SimAreaInputs,
  SimRequest,
  SimView,
  SiteType,
  SwitchablePart,
} from "../api/types";
import { FactorBar } from "../components/FactorBar";
import { ACTION_LABEL, PATTERN_LABEL, ROLE_PLAIN, RULE_LABEL, priorityTier, rowIssues } from "../format";

type Changes = Record<string, AreaChange>;
type Lang = "en" | "bn" | "banglish";
const LANG_LABEL: Record<Lang, string> = { en: "EN", bn: "বাংলা", banglish: "Banglish" };
const BAND_LABEL = { high: "High", medium: "Medium", low: "Low" } as const;
const INTENT_LABEL: Record<ReportIntent, string> = {
  no_water: "No water",
  low_pressure: "Low pressure",
  visible_leak: "Visible leak / burst",
  dirty_water: "Dirty water",
};
const SENSOR_LABEL: Record<SensorState, string> = { live: "Live", late: "Late (stale)", offline: "Offline", none: "No sensor" };
const SEVERITY_LABEL: Record<Severity, string> = { none: "None", low: "Low", medium: "Medium", high: "High" };
const SITE_LABEL: Record<SiteType, string> = { none: "None", school: "School", clinic: "Clinic", hospital: "Hospital" };
const PARTS: { id: SwitchablePart; label: string }[] = [
  { id: "temporal", label: "Flow anomalies (R1)" },
  { id: "hydraulic", label: "Pressure & work orders (R2)" },
  { id: "reports", label: "Citizen reports (R3)" },
  { id: "impact", label: "Impact (R4)" },
  { id: "ranker", label: "Learned ranker" },
];

interface Preset {
  id: string;
  label: string;
  story: string;
  dma: string;
  changes: Changes;
  off?: SwitchablePart[];
}

const PRESETS: Preset[] = [
  {
    id: "leak",
    label: "Hidden leak",
    story: "Night flow in Jatrabari rises 60% and stays up for 5 days.",
    dma: "DMA-JTR-002",
    changes: { "DMA-JTR-002": { leak_pct: 60, leak_days: 5 } },
  },
  {
    id: "rumour",
    label: "Viral rumour",
    story: "12 complaints about no water in Dhanmondi within an hour, mostly shares on social media; meters are normal.",
    dma: "DMA-DHN-003",
    changes: {
      "DMA-DHN-003": { reports_add: 12, reports_duplicate_pct: 50, reports_social_pct: 85, reports_intent: "no_water", reports_hours: 1 },
    },
  },
  {
    id: "billing",
    label: "Billing glitch",
    story: "Billed volume on Johnson Road jumps 40% while the water supplied does not change.",
    dma: "DMA-BRD-005",
    changes: { "DMA-BRD-005": { billing_pct: 40 } },
  },
  {
    id: "offline",
    label: "Sensor offline",
    story: "The Beribadh pressure sensor stops sending data.",
    dma: "DMA-GUL-014",
    changes: { "DMA-GUL-014": { sensor: "offline", sensor_delay_min: 120 } },
  },
  {
    id: "repaired",
    label: "Leak repaired",
    story: "The Beribadh leak is fixed: night flow back to normal and the work order closed.",
    dma: "DMA-GUL-014",
    changes: { "DMA-GUL-014": { leak_pct: 0, work_order: "none" } },
  },
  {
    id: "outage",
    label: "Flow analysis down",
    story: "The flow-anomaly role (R1) fails; the engine must rank on the remaining evidence.",
    dma: "DMA-MDP-007",
    changes: {},
    off: ["temporal"],
  },
];

function signed(v: number): string {
  return `${v > 0 ? "+" : ""}${Math.round(v)}%`;
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

// ------------------------------------------------------------------ small controls

interface SliderProps {
  id: string;
  label: string;
  value: number;
  live: number | null;
  min: number;
  max: number;
  step?: number;
  format: (v: number) => string;
  changed: boolean;
  disabled?: boolean;
  hint?: string;
  onChange: (v: number) => void;
  onReset: () => void;
}

function Slider({ id, label, value, live, min, max, step = 1, format, changed, disabled, hint, onChange, onReset }: SliderProps) {
  return (
    <div className={`sim-field ${changed ? "changed" : ""} ${disabled ? "disabled" : ""}`}>
      <div className="sim-field-head">
        <label htmlFor={id}>{label}</label>
        <span className="sim-value">{format(value)}</span>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        aria-valuetext={format(value)}
        onChange={(e) => onChange(Number(e.target.value))}
      />
      <div className="sim-field-foot">
        <span className="faint">{live === null ? "" : `live: ${format(live)}`}</span>
        {changed && (
          <button type="button" className="link-btn" onClick={onReset}>
            reset
          </button>
        )}
      </div>
      {hint && <div className="sim-hint">{hint}</div>}
    </div>
  );
}

interface ChoiceProps<T extends string> {
  id: string;
  label: string;
  value: T;
  live: T | null;
  options: Record<T, string>;
  changed: boolean;
  hint?: string;
  onChange: (v: T) => void;
  onReset: () => void;
}

function Choice<T extends string>({ id, label, value, live, options, changed, hint, onChange, onReset }: ChoiceProps<T>) {
  return (
    <div className={`sim-field ${changed ? "changed" : ""}`}>
      <div className="sim-field-head">
        <label htmlFor={id}>{label}</label>
        <select id={id} value={value} onChange={(e) => onChange(e.target.value as T)}>
          {(Object.keys(options) as T[]).map((k) => (
            <option key={k} value={k}>
              {options[k]}
            </option>
          ))}
        </select>
      </div>
      <div className="sim-field-foot">
        <span className="faint">{live === null ? "" : `live: ${options[live] ?? live}`}</span>
        {changed && (
          <button type="button" className="link-btn" onClick={onReset}>
            reset
          </button>
        )}
      </div>
      {hint && <div className="sim-hint">{hint}</div>}
    </div>
  );
}

function Check({ id, label, checked, changed, onChange, onReset }: {
  id: string;
  label: string;
  checked: boolean;
  changed: boolean;
  onChange: (v: boolean) => void;
  onReset: () => void;
}) {
  return (
    <div className={`sim-field sim-check ${changed ? "changed" : ""}`}>
      <label htmlFor={id}>
        <input id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> {label}
      </label>
      {changed && (
        <button type="button" className="link-btn" onClick={onReset}>
          reset
        </button>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ the controls for one area

function AreaControls({ dma, live, change, set, unset }: {
  dma: string;
  live: SimAreaInputs;
  change: AreaChange;
  set: <K extends keyof AreaChange>(k: K, v: AreaChange[K]) => void;
  unset: (...k: (keyof AreaChange)[]) => void;
}) {
  const f = live.flow;
  const p = live.pressure;
  const wo = live.work_order;
  const r = live.reports;
  const has = (k: keyof AreaChange) => change[k] !== undefined;
  const sensor = change.sensor ?? p.sensor;
  const woState = change.work_order ?? (wo ? "open" : "none");
  const nReports = change.reports_add ?? 0;
  const flags = change.reading_flags ?? (f?.reading_flags as ("estimated" | "stale")[] | undefined) ?? [];
  const toggleFlag = (flag: "estimated" | "stale", on: boolean) =>
    set("reading_flags", on ? [...flags.filter((x) => x !== flag), flag] : flags.filter((x) => x !== flag));
  const key = (s: string) => `${dma}-${s}`;

  return (
    <>
      <fieldset className="sim-group">
        <legend>
          <span className="sw seg-temporal" /> Flow meters <span className="faint">→ Flow anomalies (R1)</span>
        </legend>
        {f ? (
          <>
            <Slider
              id={key("leak")}
              label="Night flow vs normal"
              value={change.leak_pct ?? f.leak_pct}
              live={f.leak_pct}
              min={-30}
              max={150}
              format={signed}
              changed={has("leak_pct")}
              hint={`Normal night flow here is ${f.normal_night_flow_kl_h} kL/h. A leak raises it, and the leaked water is added to the daily supply because nobody is billed for it.`}
              onChange={(v) => set("leak_pct", v)}
              onReset={() => unset("leak_pct")}
            />
            <Slider
              id={key("days")}
              label="…for how many days"
              value={change.leak_days ?? Math.max(1, f.leak_days)}
              live={Math.max(1, f.leak_days)}
              min={1}
              max={14}
              format={(v) => `${v} day${v === 1 ? "" : "s"}`}
              changed={has("leak_days")}
              hint="A small rise on one night is weak evidence. A shift that lasts several days, or one very large jump, trips the drift detector (CUSUM)."
              onChange={(v) => set("leak_days", v)}
              onReset={() => unset("leak_days")}
            />
            <Slider
              id={key("demand")}
              label="Extra real water use today"
              value={change.demand_pct ?? 0}
              live={0}
              min={0}
              max={60}
              format={signed}
              changed={has("demand_pct")}
              hint="Heat or a festival: billed and supplied water both rise, so this is demand, not loss."
              onChange={(v) => set("demand_pct", v)}
              onReset={() => unset("demand_pct")}
            />
            <Slider
              id={key("billing")}
              label="Billing glitch: extra billed volume"
              value={change.billing_pct ?? 0}
              live={0}
              min={0}
              max={80}
              format={signed}
              changed={has("billing_pct")}
              hint="The bill jumps but the water supplied does not: a billing-cycle effect, not a leak."
              onChange={(v) => set("billing_pct", v)}
              onReset={() => unset("billing_pct")}
            />
            <Check
              id={key("bflag")}
              label="Today's row is flagged as a billing batch"
              checked={change.billing_flag ?? f.billing_flag}
              changed={has("billing_flag")}
              onChange={(v) => set("billing_flag", v)}
              onReset={() => unset("billing_flag")}
            />
            <Slider
              id={key("delay")}
              label="Flow data arrives late"
              value={change.data_delay_days ?? 0}
              live={0}
              min={0}
              max={3}
              format={(v) => (v === 0 ? "on time" : `${v} day${v === 1 ? "" : "s"} missing`)}
              changed={has("data_delay_days")}
              hint={`The latest reading is now ${f.reading_age_h} h old. Older data lowers confidence and needs a human review.`}
              onChange={(v) => set("data_delay_days", v)}
              onReset={() => unset("data_delay_days")}
            />
            <div className={`sim-field sim-check ${has("reading_flags") ? "changed" : ""}`}>
              <span className="sim-inline-label">Latest reading marked</span>
              <label htmlFor={key("est")}>
                <input id={key("est")} type="checkbox" checked={flags.includes("estimated")} onChange={(e) => toggleFlag("estimated", e.target.checked)} /> estimated
              </label>
              <label htmlFor={key("stale")}>
                <input id={key("stale")} type="checkbox" checked={flags.includes("stale")} onChange={(e) => toggleFlag("stale", e.target.checked)} /> stale
              </label>
              {has("reading_flags") && (
                <button type="button" className="link-btn" onClick={() => unset("reading_flags")}>
                  reset
                </button>
              )}
            </div>
          </>
        ) : (
          <p className="muted small">No flow data for this area.</p>
        )}
      </fieldset>

      <fieldset className="sim-group">
        <legend>
          <span className="sw seg-hydraulic" /> Pressure &amp; work orders <span className="faint">→ R2</span>
        </legend>
        <Choice
          id={key("sensor")}
          label={live.has_sensor ? `Pressure sensor ${p.sensor_id}` : "Pressure sensor"}
          value={sensor}
          live={p.sensor}
          options={SENSOR_LABEL}
          changed={has("sensor")}
          hint={live.has_sensor ? undefined : "This area has no pressure sensor. Choose a state to add a simulated one."}
          onChange={(v) => set("sensor", v)}
          onReset={() => unset("sensor", "sensor_delay_min")}
        />
        {(sensor === "late" || sensor === "offline") && (
          <Slider
            id={key("sdelay")}
            label={sensor === "late" ? "Last live reading" : "Offline for"}
            value={change.sensor_delay_min ?? p.sensor_delay_min ?? 240}
            live={p.sensor_delay_min}
            min={15}
            max={720}
            step={15}
            format={(v) => (v < 60 ? `${v} min ago` : `${Math.floor(v / 60)} h ${v % 60 ? `${v % 60} min ` : ""}ago`)}
            changed={has("sensor_delay_min")}
            hint={sensor === "late" ? "Late data is used but frozen at the last live reading; anything after it is not seen." : undefined}
            onChange={(v) => set("sensor_delay_min", v)}
            onReset={() => unset("sensor_delay_min")}
          />
        )}
        <Choice
          id={key("pe")}
          label="Low-pressure event now"
          value={change.pressure_event ?? p.pressure_event}
          live={p.pressure_event}
          options={SEVERITY_LABEL}
          changed={has("pressure_event")}
          hint={sensor === "none" ? "Pressure events only count where there is a sensor." : undefined}
          onChange={(v) => set("pressure_event", v)}
          onReset={() => unset("pressure_event")}
        />
        <Choice
          id={key("wo")}
          label="Open leak work order"
          value={woState}
          live={wo ? "open" : "none"}
          options={{ none: "None", open: wo ? `Open (${wo.wo_id})` : "Open" }}
          changed={has("work_order")}
          onChange={(v) => set("work_order", v)}
          onReset={() => unset("work_order", "wo_sla_hours", "wo_age_days")}
        />
        {woState === "open" && (
          <>
            <Slider
              id={key("sla")}
              label="Time left on its SLA"
              value={change.wo_sla_hours ?? wo?.sla_hours ?? 48}
              live={wo?.sla_hours ?? null}
              min={-48}
              max={168}
              step={6}
              format={(v) => (v > 0 ? `${v} h left` : v === 0 ? "due now" : `${-v} h overdue`)}
              changed={has("wo_sla_hours")}
              onChange={(v) => set("wo_sla_hours", v)}
              onReset={() => unset("wo_sla_hours")}
            />
            <Slider
              id={key("woage")}
              label="Raised"
              value={change.wo_age_days ?? wo?.age_days ?? 2}
              live={wo?.age_days ?? null}
              min={0}
              max={30}
              step={0.5}
              format={(v) => `${v} days ago`}
              changed={has("wo_age_days")}
              onChange={(v) => set("wo_age_days", v)}
              onReset={() => unset("wo_age_days")}
            />
          </>
        )}
      </fieldset>

      <fieldset className="sim-group">
        <legend>
          <span className="sw seg-reports" /> Citizen reports <span className="faint">→ R3</span>
        </legend>
        <p className="sim-hint top">
          Live: {r.raw} report{r.raw === 1 ? "" : "s"} in the last 48 h ({r.unique} unique). New reports are written in
          Bangla, Banglish and English and go through the real language, place, intent and duplicate checks.
        </p>
        <Slider
          id={key("radd")}
          label="New reports"
          value={nReports}
          live={0}
          min={0}
          max={40}
          format={(v) => `${v}`}
          changed={has("reports_add")}
          onChange={(v) => set("reports_add", v)}
          onReset={() => unset("reports_add")}
        />
        <Choice
          id={key("intent")}
          label="Complaint"
          value={change.reports_intent ?? ((r.intent as ReportIntent) in INTENT_LABEL ? (r.intent as ReportIntent) : "no_water")}
          live={null}
          options={INTENT_LABEL}
          changed={has("reports_intent")}
          onChange={(v) => set("reports_intent", v)}
          onReset={() => unset("reports_intent")}
        />
        <Slider
          id={key("rdup")}
          label="Share that repeat an earlier report"
          value={change.reports_duplicate_pct ?? 0}
          live={null}
          min={0}
          max={90}
          step={5}
          format={(v) => `${v}%`}
          changed={has("reports_duplicate_pct")}
          disabled={nReports === 0}
          hint="Duplicates count for very little: one problem reported ten times is still one problem."
          onChange={(v) => set("reports_duplicate_pct", v)}
          onReset={() => unset("reports_duplicate_pct")}
        />
        <Slider
          id={key("rsoc")}
          label="Share from social media"
          value={change.reports_social_pct ?? 0}
          live={null}
          min={0}
          max={100}
          step={5}
          format={(v) => `${v}%`}
          changed={has("reports_social_pct")}
          disabled={nReports === 0}
          hint="Social-media floods are discounted; call-centre and app reports weigh more."
          onChange={(v) => set("reports_social_pct", v)}
          onReset={() => unset("reports_social_pct")}
        />
        <Slider
          id={key("rh")}
          label="Spread over the last"
          value={change.reports_hours ?? 6}
          live={null}
          min={1}
          max={48}
          format={(v) => `${v} h`}
          changed={has("reports_hours")}
          disabled={nReports === 0}
          hint="Recent reports weigh more; their weight halves about every 8 hours."
          onChange={(v) => set("reports_hours", v)}
          onReset={() => unset("reports_hours")}
        />
        <Check
          id={key("rrep")}
          label="Remove the live reports first"
          checked={change.reports_replace_live ?? false}
          changed={has("reports_replace_live")}
          onChange={(v) => set("reports_replace_live", v)}
          onReset={() => unset("reports_replace_live")}
        />
      </fieldset>

      <fieldset className="sim-group">
        <legend>
          <span className="sw sw-impact" /> Impact <span className="faint">→ R4</span>
        </legend>
        <Slider
          id={key("pop")}
          label="Population"
          value={change.population ?? live.impact.population}
          live={live.impact.population}
          min={5000}
          max={150000}
          step={1000}
          format={(v) => v.toLocaleString("en-GB")}
          changed={has("population")}
          hint="Scored relative to the largest area, so raising one area above it shifts the others slightly."
          onChange={(v) => set("population", v)}
          onReset={() => unset("population")}
        />
        <Choice
          id={key("site")}
          label="Critical site nearby"
          value={change.critical_site ?? live.impact.critical_site}
          live={live.impact.critical_site}
          options={SITE_LABEL}
          changed={has("critical_site")}
          hint={live.impact.sites.length ? `Live: ${live.impact.sites.join(", ")}.` : "Live: none within 400 m."}
          onChange={(v) => set("critical_site", v)}
          onReset={() => unset("critical_site")}
        />
      </fieldset>
    </>
  );
}

// ------------------------------------------------------------------ explanation of the difference

function whatChanged(b: QueueItem, s: QueueItem, baseRanker: string, simRanker: string): string[] {
  const out: string[] = [];
  if (b.rank !== s.rank) out.push(`Rank #${b.rank} → #${s.rank}.`);
  if (Math.abs(b.priority_score - s.priority_score) >= 0.1)
    out.push(`Priority score ${b.priority_score.toFixed(1)} → ${s.priority_score.toFixed(1)}.`);
  const pat = (i: QueueItem) => i.patterns.map((p) => PATTERN_LABEL[p]).join(" + ");
  if (pat(b) !== pat(s)) out.push(`What the engine sees: ${pat(b)} → ${pat(s)}.`);
  for (const role of ["temporal", "hydraulic", "reports"] as const) {
    const fb = b.factors.find((f) => f.role === role);
    const fs = s.factors.find((f) => f.role === role);
    if (!fb || !fs) continue;
    const name = ROLE_PLAIN[role];
    if (fb.status !== fs.status && fs.status === "down") out.push(`${name} is unavailable, so its weight goes to the other roles.`);
    else if (fb.status === "down" && fs.status !== "down") out.push(`${name} is available again.`);
    else if (fs.score != null && fb.score != null && Math.abs(fs.score - fb.score) >= 0.01)
      out.push(`${name} score ${fb.score.toFixed(2)} → ${fs.score.toFixed(2)}${fs.note && fs.note !== fb.note ? ` (${fs.note})` : ""}.`);
    else if (fs.note && fs.note !== fb.note) out.push(`${name}: ${fs.note}.`);
  }
  const ib = b.factors.find((f) => f.role === "impact")?.multiplier;
  const is = s.factors.find((f) => f.role === "impact")?.multiplier;
  if (ib != null && is != null && Math.abs(ib - is) >= 0.01) out.push(`Impact multiplier ×${ib.toFixed(2)} → ×${is.toFixed(2)}.`);
  for (const r of s.rules_fired.filter((x) => !b.rules_fired.includes(x))) out.push(`Rule ${r} now applies. ${RULE_LABEL[r] ?? ""}`);
  for (const r of b.rules_fired.filter((x) => !s.rules_fired.includes(x))) out.push(`Rule ${r} no longer applies.`);
  if (b.confidence.band !== s.confidence.band || Math.abs(b.confidence.value - s.confidence.value) >= 0.01)
    out.push(
      `Confidence ${BAND_LABEL[b.confidence.band].toLowerCase()} (${b.confidence.value.toFixed(2)}) → ${BAND_LABEL[s.confidence.band].toLowerCase()} (${s.confidence.value.toFixed(2)}).`,
    );
  if (!b.review_required && s.review_required) out.push("A person must now review it before anyone acts.");
  if (b.review_required && !s.review_required) out.push("It no longer needs a human review.");
  if (b.next_step.action !== s.next_step.action)
    out.push(`Next safe step: ${ACTION_LABEL[b.next_step.action]} → ${ACTION_LABEL[s.next_step.action]}.`);
  if (baseRanker !== simRanker) out.push(`Ranking by the ${simRanker.startsWith("fallback") ? "fallback (MCDA) ranker" : "learned ranker"}.`);
  return out;
}

function Delta({ from, to }: { from: number; to: number }) {
  if (from === to) return <span className="delta same">–</span>;
  const up = to < from;
  return (
    <span className={`delta ${up ? "up" : "down"}`} title={`Was #${from}`}>
      {up ? "▲" : "▼"}
      {Math.abs(from - to)}
    </span>
  );
}

// ------------------------------------------------------------------ page

export function SimulatorPage() {
  const inputs = useQuery({ queryKey: ["sim-inputs"], queryFn: api.simInputs, staleTime: Infinity });
  const [changes, setChanges] = useState<Changes>({});
  const [off, setOff] = useState<SwitchablePart[]>([]);
  const [selected, setSelected] = useState<string>("DMA-JTR-002");
  const [lang, setLang] = useState<Lang>("en");
  const [story, setStory] = useState<string | null>(null);

  const request: SimRequest = useMemo(() => ({ changes, switched_off: off }), [changes, off]);
  const debounced = useDebounced(JSON.stringify(request), 300);
  const sim = useQuery({
    queryKey: ["simulate", debounced],
    queryFn: ({ signal }) => api.simulate(JSON.parse(debounced) as SimRequest, signal),
    enabled: !!inputs.data,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });

  // The live data changed underneath (a replay or reset elsewhere): reload the slider starting values.
  const refetchInputs = inputs.refetch;
  useEffect(() => {
    if (sim.data && inputs.data && sim.data.snapshot_id !== inputs.data.snapshot_id) void refetchInputs();
  }, [sim.data, inputs.data, refetchInputs]);

  if (inputs.isError) return <p className="error-text">Simulator unavailable: {(inputs.error as Error).message}</p>;
  if (!inputs.data) return <p className="empty">Loading the live data…</p>;

  const areas = inputs.data.areas;
  const area = areas[selected] ? selected : Object.keys(areas)[0];
  const change = changes[area] ?? {};
  const base: SimView = sim.data?.baseline ?? inputs.data.baseline;
  const view: SimView = sim.data?.simulated ?? base;
  const baseBy = Object.fromEntries(base.items.map((i) => [i.dma_id, i]));
  const simItem = view.items.find((i) => i.dma_id === area);
  const baseItem = baseBy[area];
  const dirty = Object.keys(changes).length > 0 || off.length > 0;
  const asOf = sim.data?.as_of ?? inputs.data.as_of;
  const pending = JSON.stringify(request) !== debounced || sim.isFetching;

  const set = <K extends keyof AreaChange>(k: K, v: AreaChange[K]) => {
    setStory(null);
    setChanges((c) => ({ ...c, [area]: { ...(c[area] ?? {}), [k]: v } }));
  };
  const unset = (...ks: (keyof AreaChange)[]) =>
    setChanges((c) => {
      const next = { ...(c[area] ?? {}) };
      for (const k of ks) delete next[k];
      const out = { ...c };
      if (Object.keys(next).length) out[area] = next;
      else delete out[area];
      return out;
    });
  const applyPreset = (p: Preset) => {
    setChanges(p.changes);
    setOff(p.off ?? []);
    setSelected(p.dma);
    setStory(p.story);
  };
  const resetAll = () => {
    setChanges({});
    setOff([]);
    setStory(null);
  };

  const explanation = simItem && baseItem ? whatChanged(baseItem, simItem, base.ranker, view.ranker) : [];
  const moved = view.items.filter((i) => i.dma_id !== area && baseBy[i.dma_id] && baseBy[i.dma_id].rank !== i.rank);
  const alert = view.explanations[area];
  const alertText = alert ? (lang === "en" ? alert.alert_en : lang === "bn" ? alert.alert_bn : alert.alert_banglish) : "";
  const baseEv = new Map((baseItem?.evidence ?? []).map((e) => [e.id, e.text]));
  const simEvIds = new Set((simItem?.evidence ?? []).map((e) => e.id));

  return (
    <>
      <div className="page-head">
        <div>
          <h2>
            What-if simulator <span className="sim-badge">Simulation · not live data</span>
          </h2>
          <div className="sub">
            Change what the meters, sensors and citizens report, and watch the real engine (roles → fusion rules → ranker →
            alerts) re-rank every area. Nothing is saved; the live queue is not affected.
          </div>
        </div>
        <div className="head-actions">
          <button type="button" className="btn" onClick={resetAll} disabled={!dirty}>
            Reset to live data
          </button>
        </div>
      </div>

      <div className="sim-presets" aria-label="Try a scenario">
        <span className="muted small">Try:</span>
        {PRESETS.map((p) => (
          <button key={p.id} type="button" className="btn small" title={p.story} onClick={() => applyPreset(p)}>
            {p.label}
          </button>
        ))}
      </div>
      {story && <div className="sim-story">{story}</div>}

      <div className="sim-layout">
        <aside className="sim-controls panel" aria-label="Simulation inputs">
          <div className="sim-area-pick">
            <label htmlFor="sim-area">Area</label>
            <select id="sim-area" value={area} onChange={(e) => setSelected(e.target.value)}>
              {base.items.map((i) => (
                <option key={i.dma_id} value={i.dma_id}>
                  {changes[i.dma_id] ? "● " : ""}
                  {i.dma_name} ({i.dma_id})
                </option>
              ))}
            </select>
          </div>
          {Object.keys(changes).length > 0 && (
            <div className="sim-changed-list">
              <span className="muted small">Changed:</span>
              {Object.keys(changes).map((d) => (
                <span key={d} className="chip sim-chip">
                  <button type="button" className="link-btn" onClick={() => setSelected(d)}>
                    {areas[d]?.name ?? d}
                  </button>
                  <button
                    type="button"
                    className="chip-x"
                    aria-label={`Clear changes for ${areas[d]?.name ?? d}`}
                    onClick={() =>
                      setChanges((c) => {
                        const out = { ...c };
                        delete out[d];
                        return out;
                      })
                    }
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
          <AreaControls key={area} dma={area} live={areas[area]} change={change} set={set} unset={unset} />
          <fieldset className="sim-group">
            <legend>System (all areas)</legend>
            <p className="sim-hint top">Switch a part off to see how the engine degrades instead of failing.</p>
            {PARTS.map((part) => (
              <div key={part.id} className={`sim-field sim-check ${off.includes(part.id) ? "changed" : ""}`}>
                <label htmlFor={`off-${part.id}`}>
                  <input
                    id={`off-${part.id}`}
                    type="checkbox"
                    checked={off.includes(part.id)}
                    onChange={(e) => {
                      setStory(null);
                      setOff((o) => (e.target.checked ? [...o, part.id] : o.filter((x) => x !== part.id)));
                    }}
                  />{" "}
                  Switch off {part.label}
                </label>
              </div>
            ))}
          </fieldset>
        </aside>

        <section className="sim-results" aria-label="Simulation results">
          <div className="sim-status" aria-live="polite">
            {sim.isError ? (
              <span className="error-text">Simulation failed: {(sim.error as Error).message}</span>
            ) : pending ? (
              <span className="muted">Recomputing…</span>
            ) : sim.data ? (
              <span className="muted">
                {dirty ? "Simulated" : "Live data, nothing changed yet"} · ranked by {view.ranker} · {sim.data.duration_ms.toFixed(0)} ms
                {simItem && baseItem && simItem.rank !== baseItem.rank ? ` · ${simItem.dma_name} is now #${simItem.rank}` : ""}
              </span>
            ) : null}
          </div>

          <div className={`panel panel-flush ${pending ? "sim-pending" : ""}`}>
            <table className="queue sim-table">
              <colgroup>
                <col className="c-rank" />
                <col />
                <col style={{ width: "120px" }} />
                <col style={{ width: "28%" }} />
                <col style={{ width: "150px" }} />
                <col style={{ width: "160px" }} />
              </colgroup>
              <thead>
                <tr>
                  <th>Rank</th>
                  <th>Area</th>
                  <th>Priority</th>
                  <th>What the engine sees</th>
                  <th>Confidence</th>
                  <th>Next safe step</th>
                </tr>
              </thead>
              <tbody>
                {view.items.map((it) => {
                  const b = baseBy[it.dma_id];
                  const shown = it.patterns.filter((p) => p !== "normal");
                  return (
                    <tr
                      key={it.dma_id}
                      className={`clickable ${it.dma_id === area ? "row-selected" : ""}`}
                      tabIndex={0}
                      data-dma={it.dma_id}
                      onClick={() => setSelected(it.dma_id)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setSelected(it.dma_id);
                        }
                      }}
                      aria-label={`Rank ${it.rank}${b ? `, was ${b.rank}` : ""}: ${it.dma_name}. Press Enter to edit this area.`}
                    >
                      <td>
                        <div className="sim-rank">
                          <span className={`rank tier-${priorityTier(it.priority_score)}`}>{it.rank}</span>
                          {b && <Delta from={b.rank} to={it.rank} />}
                        </div>
                      </td>
                      <td>
                        <div className="dma-name">
                          {it.dma_name}
                          {changes[it.dma_id] && <span className="sim-dot" title="You changed this area" />}
                        </div>
                        <div className="dma-id">{it.dma_id}</div>
                      </td>
                      <td>
                        <div className="sim-prio">
                          <strong>{it.priority_score.toFixed(1)}</strong>
                          {b && Math.abs(b.priority_score - it.priority_score) >= 0.1 && (
                            <span className="faint small"> was {b.priority_score.toFixed(1)}</span>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="signal-line">
                          {shown.length ? (
                            shown.map((p) => (
                              <span key={p} className={`chip chip-${p}`}>
                                {PATTERN_LABEL[p]}
                              </span>
                            ))
                          ) : (
                            <span className="chip chip-normal">{PATTERN_LABEL.normal}</span>
                          )}
                        </div>
                        <FactorBar factors={it.factors} />
                      </td>
                      <td>
                        <div className="conf-cell">
                          <span className={`badge band-${it.confidence.band}`}>{BAND_LABEL[it.confidence.band]}</span>
                          {it.review_required && <span className="badge review">Needs review</span>}
                        </div>
                        {rowIssues(it, asOf).length > 0 && (
                          <div className="issues">
                            {rowIssues(it, asOf).map((i) => (
                              <div key={i.text} className={`age age-${i.level}`}>
                                {i.text}
                              </div>
                            ))}
                          </div>
                        )}
                      </td>
                      <td>
                        <div className="step-name">{ACTION_LABEL[it.next_step.action]}</div>
                        {it.rules_fired.length > 0 && <div className="small faint">rules {it.rules_fired.join(", ")}</div>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {simItem && baseItem && (
            <div className="sim-detail">
              <div className="panel">
                <h3>What changed for {simItem.dma_name}, and why</h3>
                {explanation.length === 0 ? (
                  <p className="muted">
                    Nothing changed for this area yet. Move a slider on the left, or try a scenario above.
                  </p>
                ) : (
                  <ul className="sim-why">
                    {explanation.map((t) => (
                      <li key={t}>{t}</li>
                    ))}
                  </ul>
                )}
                {moved.length > 0 && (
                  <>
                    <h4>Other areas moved</h4>
                    <ul className="sim-why">
                      {moved.map((i) => (
                        <li key={i.dma_id}>
                          {i.dma_name}: #{baseBy[i.dma_id].rank} → #{i.rank}
                          {Math.abs(baseBy[i.dma_id].priority_score - i.priority_score) < 0.1
                            ? " (its own score is unchanged; others moved past it)"
                            : ` (score ${baseBy[i.dma_id].priority_score.toFixed(1)} → ${i.priority_score.toFixed(1)})`}
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                <h4>Next safe step</h4>
                <p className="sim-step">{simItem.next_step.text}</p>
              </div>

              <div className="panel">
                <h3>Alert text (simulated)</h3>
                <div className="seg-toggle" role="tablist" aria-label="Alert language">
                  {(Object.keys(LANG_LABEL) as Lang[]).map((l) => (
                    <button key={l} type="button" role="tab" aria-selected={lang === l} className={lang === l ? "on" : ""} onClick={() => setLang(l)}>
                      {LANG_LABEL[l]}
                    </button>
                  ))}
                </div>
                <pre className={`card-text ${lang === "bn" ? "bangla" : ""}`} lang={lang === "bn" ? "bn" : "en"}>
                  {alertText}
                </pre>
                <h4>Evidence the engine used</h4>
                <ul className="sim-evidence">
                  {simItem.evidence.map((e) => {
                    const tag = !baseEv.has(e.id) ? "new" : baseEv.get(e.id) !== e.text ? "changed" : null;
                    return (
                      <li key={e.id} className={tag ? `ev-${tag}` : ""}>
                        {tag && <span className={`ev-tag ev-tag-${tag}`}>{tag}</span>}
                        {e.text}
                      </li>
                    );
                  })}
                  {(baseItem.evidence ?? [])
                    .filter((e) => !simEvIds.has(e.id))
                    .map((e) => (
                      <li key={`gone-${e.id}`} className="ev-gone">
                        <span className="ev-tag ev-tag-gone">gone</span>
                        <s>{e.text}</s>
                      </li>
                    ))}
                </ul>
              </div>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
