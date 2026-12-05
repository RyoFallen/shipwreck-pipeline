"""Tier list step 3: write the narration (long + shorts), fact-check it against the abstracts.

Long script layout (one markdown heading per section, the storyboard relies on these):
  ## Intro
  ## <item name>        one section per item, in reveal order, ending with its tier
  ## Sponsor            optional, from config tierlist.sponsor
  ## Recap
  ## Outro
"""
from __future__ import annotations

import json
import re

from ..common import Project, log, read_json
from ..script import words

WRITER_SYSTEM = """You write narration for a research-backed fitness and nutrition YouTube channel.
Voice: friendly, quick, plain English, a little dry humor. Like a smart friend who read the papers so
the viewer doesn't have to. Rules:
- Every factual claim must come from the evidence given. Do not add numbers, studies or mechanisms that
  are not in it. If evidence is weak, small or mixed, say so plainly.
- Describe studies the way a person would say them out loud ("a 2020 meta-analysis of 12 trials found...").
  Never read PMIDs, DOIs or journal abbreviations aloud.
- Jokes are welcome but must never carry a factual claim, and never mock people's bodies.
- No medical advice. For anything with real health risk, tell viewers to talk to a professional.
- Write for the ear: short sentences, no lists, no emojis, no stage directions, no markdown except the
  section headings requested. Spell out numbers that would be awkward to read aloud."""

LONG_PROMPT = """Write the full narration for a tier list video: {topic}
Outcome we are ranking for: {outcome}
Tiers, best to worst: {labels}. Items with no usable research go to the "{unproven}" row.

ITEMS IN REVEAL ORDER, WITH THEIR TIER AND EVIDENCE (JSON):
{items}

Requirements:
- Total length {min_w}-{max_w} words.
- Use exactly these markdown headings, each on its own line, in this order:
  ## Intro
{item_headings}
  ## Recap
  ## Outro
- Intro (60-110 words): a hook about why this topic is confusing, what the ranking is based on
  (actual studies, strongest designs count most), and a quick explanation of the tiers.
- Each item section ({per_min}-{per_max} words): what it is, what the research found, any catch, then
  end with a clear verdict sentence that names the tier, e.g. "That puts it in {example} tier."
- Recap (50-90 words): walk the final board quickly from top tier to bottom.
- Outro (30-60 words): one practical takeaway and a reminder that this is not medical advice.
  Do not ask viewers to like or subscribe.
Return only the script."""

SHORTS_PROMPT = """Write a YouTube Shorts narration (about {words} words, max 55 seconds) about ONE item from
the tier list "{topic}".

ITEM, TIER AND EVIDENCE (JSON):
{item}

Start with the heading line "## {name}" and then the narration. Open with a one-sentence hook question
in the first 2 seconds. Say what the research found in plain words, then the verdict naming the tier
({tier} tier). End with a punchy final line. No hashtags. Return only the heading and narration."""

CHECK_SYSTEM = "You are a strict fact-checker for a science-based fitness channel."

CHECK_PROMPT = """Compare the SCRIPT against the STUDY ABSTRACTS and the TIER DECISIONS. List every claim
in the script that is not supported by the abstracts, overstates them (e.g. "proven" when evidence is
small or mixed, wrong numbers, wrong study type, wrong population), or contradicts them. Also flag any
health advice that could be risky. Jokes that make no factual claim are fine. For each problem quote the
script sentence, explain the problem and suggest a corrected sentence.
If everything is supported, say "No issues found."

TIER DECISIONS:
{tiers}

STUDY ABSTRACTS:
{sources}

SCRIPT:
{script}"""

REVISE_PROMPT = """Here is a narration script and a fact-check report about it. Rewrite the script
applying EVERY fix in the report. Keep the headings, order, tone, jokes and length as close to the
original as possible. Return only the full revised script.

FACT-CHECK REPORT:
{report}

SCRIPT:
{script}"""

SPONSOR_PLACEHOLDER = "SPONSOR READ: replace this paragraph with your sponsor text before running tts."


def item_payload(entry: dict, item: dict) -> dict:
    return {
        "name": entry["name"], "tier": entry["tier"], "reason": entry.get("reason", ""),
        "description": item.get("description", ""), "summary": item.get("summary", ""),
        "limitations": item.get("limitations", []), "practicality": item.get("practicality", ""),
        "studies": [{"design": p["design"], "year": p["year"], "title": p["title"],
                     "finding": next((f["finding"] for f in item.get("findings", []) if f["pmid"] == p["pmid"]), ""),
                     "n": next((f.get("n") for f in item.get("findings", []) if f["pmid"] == p["pmid"]), "")}
                    for p in item.get("papers", [])],
    }


def load(project: Project):
    tiers = read_json(project.path("tiers", "tiers.json"))
    research = read_json(project.path("research", "items.json"))
    by_name = {i["name"].lower(): i for i in research["items"]}
    ordered = sorted(tiers["items"], key=lambda e: e.get("reveal", 0))
    return tiers, research, [(e, by_name.get(e["name"].lower(), {})) for e in ordered]


