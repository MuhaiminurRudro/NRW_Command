"""English case card (plan §7.6)."""
from __future__ import annotations

PATTERN_TEXT = {
    "physical_loss": "Night-flow uplift (suspected physical loss)",
    "multi_cause": "Demand increase AND night-flow uplift (suspected physical loss not explained by demand)",
    "billing_artifact": "Possible billing-cycle data artifact (not a field loss)",
    "demand_surge": "Demand surge (consumption and inflow up, night flow flat)",
    "report_driven_suspicion": "Report-driven suspicion (reports up, flow and pressure flat) - needs verification",
    "recovering": "Recovering after repair (readings back near baseline)",
    "normal": "No unusual pattern",
}
CARD_EVIDENCE_TYPES = ("metric", "statistic", "reports", "work_order", "pressure", "data_quality", "feed")
MAX_EVIDENCE_LINES = 6
INDENT = " " * 11


def pattern_line(patterns: list[str]) -> str:
    primary = patterns[0] if patterns else "normal"
    text = PATTERN_TEXT.get(primary, primary)
    if "report_cluster" in patterns and primary not in ("report_driven_suspicion",):
        text += " + report cluster"
    return text


def impact_line(item: dict) -> str:
    imp = item["impact"]
    parts = []
    band = imp.get("suspected_loss_band_kl_day")
    if band:
        parts.append(f"Suspected loss ~{band[0]:.0f}-{band[1]:.0f} kL/day")
    else:
        parts.append("No suspected-loss estimate (no physical-loss pattern)")
    sites = ", ".join(f"{s['type']} {s['distance_m']:.0f} m" for s in imp.get("critical_sites", []))
    if sites:
        parts.append(sites)
    if imp.get("population"):
        parts.append(f"pop {imp['population']:,}")
    return "; ".join(parts)


def card(item: dict, ranker: str, policy_version: str) -> str:
    head = (f"PRIORITY CASE: {item['dma_id']} | Rank #{item['rank']} | "
            f"Confidence: {item['confidence']['band'].upper()}")
    if item["review_required"]:
        head += " | REVIEW REQUIRED"
    lines = [head, f"Pattern:   {pattern_line(item['patterns'])}"]
    ev = [e for e in item["evidence"] if e["type"] in CARD_EVIDENCE_TYPES][:MAX_EVIDENCE_LINES]
    for i, e in enumerate(ev):
        lines.append(f"{'Evidence:  ' if i == 0 else INDENT}{e['text']}  [{e['id']}]")
    lines.append(f"Impact:    {impact_line(item)}")
    step = item["next_step"]
    crew = f" ({step['crew_recommendation']})" if step.get("crew_recommendation") else ""
    lines.append(f"Next step: {step['text']}{crew}")
    for i, c in enumerate(item["caveats"]):
        lines.append(f"{'Caveat:    ' if i == 0 else INDENT}{c}")
    for i, d in enumerate(item["disagreements"]):
        lines.append(f"{'Conflict:  ' if i == 0 else INDENT}{d}")
    if item["human_decides"]:
        lines.append("Humans decide: " + "; ".join(item["human_decides"]))
    lines.append(f"Rules:     {', '.join(item['rules_fired']) or 'none'} | policy {policy_version} | ranker {ranker}")
    return "\n".join(lines)
