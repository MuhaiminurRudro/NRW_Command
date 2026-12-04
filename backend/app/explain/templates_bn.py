"""Bangla (Bangla digits) and Banglish alerts (plan §7.6). Template text only; values come from the decision."""
from __future__ import annotations

import math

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


def bn(value) -> str:
    return str(value).translate(BN_DIGITS)


def _delay_parts(minutes: float) -> tuple[int, int]:
    h, m = divmod(int(round(minutes)), 60)
    return h, m


def delay_bn(minutes: float) -> str:
    h, m = _delay_parts(minutes)
    return f"{bn(h)} ঘণ্টা {bn(m)} মিনিট" if h else f"{bn(m)} মিনিট"


def delay_bl(minutes: float) -> str:
    h, m = _delay_parts(minutes)
    return f"{h} ghonta {m} min" if h else f"{m} min"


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
        "rules": set(item["rules_fired"]),
    }


def alerts(item: dict, decision: dict, roles: dict, landmarks: list[dict], as_of) -> tuple[str, str]:
    c = _context(item, decision, roles, as_of)
    dma = item["dma_id"]
    primary = item["patterns"][0] if item["patterns"] else "normal"
    band = item["confidence"]["band"]
    action = item["next_step"]["action"]
    lm_bn, lm_en = landmark_names(landmarks, dma, c["landmark"])
    bn_s: list[str] = []
    bl_s: list[str] = []

    if primary == "report_driven_suspicion":
        bn_s.append(f"{lm_bn} এলাকা থেকে {bn(c['n_raw'])}টি অভিযোগ এসেছে, তবে অনেকগুলো একই অভিযোগের পুনরাবৃত্তি "
                    f"(স্বতন্ত্র {bn(c['n_unique'])}টি)। প্রবাহ ও চাপের তথ্য স্বাভাবিক আছে, এটি যাচাই-প্রয়োজন সন্দেহ।")
        bl_s.append(f"{lm_en} theke {c['n_raw']}ti obhijog esheche, tobe onekgulo eki obhijog er punorabritti "
                    f"(swatantra {c['n_unique']}ti). Probaho o chap er tottho shabhabik, eta jachai-proyojon sondeho.")
    else:
        if c["n_unique"] and c["hours"]:
            bn_s.append(f"{lm_bn} এলাকায় গত {bn(c['hours'])} ঘণ্টায় {INTENT_BN.get(c['intent'], 'পানি নিয়ে')} "
                        f"{bn(c['n_unique'])}টি অভিযোগ এসেছে।")
            bl_s.append(f"{lm_en} elakay gotto {c['hours']} ghontay {INTENT_BL.get(c['intent'], 'pani niye')} "
                        f"{c['n_unique']}ti obhijog esheche.")
        if primary in ("physical_loss", "multi_cause") and c["nf_pct"] is not None:
            bn_s.append(f"{dma} এলাকায় রাতে পানির প্রবাহ স্বাভাবিকের চেয়ে {bn(c['nf_pct'])}% বেশি।")
            bl_s.append(f"{dma} e raate panir probaho shabhabik er cheye {c['nf_pct']}% beshi.")
            if primary == "multi_cause":
                bn_s.append(f"চাহিদাও {bn(c['cons_pct'])}% বেড়েছে, তবে চাহিদার অংশ সম্ভাব্য ক্ষতির হিসাবে ধরা হয়নি।")
                bl_s.append(f"Chahida-o {c['cons_pct']}% bereche, tobe chahidar ongsho shombhabbo khotir hishabe dhora hoyni.")
        elif primary == "billing_artifact":
            bn_s.append(f"{dma} এলাকায় মিটারের হিসাবে হঠাৎ বৃদ্ধি দেখা গেছে, কিন্তু সরবরাহ প্রায় একই আছে; "
                        "এটি সম্ভবত বিলিং তথ্যের ত্রুটি, পানি অপচয়ের প্রমাণ নয়।")
            bl_s.append(f"{dma} e meter er hishabe hothat briddhi, kintu shorboraho prae eki; "
                        "eta shombhoboto billing tottho-r truti, pani opochoyer proman noy.")
        elif primary == "recovering":
            bn_s.append(f"{dma} এলাকায় মেরামতের পর রাতের পানির প্রবাহ স্বাভাবিকের কাছাকাছি ফিরে এসেছে।")
            bl_s.append(f"{dma} e meramot er por raater probaho shabhabik er kachakachi fire esheche.")
        elif primary == "demand_surge":
            bn_s.append(f"{dma} এলাকায় পানির চাহিদা বেড়েছে, তবে রাতের প্রবাহ স্বাভাবিক।")
            bl_s.append(f"{dma} e panir chahida bereche, tobe raater probaho shabhabik.")
        elif not bn_s:
            bn_s.append(f"{dma} এলাকায় অস্বাভাবিক কিছু দেখা যায়নি।")
            bl_s.append(f"{dma} e oshabhabik kichu dekha jayni.")

    cav_bn, cav_bl = "", ""
    if c["stale_delay"] is not None:
        cav_bn = f"পানির চাপ মাপার সেন্সর থেকে তথ্য আসতে {delay_bn(c['stale_delay'])} দেরি হচ্ছে। "
        cav_bl = f"Pressure sensor er data {delay_bl(c['stale_delay'])} deri hocche, "
    elif "F5" in c["rules"]:
        cav_bn = "পানির চাপ মাপার সেন্সর বন্ধ আছে, তাই চাপের তথ্য ছাড়াই মূল্যায়ন করা হয়েছে। "
        cav_bl = "Pressure sensor bondho, chap er tottho chara mullayon, "
    elif "F7" in c["rules"]:
        cav_bn = "একটি বিশ্লেষণ অংশ এখন কাজ করছে না। "
        cav_bl = "Ekti bisleshon ongsho ekhon kaj korche na, "
    tail_bn = f"{cav_bn}তাই এই মূল্যায়নের ওপর আস্থা {CONF_BN[band]}। পরবর্তী নিরাপদ পদক্ষেপ হলো {STEP_BN[action]}।"
    tail_bl = f"{cav_bl}tai astha {CONF_BL[band]}. Porer nirapod podokkhep: {STEP_BL[action]}."
    if not cav_bl:
        tail_bl = tail_bl[0].upper() + tail_bl[1:]
    return " ".join(bn_s + [tail_bn]), " ".join(bl_s + [tail_bl])
