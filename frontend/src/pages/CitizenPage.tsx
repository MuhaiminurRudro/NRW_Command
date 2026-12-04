// Public citizen complaint form (/report). Anonymous, mobile-first, Bangla by default with an English toggle.
// It is a separate page from the operator console: no role switcher, no operator data.
import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import type { CitizenArea, CitizenLang, CitizenProblem, CitizenStage, CitizenStatus } from "../api/types";

const PROBLEMS: { id: CitizenProblem; icon: string }[] = [
  { id: "no_water", icon: "🚱" },
  { id: "low_pressure", icon: "💧" },
  { id: "visible_leak", icon: "🔧" },
  { id: "dirty_water", icon: "🟤" },
  { id: "waterlogging", icon: "🌧️" },
  { id: "other", icon: "❔" },
];

// The sentence the server stores for each type (app/citizen.py PHRASES), shown in the preview.
const PHRASE: Record<CitizenLang, Record<CitizenProblem, string>> = {
  bn: {
    no_water: "আমাদের এলাকায় কলে পানি নেই",
    low_pressure: "পানির চাপ খুব কম",
    visible_leak: "পাইপ ফেটে রাস্তায় পানি পড়ছে",
    dirty_water: "কলের পানি ময়লা ও দুর্গন্ধযুক্ত",
    waterlogging: "রাস্তায় জলাবদ্ধতা, পানি জমে আছে",
    other: "পানি সরবরাহে অন্য সমস্যা",
  },
  en: {
    no_water: "No water in our taps",
    low_pressure: "Water pressure is very low",
    visible_leak: "A pipe is leaking water onto the road",
    dirty_water: "Tap water is dirty and smells bad",
    waterlogging: "Waterlogging on the street",
    other: "Another problem with the water service",
  },
};

