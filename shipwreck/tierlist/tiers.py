"""Tier list step 2: give every item a tier, with a reason and the studies behind it.

The LLM proposes a tier from evidence strength, effect size and practicality. Then hard rules
apply (config tierlist.min_level): an item can't reach a high tier without strong study designs
behind it, and an item with no relevant studies goes to the "unproven" row.

Output: tiers/tiers.json. Edit it freely (move items, rewrite reasons) before running script.
"""
from __future__ import annotations

import json

from ..common import Project, log, read_json, write_json
from ..llm import LLM

SYSTEM = """You rank items for a research-backed tier list. You are fair, specific and consistent.
Base every judgement ONLY on the evidence summaries given. Strong designs (meta-analyses, RCTs)
with meaningful, consistent effects rank high. Small, mixed or indirect evidence ranks in the middle.
Evidence of no effect or of harm ranks low. Practicality (cost, effort, side effects) can move an item
by at most one tier, and only when the evidence mentions it."""

PROMPT = """Tier list: {topic}
Outcome being judged: {outcome}
Tiers from best to worst: {labels}

ITEMS AND EVIDENCE:
{items}

Return JSON:
{{"items": [{{"name": "exact item name",
              "tier": "one of {labels}",
              "reason": "one or two sentences explaining the tier, citing what the studies found",
              "verdict": "a short on-screen verdict, max 7 words",
              "pmids": ["PMIDs that most support this ranking (max 3)"]}}]}}"""


def evidence_digest(it: dict) -> str:
    finds = "\n".join(f"  - [PMID {f['pmid']}] {f['finding']} (n: {f.get('n', '?')}, {f.get('population', '')})"
                      for f in it.get("findings", [])) or "  - no relevant findings"
    designs = ", ".join(f"{p['design']} {p['year']}" for p in it.get("papers", [])) or "none"
    return (f"### {it['name']}: {it.get('description', '')}\nStudy designs: {designs}\n"
            f"Summary: {it.get('summary', '')}\nFindings:\n{finds}\n"
            f"Limitations: {'; '.join(it.get('limitations', []))}\nPracticality: {it.get('practicality', '')}")


def apply_rules(entry: dict, item: dict, labels: list[str], min_level: dict, unproven: str) -> None:
    if not item.get("papers"):
        entry["tier"], entry["rule"] = unproven, "no relevant studies found"
        return
    if entry["tier"] not in labels:
        entry["tier"] = labels[len(labels) // 2]
        entry["rule"] = "LLM returned an unknown tier; set to middle"
    lvl = item.get("best_level", 0)
    idx = labels.index(entry["tier"])
    while idx < len(labels) - 1 and lvl < int(min_level.get(labels[idx], 0)):
        idx += 1
    if labels[idx] != entry["tier"]:
        entry["rule"] = (f"capped from {entry['tier']} to {labels[idx]}: best evidence is a "
                         f"{item.get('best_design')}, {entry['tier']} needs level {min_level[entry['tier']]}+")
        entry["tier"] = labels[idx]


def run(project: Project, cfg: dict, force: bool = False) -> None:
    out = project.path("tiers", "tiers.json")
    if out.exists() and not force:
        log("tiers: zaten var, atlanıyor (tiers.json'u elle düzenleyebilirsin)")
        return
    tc = cfg["tierlist"]
    labels = [t["label"] for t in tc["tiers"]]
    unproven = tc.get("unproven", {}).get("label", "?")
    res = read_json(project.path("research", "items.json"))

    with_evidence = [i for i in res["items"] if i.get("papers")]
    proposed = {}
    if with_evidence:
        log(f"tiers: {len(with_evidence)} madde sıralanıyor (LLM)")
        r = LLM(cfg).chat_json(SYSTEM, PROMPT.format(
            topic=project.topic, outcome=res.get("outcome", ""), labels=", ".join(labels),
            items="\n\n".join(evidence_digest(i) for i in with_evidence)), temperature=0.2)
        proposed = {e.get("name", "").lower(): e for e in r.get("items", [])}

    entries = []
    for it in res["items"]:
        e = dict(proposed.get(it["name"].lower()) or {})
        e["name"] = it["name"]
        e.setdefault("tier", labels[len(labels) // 2])
        if not it.get("papers"):
            e.update(reason="We couldn't find solid research on this, so it can't be ranked yet.",
                     verdict="Not enough evidence", pmids=[])
        known = {p["pmid"] for p in it.get("papers", [])}
        e["pmids"] = [str(p) for p in e.get("pmids", []) if str(p) in known] or [p["pmid"] for p in it.get("papers", [])[:2]]
        e.setdefault("reason", it.get("summary", ""))
        e.setdefault("verdict", "")
        apply_rules(e, it, labels, tc.get("min_level", {}), unproven)
        e["best_design"] = it.get("best_design", "none")
        entries.append(e)

    order = labels + [unproven]
    rank = {lab: i for i, lab in enumerate(order)}
    mode = tc.get("reveal_order", "worst_first")
    if mode == "worst_first":
        # weakest first, best item last for the payoff; unproven items get revealed early
        entries.sort(key=lambda e: (e["tier"] != unproven, -rank[e["tier"]]))
    elif mode == "best_first":
        entries.sort(key=lambda e: rank[e["tier"]])
    for i, e in enumerate(entries):
        e["reveal"] = i

    write_json(out, {"topic": project.topic, "title": res.get("title"), "outcome": res.get("outcome"),
                     "tiers": labels, "unproven": unproven, "items": entries})
    capped = [e["name"] for e in entries if e.get("rule", "").startswith("capped")]
    log(f"tiers: tamam -> {out}" + (f" (kural nedeniyle düşürülen: {', '.join(capped)})" if capped else ""))
    board = {lab: [e["name"] for e in entries if e["tier"] == lab] for lab in order}
    log("tiers: " + json.dumps({k: v for k, v in board.items() if v}, ensure_ascii=False))
