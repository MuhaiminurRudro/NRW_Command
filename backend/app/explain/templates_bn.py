"""Short alerts in Bangla (Bangla digits), Banglish and English. All three state the same facts in the same order.
Template text only; values come from the decision. The longer analyst card is in templates_en.card."""
from __future__ import annotations

import math
import re

from app.ml.text import script_ratio

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
CONF_BN = {"high": "উচ্চ", "medium": "মাঝারি", "low": "কম"}
CONF_BL = {"high": "uchcho", "medium": "majhari", "low": "kom"}
STEP_BN = {
    "acoustic_survey": "শব্দ শনাক্তকারী যন্ত্র দিয়ে পাইপে লিক আছে কি না যাচাই করতে মাঠে দল পাঠানো",
    "verify_reports": "অভিযোগগুলো যাচাই করা (ফোনে বা সরেজমিনে); এখনই খনন নয়",
    "data_review": "মিটার ও বিলিং তথ্য পর্যালোচনা করা; মাঠে দল পাঠানোর দরকার নেই",
    "check_feed": "চাপ সেন্সরের তথ্য যাচাই করা, তারপর দল পাওয়া গেলে শব্দ শনাক্তকারী যন্ত্র দিয়ে লিক যাচাই করা",
    "monitor": "পরিস্থিতি পর্যবেক্ষণ করা; এখন মাঠে দল পাঠানোর দরকার নেই",
}
STEP_BL = {
    "acoustic_survey": "acoustic team pathiye leak jachai kora",
    "verify_reports": "obhijog gulo jachai kora (phone ba sorejomine); ekhoni khonon noy",
    "data_review": "meter o billing tottho porjalochona kora; mathe team pathanor dorkar nei",
    "check_feed": "pressure sensor er tottho jachai kora, tarpor team pele acoustic jachai",
    "monitor": "poristhiti nojore rakha; ekhon mathe team pathanor dorkar nei",
}
INTENT_BN = {"no_water": "পানি না পাওয়ার", "low_pressure": "পানির চাপ কম থাকার"}
INTENT_BL = {"no_water": "pani na pawar", "low_pressure": "pani kom thakar"}
STEP_EN = {
    "acoustic_survey": "send a team with an acoustic leak detector to check the pipes before any digging",
    "verify_reports": "verify the reports (by phone or on site); no digging yet",
    "data_review": "review the meter and billing data; no field team is needed",
    "check_feed": "check the pressure sensor data, then an acoustic leak check when a team is available",
    "monitor": "keep watching; no field team is needed now",
}
INTENT_EN = {"no_water": "no water", "low_pressure": "low pressure"}
REVIEW_BN = "পদক্ষেপ নেওয়ার আগে একজন কর্মকর্তার পর্যালোচনা প্রয়োজন।"
REVIEW_BL = "Podokkhep newar age ekjon kormokortar porjalochona proyojon."
REVIEW_EN = "A person must review this before anyone acts on it."
# Data-quality flags on the latest flow reading (R1 note "latest reading flagged estimated, stale").
FLAG_EN = {"estimated": "estimated", "stale": "late"}
FLAG_BN = {"estimated": "আনুমানিক", "stale": "বিলম্বিত"}
FLAG_BL = {"estimated": "anumanik", "stale": "bilombito"}


def flow_caveats(note: str | None) -> tuple[str, str, str]:
    """Sentences about the latest flow reading (old or flagged), from the R1 note; empty when it is fine."""
    note = note or ""
    bn_s, bl_s, en_s = [], [], []
    age = re.search(r"latest reading is (\d+) h old", note)
    flags = re.search(r"latest reading flagged ([a-z, ]+)", note)
    if age:
        h = int(age.group(1))
        en_s.append(f"The latest flow reading is {h} hours old.")
        bn_s.append(f"সর্বশেষ প্রবাহের তথ্য {bn(h)} ঘণ্টা পুরোনো।")
        bl_s.append(f"Shorbshesh probaher tottho {h} ghonta purono.")
    if flags:
        names = [f.strip() for f in flags.group(1).split(",") if f.strip() in FLAG_EN]
        if names:
            en_s.append(f"The latest flow reading is marked {' and '.join(FLAG_EN[f] for f in names)}.")
            bn_s.append(f"সর্বশেষ প্রবাহের রিডিং {' ও '.join(FLAG_BN[f] for f in names)} হিসেবে চিহ্নিত।")
            bl_s.append(f"Shorbshesh probaher reading {' o '.join(FLAG_BL[f] for f in names)} hishebe chinhito.")
    return " ".join(bn_s), " ".join(bl_s), " ".join(en_s)