def pick_shorts_item(tiers: dict, pairs: list, choice: str | None):
    if choice and choice != "auto":
        for e, it in pairs:
            if e["name"].lower() == choice.lower():
                return e, it
        log(f"script: shorts maddesi '{choice}' bulunamadı, otomatik seçiliyor")
    rank = {lab: i for i, lab in enumerate(tiers["tiers"])}
    ranked = [(e, it) for e, it in pairs if e["tier"] in rank]
    if not ranked:
        return pairs[0]
    return min(ranked, key=lambda x: (rank[x[0]["tier"]], -x[1].get("best_level", 0)))


def insert_sponsor(md: str, text: str, after_items: int) -> str:
    """Insert a ## Sponsor section after the given number of item sections."""
    parts = re.split(r"(?m)^(?=## )", md)
    count, out, done = 0, [], False
    for p in parts:
        out.append(p)
        h = p.splitlines()[0].strip().lower() if p.strip() else ""
        if h.startswith("## ") and h not in ("## intro", "## recap", "## outro", "## sponsor"):
            count += 1
            if count == after_items and not done:
                out.append(f"## Sponsor\n\n{text.strip()}\n\n")
                done = True
    return "".join(out)


def run(project: Project, cfg: dict, force: bool = False) -> None:
    from ..llm import LLM

    tc = cfg["tierlist"]
    sc = cfg["script"]
    tiers, research, pairs = load(project)
    llm = LLM(cfg)
    labels = tiers["tiers"]

    long_p = project.path("script", "long.md")
    if force or not long_p.exists():
        n = max(1, len(pairs))
        min_w, max_w = tc.get("min_words", 1300), tc.get("max_words", 2000)
        per_min, per_max = max(70, (min_w - 200) // n), max(110, (max_w - 200) // n)
        log(f"script: tier list senaryosu yazılıyor ({n} madde, LLM)")
        text = llm.chat(WRITER_SYSTEM, LONG_PROMPT.format(
            topic=project.topic, outcome=tiers.get("outcome", ""), labels=", ".join(labels),
            unproven=tiers["unproven"], min_w=min_w, max_w=max_w, per_min=per_min, per_max=per_max,
            example=labels[min(2, len(labels) - 1)],
            item_headings="\n".join(f"  ## {e['name']}" for e, _ in pairs),
            items=json.dumps([item_payload(e, it) for e, it in pairs], ensure_ascii=False, indent=1)))
        sp = tc.get("sponsor") or {}
        if sp.get("enabled"):
            text = insert_sponsor(text, sp.get("text") or SPONSOR_PLACEHOLDER,
                                  sp.get("after_item") or max(1, len(pairs) // 2))
        long_p.write_text(text.strip() + "\n", encoding="utf-8")
        log(f"script: {words(text)} kelime (~{words(text) / 150:.1f} dk)")
        missing = [e["name"] for e, _ in pairs if f"## {e['name']}".lower() not in text.lower()]
        if missing:
            log(f"script: UYARI başlığı eksik maddeler: {', '.join(missing)}. long.md'de başlıkları düzelt.")
    else:
        log("script: uzun senaryo zaten var, atlanıyor")

    short_p = project.path("script", "shorts.md")
    if force or not short_p.exists():
        e, it = pick_shorts_item(tiers, pairs, tc.get("shorts_item"))
        log(f"script: shorts senaryosu yazılıyor: {e['name']} (LLM)")
        text = llm.chat(WRITER_SYSTEM, SHORTS_PROMPT.format(
            words=sc.get("shorts_words", 140), topic=project.topic, name=e["name"], tier=e["tier"],
            item=json.dumps(item_payload(e, it), ensure_ascii=False, indent=1)))
        if not text.lstrip().startswith("## "):
            text = f"## {e['name']}\n\n{text}"
        short_p.write_text(text.strip() + "\n", encoding="utf-8")

    review_p = project.path("script", "factcheck.md")
    if force or not review_p.exists():
        log("script: doğruluk kontrolü, özetlerle karşılaştırılıyor (LLM)")
        sources = project.path("research", "sources.md").read_text(encoding="utf-8")
        sources = sources[: tc.get("research", {}).get("max_factcheck_chars", 60000)]
        decisions = json.dumps([{k: e.get(k) for k in ("name", "tier", "reason", "pmids")} for e, _ in pairs],
                               ensure_ascii=False, indent=1)
        script_text = long_p.read_text(encoding="utf-8") + "\n\n# SHORTS\n" + short_p.read_text(encoding="utf-8")
        report = llm.chat(CHECK_SYSTEM, CHECK_PROMPT.format(tiers=decisions, sources=sources, script=script_text),
                          temperature=0.1)
        review_p.write_text("# Fact-check report\n\n" + report + "\n", encoding="utf-8")
        log(f"script: rapor -> {review_p}")

    draft_p = project.path("script", "long_draft.md")
    report = review_p.read_text(encoding="utf-8")
    if sc.get("auto_revise", True) and not draft_p.exists() and "no issues found" not in report.lower():
        log("script: rapordaki düzeltmeler senaryoya uygulanıyor (LLM)")
        original = long_p.read_text(encoding="utf-8")
        revised = llm.chat(WRITER_SYSTEM, REVISE_PROMPT.format(report=report, script=original), temperature=0.3)
        draft_p.write_text(original, encoding="utf-8")
        long_p.write_text(revised.strip() + "\n", encoding="utf-8")
        log(f"script: düzeltilmiş senaryo -> {long_p} (ilk hali: {draft_p.name}). Shorts'u elle kontrol et.")