const T = {
  bn: {
    title: "পানির সমস্যা জানান",
    sub: "নাম বা ফোন নম্বর লাগবে না। আপনার রিপোর্ট নিয়ন্ত্রণ কক্ষকে দ্রুত লিক খুঁজে পেতে সাহায্য করে।",
    notEmergency: "এটি জরুরি সেবার লাইন নয়।",
    where: "১. কোথায়?",
    area: "এলাকা",
    pickArea: "এলাকা বেছে নিন",
    unsure: "জানি না / তালিকায় নেই",
    landmark: "কাছের পরিচিত জায়গা",
    optional: "(ঐচ্ছিক)",
    needed: "(দরকার)",
    landmarkPh: "যেমন: বেড়িবাঁধ মসজিদের পাশে",
    landmarkHint: "এলাকা না জানলে একটি কাছের জায়গার নাম লিখুন, যাতে আমরা এলাকা খুঁজে পাই।",
    what: "২. সমস্যা কী?",
    details: "৩. বিস্তারিত",
    detailsPh: "যেমন: গতকাল রাত থেকে, পুরো বিল্ডিংয়ে",
    privacy: "দয়া করে নিজের নাম, ফোন নম্বর বা ঠিকানা লিখবেন না।",
    preview: "যা পাঠানো হবে",
    send: "রিপোর্ট পাঠান",
    sending: "পাঠানো হচ্ছে…",
    needArea: "এলাকা বেছে নিন, অথবা কাছের একটি জায়গার নাম লিখুন।",
    needProblem: "সমস্যার ধরন বেছে নিন।",
    received: "রিপোর্ট পাওয়া গেছে",
    ref: "রেফারেন্স নম্বর",
    keepRef: "এই নম্বরটি রেখে দিন; পরে অবস্থা দেখতে লাগবে।",
    copy: "কপি করুন",
    copied: "কপি হয়েছে",
    receivedAt: "পাওয়ার সময়",
    dhaka: "ঢাকা সময়",
    problem: "সমস্যা",
    areaLbl: "এলাকা",
    areaUnknown: "এখনো জানা যায়নি",
    fromList: "তালিকা থেকে বেছে নেওয়া",
    fromPlace: "আপনার লেখা জায়গা থেকে খুঁজে পাওয়া",
    now: "এখনকার অবস্থা",
    updated: "শেষ পরিবর্তন",
    next: "এরপর কী হয়",
    nextText:
      "আপনার রিপোর্ট পানির প্রবাহ ও চাপের তথ্যের সাথে মিলিয়ে দেখা হয়। একই জায়গা থেকে অনেক রিপোর্ট একটি সমস্যা হিসেবে গোনা হতে পারে। সব রিপোর্টে দল পাঠানো হয় না; সিদ্ধান্ত নেন নিয়ন্ত্রণ কক্ষের কর্মীরা।",
    another: "আরেকটি রিপোর্ট পাঠান",
    check: "অবস্থা দেখুন",
    checkTitle: "আগের রিপোর্টের অবস্থা দেখুন",
    checkPh: "RPT-W-XXXXXX",
    checkBtn: "দেখুন",
    notFound: "এই নম্বরে কোনো রিপোর্ট পাওয়া যায়নি। নম্বরটি আবার দেখুন।",
    tooMany: (m: number) => `অল্প সময়ে এই ডিভাইস থেকে অনেক রিপোর্ট এসেছে। প্রায় ${m} মিনিট পরে আবার চেষ্টা করুন।`,
    busy: "এই মুহূর্তে রিপোর্ট সংরক্ষণ করা যাচ্ছে না। কয়েক মিনিট পরে আবার চেষ্টা করুন।",
    offline: "সংযোগ করা যায়নি। ইন্টারনেট সংযোগ দেখে আবার চেষ্টা করুন।",
    invalid: "কিছু তথ্য ঠিক নেই। আবার দেখে পাঠান।",
    stale: (t: string) => `এই অবস্থা ${t} (ঢাকা সময়) পর্যন্ত; এখন হালনাগাদ করা যাচ্ছে না।`,
    repeat: "আপনার রিপোর্ট আগের একটি রিপোর্টের সাথে মিলে যায়, তাই সেটির সাথে একসাথে রাখা হয়েছে।",
    chars: (n: number, max: number) => `${n}/${max}`,
    demo: "ডেমো: NRW Command হ্যাকাথন প্রকল্প",
  },
  en: {
    title: "Report a water problem",
    sub: "No name or phone number needed. Your report helps the control room find leaks sooner.",
    notEmergency: "This is not an emergency line.",
    where: "1. Where?",
    area: "Area",
    pickArea: "Choose your area",
    unsure: "Not sure / not in the list",
    landmark: "Nearby landmark",
    optional: "(optional)",
    needed: "(needed)",
    landmarkPh: "e.g. next to Beribadh mosque",
    landmarkHint: "If you don't know the area, write a nearby place so we can find it.",
    what: "2. What is the problem?",
    details: "3. Details",
    detailsPh: "e.g. since last night, the whole building",
    privacy: "Please do not write your name, phone number or address.",
    preview: "What will be sent",
    send: "Send report",
    sending: "Sending…",
    needArea: "Choose your area, or write a nearby place.",
    needProblem: "Choose the type of problem.",
    received: "Report received",
    ref: "Reference number",
    keepRef: "Keep this number; you need it to check the status later.",
    copy: "Copy",
    copied: "Copied",
    receivedAt: "Received",
    dhaka: "Dhaka time",
    problem: "Problem",
    areaLbl: "Area",
    areaUnknown: "not known yet",
    fromList: "chosen from the list",
    fromPlace: "found from the place you wrote",
    now: "Status now",
    updated: "Last change",
    next: "What happens next",
    nextText:
      "Your report is checked together with flow and pressure readings. Many reports about one place may be counted as one problem. Not every report leads to a crew visit; control room staff decide.",
    another: "Send another report",
    check: "Check status",
    checkTitle: "Check an earlier report",
    checkPh: "RPT-W-XXXXXX",
    checkBtn: "Check",
    notFound: "No report found with this number. Please check it and try again.",
    tooMany: (m: number) => `Several reports were sent from this device in a short time. Please try again in about ${m} min.`,
    busy: "Reports cannot be saved right now. Please try again in a few minutes.",
    offline: "Could not connect. Check your internet connection and try again.",
    invalid: "Something in the form is not right. Please check and send again.",
    stale: (t: string) => `This status is from ${t} (Dhaka time); it cannot be updated right now.`,
    repeat: "Your report matches an earlier one, so it was grouped with it.",
    chars: (n: number, max: number) => `${n}/${max}`,
    demo: "Demo: NRW Command hackathon project",
  },
};