def bn(value) -> str:
    return str(value).translate(BN_DIGITS)


def _delay_parts(minutes: float) -> tuple[int, int]:
    h, m = divmod(int(round(minutes)), 60)
    return h, m


def delay_bn(minutes: float) -> str:
    h, m = _delay_parts(minutes)
    return (f"{bn(h)} ঘণ্টা" + (f" {bn(m)} মিনিট" if m else "")) if h else f"{bn(m)} মিনিট"


def delay_bl(minutes: float) -> str:
    h, m = _delay_parts(minutes)
    return (f"{h} ghonta" + (f" {m} min" if m else "")) if h else f"{m} min"


def delay_en(minutes: float) -> str:
    h, m = _delay_parts(minutes)
    return (f"{h} h" + (f" {m} min" if m else "")) if h else f"{m} min"


def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def landmark_names(landmarks: list[dict], dma_id: str, preferred: str | None) -> tuple[str, str]:
    """(Bangla name, Latin name) for the DMA's landmark; the reports' landmark is preferred."""
    rows = [lm for lm in landmarks if lm["dma_id"] == dma_id]
    row = next((lm for lm in rows if preferred and lm["landmark"] == preferred), rows[0] if rows else None)
    if row is None:
        return dma_id, dma_id
    bangla = next((a for a in row["aliases"] or [] if (script_ratio(a) or 0) > 0.6), row["landmark"])
    return bangla, row["landmark"]


def _context(item: dict, decision: dict, roles: dict, as_of) -> dict:
    t, r = roles.get("temporal") or {}, roles.get("reports") or {}
    f = t.get("details", {}).get("features", {}) if t.get("status") != "down" else {}
    rd = r.get("details", {}) if r.get("status") != "down" else {}
    incidents = rd.get("incidents", [])
    hours = None
    if incidents:
        from app.timeutil import parse_utc

        first = min(parse_utc(i["start"]) for i in incidents)
        hours = max(1, math.ceil((as_of - first).total_seconds() / 3600))
    intents = r.get("hypotheses", {}) if rd else {}
    top_intent = max(intents, key=intents.get) if intents else None
    return {
        "nf_pct": round((f["nf_ratio"] - 1) * 100) if f else None,
        "cons_pct": round((f["cons_ratio"] - 1) * 100) if f else None,
        "n_unique": rd.get("unique", 0), "n_raw": rd.get("raw", 0), "hours": hours, "intent": top_intent,
        "landmark": incidents[0].get("landmark") if incidents else None,
        "stale_delay": decision.get("stale_delay_min"),
        "temporal_note": t.get("note") if t.get("status") != "down" else None,
        "has_sensor": ((roles.get("hydraulic") or {}).get("details") or {}).get("sensor") is not None,
        "rules": set(item["rules_fired"]),
    }