const PROBLEM_LABEL: Record<CitizenLang, Record<CitizenProblem, string>> = {
  bn: {
    no_water: "পানি নেই",
    low_pressure: "পানির চাপ কম",
    visible_leak: "পাইপ ফাটা / লিক",
    dirty_water: "ময়লা পানি",
    waterlogging: "জলাবদ্ধতা",
    other: "অন্য সমস্যা",
  },
  en: {
    no_water: "No water",
    low_pressure: "Low pressure",
    visible_leak: "Leak or burst pipe",
    dirty_water: "Dirty water",
    waterlogging: "Waterlogging",
    other: "Something else",
  },
};

function stageText(lang: CitizenLang, stage: CitizenStage, area: string | null): string {
  const a = area ?? (lang === "bn" ? "এই এলাকা" : "this area");
  if (lang === "bn") {
    switch (stage) {
      case "processing":
        return "পাওয়া গেছে। এখনো প্রক্রিয়া চলছে; এক মিনিট পরে আবার দেখুন।";
      case "unplaced":
        return "পাওয়া গেছে। কোন এলাকা তা বোঝা যায়নি, তাই একজন কর্মী এটি মানচিত্রে বসাবেন।";
      case "recorded":
        return `${a}-এর তথ্যের সাথে যোগ করা হয়েছে। নিয়ন্ত্রণ কক্ষ এখনো এই এলাকায় তদন্ত শুরু করেনি।`;
      case "under_review":
        return `নিয়ন্ত্রণ কক্ষ ${a}-এ একটি সম্ভাব্য সমস্যা পর্যালোচনা করছে।`;
      case "crew_assigned":
        return `${a} পরীক্ষা করতে একটি দল নিযুক্ত করা হয়েছে।`;
      case "work_done":
        return `দল ${a}-এ কাজ শেষ হয়েছে বলে জানিয়েছে। সমস্যা থেকে গেলে নতুন রিপোর্ট পাঠান।`;
      case "closed":
        return `নিয়ন্ত্রণ কক্ষ ${a}-এর তদন্ত বন্ধ করেছে। সমস্যা থেকে গেলে নতুন রিপোর্ট পাঠান।`;
    }
  }
  switch (stage) {
    case "processing":
      return "Received. It is still being processed; check again in a minute.";
    case "unplaced":
      return "Received. We could not tell which area this is, so a staff member will place it on the map.";
    case "recorded":
      return `Added to the evidence for ${a}. The control room has not opened an investigation for this area yet.`;
    case "under_review":
      return `The control room is reviewing a possible problem in ${a}.`;
    case "crew_assigned":
      return `A crew has been assigned to check ${a}.`;
    case "work_done":
      return `The crew has marked its work in ${a} as finished. If the problem continues, please send a new report.`;
    case "closed":
      return `The control room has closed its investigation in ${a}. If the problem continues, please send a new report.`;
  }
}

function errorText(lang: CitizenLang, err: unknown, notFound = false): string {
  const t = T[lang];
  if (err instanceof ApiError) {
    if (err.status === 429) return t.tooMany(Math.max(1, Math.ceil((err.retryInS ?? 600) / 60)));
    if (err.status === 404 && notFound) return t.notFound;
    if (err.status === 422) return t.invalid;
    if (err.status >= 500) return t.busy;
  }
  return t.offline;
}

function areaName(lang: CitizenLang, a: CitizenArea | null | undefined): string | null {
  return a ? (lang === "bn" ? a.name_bn : a.name_en) : null;
}

function StatusCard({ lang, s, fresh }: { lang: CitizenLang; s: CitizenStatus; fresh?: boolean }) {
  const t = T[lang];
  const [copied, setCopied] = useState(false);
  const name = areaName(lang, s.area);
  const from = s.area_from === "hint" ? t.fromList : s.area_from?.startsWith("gazetteer") ? t.fromPlace : null;
  return (
    <section className="cz-card cz-status" aria-live="polite" data-testid="cz-status">
      {fresh && (
        <h2 className="cz-ok">
          <span aria-hidden="true">✓</span> {t.received}
        </h2>
      )}
      <div className="cz-ref">
        <span className="cz-ref-label">{t.ref}</span>
        <span className="cz-ref-row">
          <code data-testid="cz-ref">{s.reference}</code>
          {/* The clipboard API exists only on secure pages (https or localhost); elsewhere the number is still selectable. */}
          {typeof navigator.clipboard?.writeText === "function" && (
            <button
              type="button"
              className="cz-btn-small"
              onClick={() => {
                navigator.clipboard.writeText(s.reference).then(
                  () => setCopied(true),
                  () => setCopied(false),
                );
              }}
            >
              {copied ? t.copied : t.copy}
            </button>
          )}
        </span>
        {fresh && <span className="cz-muted">{t.keepRef}</span>}
      </div>
      <dl className="cz-facts">
        <dt>{t.receivedAt}</dt>
        <dd>
          {s.received_at_dhaka} ({t.dhaka})
        </dd>
        {s.problem && (
          <>
            <dt>{t.problem}</dt>
            <dd>{PROBLEM_LABEL[lang][s.problem]}</dd>
          </>
        )}
        <dt>{t.areaLbl}</dt>
        <dd>
          {name ?? t.areaUnknown}
          {name && from ? <span className="cz-muted"> · {from}</span> : null}
        </dd>
      </dl>
      <div className={`cz-stage cz-stage-${s.stage}`} data-testid="cz-stage" data-stage={s.stage}>
        <strong>{t.now}:</strong> {stageText(lang, s.stage, name)}
        {s.updated_at_dhaka && s.stage !== "recorded" && (
          <div className="cz-muted">
            {t.updated}: {s.updated_at_dhaka} ({t.dhaka})
          </div>
        )}
      </div>
      {s.repeat_of_earlier && <p className="cz-muted">{t.repeat}</p>}
      {s.read_only && <p className="cz-warn">{t.stale(s.read_only.cached_at_dhaka)}</p>}
      {fresh && (
        <div className="cz-next">
          <h3>{t.next}</h3>
          <p>{t.nextText}</p>
        </div>
      )}
    </section>
  );
}

function StatusLookup({ lang, initial }: { lang: CitizenLang; initial: string }) {
  const t = T[lang];
  const [ref, setRef] = useState(initial);
  const [asked, setAsked] = useState(initial.trim());
  const q = useQuery({
    queryKey: ["citizen-status", asked],
    queryFn: () => api.citizenStatus(asked),
    enabled: asked.length > 0,
    retry: false,
  });
  return (
    <section className="cz-card" aria-labelledby="cz-check-title">
      <h2 id="cz-check-title">{t.checkTitle}</h2>
      <form
        className="cz-check"
        onSubmit={(e) => {
          e.preventDefault();
          const v = ref.trim().toUpperCase();
          setAsked(v);
          if (v) window.history.replaceState(null, "", `/report?ref=${encodeURIComponent(v)}`);
          if (v === asked) void q.refetch();
        }}
      >
        <label className="sr-only" htmlFor="cz-ref-input">
          {t.ref}
        </label>
        <input
          id="cz-ref-input"
          value={ref}
          onChange={(e) => setRef(e.target.value)}
          placeholder={t.checkPh}
          autoComplete="off"
          spellCheck={false}
          maxLength={24}
        />
        <button type="submit" className="cz-btn-secondary">
          {t.checkBtn}
        </button>
      </form>
      {q.isFetching && !q.data && <p className="cz-muted">…</p>}
      {q.isError && (
        <p className="cz-error" role="alert">
          {errorText(lang, q.error, true)}
        </p>
      )}
      {q.data && !q.isError && <StatusCard lang={lang} s={q.data} />}
    </section>
  );
}