def alerts(item: dict, decision: dict, roles: dict, landmarks: list[dict], as_of) -> tuple[str, str, str]:
    """(Bangla, Banglish, English)."""
    c = _context(item, decision, roles, as_of)
    dma = item["dma_id"]
    primary = item["patterns"][0] if item["patterns"] else "normal"
    band = item["confidence"]["band"]
    action = item["next_step"]["action"]
    lm_bn, lm_en = landmark_names(landmarks, dma, c["landmark"])
    bn_s: list[str] = []
    bl_s: list[str] = []
    en_s: list[str] = []
    area = f"{item['dma_name']} ({dma})"

    if primary == "report_driven_suspicion":
        dups = c["n_raw"] - c["n_unique"]
        if dups > 0:
            bn_s.append(f"{lm_bn} এলাকা থেকে {bn(c['n_raw'])}টি অভিযোগ এসেছে, তবে এর মধ্যে {bn(dups)}টি আগের "
                        f"অভিযোগের পুনরাবৃত্তি (স্বতন্ত্র {bn(c['n_unique'])}টি)।")
            bl_s.append(f"{lm_en} theke {c['n_raw']}ti obhijog esheche, tobe tar moddhe {dups}ti ager obhijog er "
                        f"punorabritti (swatantra {c['n_unique']}ti).")
            en_s.append(f"{_n(c['n_raw'], 'report')} came in from the {lm_en} area, but {dups} of them repeat an "
                        f"earlier complaint ({c['n_unique']} unique).")
        else:
            bn_s.append(f"{lm_bn} এলাকা থেকে {bn(c['n_raw'])}টি অভিযোগ এসেছে।")
            bl_s.append(f"{lm_en} theke {c['n_raw']}ti obhijog esheche.")
            en_s.append(f"{_n(c['n_raw'], 'report')} came in from the {lm_en} area.")
        if c["has_sensor"]:
            bn_s.append("প্রবাহ ও চাপের তথ্য স্বাভাবিক আছে, এটি যাচাই-প্রয়োজন সন্দেহ।")
            bl_s.append("Probaho o chap er tottho shabhabik, eta jachai-proyojon sondeho.")
            en_s.append("Flow and pressure readings are normal, so this is a suspicion that needs verification.")
        else:
            bn_s.append("প্রবাহের তথ্য স্বাভাবিক আছে (এই এলাকায় চাপ মাপার সেন্সর নেই), এটি যাচাই-প্রয়োজন সন্দেহ।")
            bl_s.append("Probaho er tottho shabhabik (ei elakay pressure sensor nei), eta jachai-proyojon sondeho.")
            en_s.append("Flow readings are normal (this area has no pressure sensor), so this is a suspicion that "
                        "needs verification.")
    else:
        if c["n_unique"] and c["hours"]:
            bn_s.append(f"{lm_bn} এলাকায় গত {bn(c['hours'])} ঘণ্টায় {INTENT_BN.get(c['intent'], 'পানি নিয়ে')} "
                        f"{bn(c['n_unique'])}টি অভিযোগ এসেছে।")
            bl_s.append(f"{lm_en} elakay gotto {c['hours']} ghontay {INTENT_BL.get(c['intent'], 'pani niye')} "
                        f"{c['n_unique']}ti obhijog esheche.")
            en_s.append(f"In the last {_n(c['hours'], 'hour')}, {_n(c['n_unique'], 'report')} of "
                        f"{INTENT_EN.get(c['intent'], 'water problems')} came in from the {lm_en} area.")
        if primary in ("physical_loss", "multi_cause") and c["nf_pct"] is not None:
            bn_s.append(f"{dma} এলাকায় রাতে পানির প্রবাহ স্বাভাবিকের চেয়ে {bn(c['nf_pct'])}% বেশি।")
            bl_s.append(f"{dma} e raate panir probaho shabhabik er cheye {c['nf_pct']}% beshi.")
            en_s.append(f"Night flow in {area} is {c['nf_pct']}% above normal.")
            if primary == "multi_cause":
                bn_s.append(f"চাহিদাও {bn(c['cons_pct'])}% বেড়েছে, তবে চাহিদার অংশ সম্ভাব্য ক্ষতির হিসাবে ধরা হয়নি।")
                bl_s.append(f"Chahida-o {c['cons_pct']}% bereche, tobe chahidar ongsho shombhabbo khotir hishabe dhora hoyni.")
                en_s.append(f"Demand is also up {c['cons_pct']}%, but that share is not counted in the suspected loss.")
        elif primary == "billing_artifact":
            bn_s.append(f"{dma} এলাকায় মিটারের হিসাবে হঠাৎ বৃদ্ধি দেখা গেছে, কিন্তু সরবরাহ প্রায় একই আছে; "
                        "এটি সম্ভবত বিলিং তথ্যের ত্রুটি, পানি অপচয়ের প্রমাণ নয়।")
            bl_s.append(f"{dma} e meter er hishabe hothat briddhi, kintu shorboraho prae eki; "
                        "eta shombhoboto billing tottho-r truti, pani opochoyer proman noy.")
            en_s.append(f"Metered consumption in {area} jumped while supply stayed about the same. This is most likely "
                        "a billing-data effect, not evidence of water loss.")
        elif primary == "recovering":
            bn_s.append(f"{dma} এলাকায় মেরামতের পর রাতের পানির প্রবাহ স্বাভাবিকের কাছাকাছি ফিরে এসেছে।")
            bl_s.append(f"{dma} e meramot er por raater probaho shabhabik er kachakachi fire esheche.")
            en_s.append(f"After the repair, night flow in {area} is back near normal.")
        elif primary == "demand_surge":
            bn_s.append(f"{dma} এলাকায় পানির চাহিদা বেড়েছে, তবে রাতের প্রবাহ স্বাভাবিক।")
            bl_s.append(f"{dma} e panir chahida bereche, tobe raater probaho shabhabik.")
            en_s.append(f"Water demand in {area} is up, but night flow is normal.")
        elif not bn_s:
            bn_s.append(f"{dma} এলাকায় অস্বাভাবিক কিছু দেখা যায়নি।")
            bl_s.append(f"{dma} e oshabhabik kichu dekha jayni.")
            en_s.append(f"Nothing unusual is showing in {area}.")

    cav_bn, cav_bl, cav_en = "", "", ""
    if c["stale_delay"] is not None:
        cav_bn = f"পানির চাপ মাপার সেন্সর থেকে তথ্য আসতে {delay_bn(c['stale_delay'])} দেরি হচ্ছে। "
        cav_bl = f"Pressure sensor er data {delay_bl(c['stale_delay'])} deri hocche, "
        cav_en = f"Data from the pressure sensor is {delay_en(c['stale_delay'])} late. "
    elif "F5" in c["rules"]:
        cav_bn = "পানির চাপ মাপার সেন্সর বন্ধ আছে, তাই চাপের তথ্য ছাড়াই মূল্যায়ন করা হয়েছে। "
        cav_bl = "Pressure sensor bondho, chap er tottho chara mullayon, "
        cav_en = "The pressure sensor is offline, so this assessment was made without pressure data. "
    elif "F7" in c["rules"]:
        cav_bn = "একটি বিশ্লেষণ অংশ এখন কাজ করছে না। "
        cav_bl = "Ekti bisleshon ongsho ekhon kaj korche na, "
        cav_en = "One part of the analysis is not working right now. "
    fl_bn, fl_bl, fl_en = flow_caveats(c["temporal_note"])
    if fl_bn:
        cav_bn, cav_bl, cav_en = f"{fl_bn} {cav_bn}", f"{fl_bl} {cav_bl or ''}", f"{fl_en} {cav_en}"
    tail_bn = f"{cav_bn}তাই এই মূল্যায়নের ওপর আস্থা {CONF_BN[band]}। পরবর্তী নিরাপদ পদক্ষেপ হলো {STEP_BN[action]}।"
    tail_bl = f"{cav_bl}tai astha {CONF_BL[band]}. Porer nirapod podokkhep: {STEP_BL[action]}."
    tail_en = f"{cav_en}Confidence in this assessment is {band}. Next safe step: {STEP_EN[action]}."
    if not cav_bl or cav_bl.endswith(". "):  # the Banglish tail starts a new sentence
        tail_bl = tail_bl[:len(cav_bl)] + tail_bl[len(cav_bl)].upper() + tail_bl[len(cav_bl) + 1:]
    review = item.get("review_required", False)
    return (" ".join(bn_s + [tail_bn] + ([REVIEW_BN] if review else [])),
            " ".join(bl_s + [tail_bl] + ([REVIEW_BL] if review else [])),
            " ".join(en_s + [tail_en] + ([REVIEW_EN] if review else [])))