export function CitizenPage() {
  const [lang, setLang] = useState<CitizenLang>(() => (localStorage.getItem("nrw.citizen.lang") as CitizenLang) || "bn");
  const t = T[lang];
  const initialRef = useMemo(() => new URLSearchParams(window.location.search).get("ref") ?? "", []);
  const areas = useQuery({ queryKey: ["citizen-areas"], queryFn: api.citizenAreas, staleTime: 5 * 60_000 });

  const [area, setArea] = useState<string>("");
  const [landmark, setLandmark] = useState("");
  const [problem, setProblem] = useState<CitizenProblem | null>(null);
  const [details, setDetails] = useState("");
  const [tried, setTried] = useState(false);
  const [done, setDone] = useState<CitizenStatus | null>(null);
  const topRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    localStorage.setItem("nrw.citizen.lang", lang);
    document.documentElement.lang = lang;
    document.title = lang === "bn" ? "পানির সমস্যা জানান" : "Report a water problem";
  }, [lang]);

  const detailsMax = areas.data?.details_max ?? 500;
  const landmarkMax = areas.data?.landmark_max ?? 80;
  const unsure = area === "unsure";
  const placeOk = (area !== "" && !unsure) || landmark.trim().length > 0;
  const ready = placeOk && problem !== null;

  const submit = useMutation({
    mutationFn: () =>
      api.citizenSubmit({
        area: area && !unsure ? area : null,
        problem: problem!,
        details: details.trim() || null,
        landmark: landmark.trim() || null,
        lang,
      }),
    onSuccess: (s) => {
      setDone(s);
      window.history.replaceState(null, "", `/report?ref=${encodeURIComponent(s.reference)}`);
      requestAnimationFrame(() => topRef.current?.scrollIntoView({ block: "start" }));
    },
  });

  const reset = () => {
    setDone(null);
    setArea("");
    setLandmark("");
    setProblem(null);
    setDetails("");
    setTried(false);
    submit.reset();
    window.history.replaceState(null, "", "/report");
  };

  // Same rule as the server (app/citizen.py compose_text): the citizen's words follow as a new sentence.
  const own = details.trim().split(/\s+/).join(" ");
  const preview = problem ? (own ? `${PHRASE[lang][problem]}. ${own[0].toUpperCase()}${own.slice(1)}` : PHRASE[lang][problem]) : null;

  return (
    <div className="cz" lang={lang} ref={topRef}>
      <header className="cz-head">
        <div>
          <h1>{t.title}</h1>
          <p className="cz-muted">{t.demo}</p>
        </div>
        <div className="cz-lang" role="group" aria-label="Language / ভাষা">
          <button type="button" aria-pressed={lang === "bn"} onClick={() => setLang("bn")} lang="bn">
            বাংলা
          </button>
          <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")} lang="en">
            English
          </button>
        </div>
      </header>

      {done ? (
        <>
          <StatusCard lang={lang} s={done} fresh />
          <div className="cz-actions">
            <button type="button" className="cz-btn" onClick={reset}>
              {t.another}
            </button>
          </div>
        </>
      ) : (
        <form
          className="cz-form"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            setTried(true);
            if (ready && !submit.isPending) submit.mutate();
          }}
        >
          <p className="cz-intro">
            {t.sub} <strong>{t.notEmergency}</strong>
          </p>

          <fieldset className="cz-card">
            <legend>{t.where}</legend>
            <label htmlFor="cz-area">{t.area}</label>
            <select
              id="cz-area"
              value={area}
              onChange={(e) => setArea(e.target.value)}
              aria-invalid={tried && !placeOk}
              disabled={areas.isLoading}
            >
              <option value="">{t.pickArea}</option>
              {(areas.data?.areas ?? []).map((a) => (
                <option key={a.dma_id} value={a.dma_id}>
                  {lang === "bn" ? a.name_bn : a.name_en}
                </option>
              ))}
              <option value="unsure">{t.unsure}</option>
            </select>
            {areas.isError && <p className="cz-error">{errorText(lang, areas.error)}</p>}
            <label htmlFor="cz-landmark">
              {t.landmark} <span className="cz-muted">{unsure ? t.needed : t.optional}</span>
            </label>
            <input
              id="cz-landmark"
              value={landmark}
              onChange={(e) => setLandmark(e.target.value)}
              placeholder={t.landmarkPh}
              maxLength={landmarkMax}
              autoComplete="off"
              aria-describedby="cz-landmark-hint"
            />
            <p id="cz-landmark-hint" className="cz-muted small">
              {t.landmarkHint}
            </p>
            {tried && !placeOk && (
              <p className="cz-error" role="alert">
                {t.needArea}
              </p>
            )}
          </fieldset>

          <fieldset className="cz-card">
            <legend>{t.what}</legend>
            <div className="cz-problems" role="radiogroup" aria-label={t.what}>
              {PROBLEMS.map((p) => (
                <label key={p.id} className={`cz-problem${problem === p.id ? " on" : ""}`}>
                  <input
                    type="radio"
                    name="problem"
                    value={p.id}
                    checked={problem === p.id}
                    onChange={() => setProblem(p.id)}
                  />
                  <span className="cz-icon" aria-hidden="true">
                    {p.icon}
                  </span>
                  <span>{PROBLEM_LABEL[lang][p.id]}</span>
                </label>
              ))}
            </div>
            {tried && problem === null && (
              <p className="cz-error" role="alert">
                {t.needProblem}
              </p>
            )}
          </fieldset>

          <fieldset className="cz-card">
            <legend>
              {t.details} <span className="cz-muted">{t.optional}</span>
            </legend>
            <label className="sr-only" htmlFor="cz-details">
              {t.details}
            </label>
            <textarea
              id="cz-details"
              value={details}
              onChange={(e) => setDetails(e.target.value.slice(0, detailsMax))}
              placeholder={t.detailsPh}
              rows={3}
              maxLength={detailsMax}
              aria-describedby="cz-privacy cz-count"
            />
            <div className="cz-row-between">
              <p id="cz-privacy" className="cz-muted small">
                {t.privacy}
              </p>
              <span id="cz-count" className="cz-muted small">
                {t.chars(details.length, detailsMax)}
              </span>
            </div>
          </fieldset>

          {preview && (
            <div className="cz-preview" data-testid="cz-preview">
              <span className="cz-muted small">{t.preview}:</span>
              <q>{preview}</q>
            </div>
          )}

          {submit.isError && (
            <p className="cz-error" role="alert">
              {errorText(lang, submit.error)}
            </p>
          )}
          <button type="submit" className="cz-btn" disabled={submit.isPending}>
            {submit.isPending ? t.sending : t.send}
          </button>
        </form>
      )}

      <StatusLookup key={done?.reference ?? "lookup"} lang={lang} initial={done ? "" : initialRef} />

      <footer className="cz-foot cz-muted small">{t.notEmergency}</footer>
    </div>
  );
}
