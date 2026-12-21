"""Tier list step 8: titles, description with chapters + full reference list, tags, thumbnail."""
from __future__ import annotations

import shutil

from ..common import Project, log, read_json
from ..extras import fmt, up_to_date
from ..llm import LLM

SYSTEM = ("You are a YouTube strategist for a science-based fitness channel. Titles are punchy but honest: "
          "never promise results the research doesn't support.")

PROMPT = """Tier list video: {topic}
Final board: {board}
Script:
{script}

Return JSON: {{"titles": [5 title options, max 70 chars],
"description": "2 short paragraphs, no hashtags",
"tags": [15 tags],
"thumbnail_text": [3 options, max 4 words]}}"""

DISCLAIMER = ("This video is for education and entertainment, not medical advice. Talk to a doctor or "
              "registered dietitian before changing your diet, training or supplements.")


def reference(p: dict) -> str:
    who = f"{p['first_author']}{' et al.' if p.get('n_authors', 1) > 1 else ''}"
    doi = f" https://doi.org/{p['doi']}" if p.get("doi") else ""
    return f"- {who} ({p['year']}). {p['title']} {p['journal']}. PMID {p['pmid']}{doi}"


def run(project: Project, cfg: dict, force: bool = False) -> None:
    out = project.path("output", "youtube.md")
    timing_p, tiers_p = project.path("audio", "long", "timing.json"), project.path("tiers", "tiers.json")
    if up_to_date(out, [timing_p, tiers_p], force):
        return
    tiers = read_json(tiers_p)
    research = read_json(project.path("research", "items.json"))
    sb = read_json(project.path("storyboard", "long.json"))
    timing = read_json(timing_p)
    script = project.path("script", "long.md").read_text(encoding="utf-8")
    order = tiers["tiers"] + [tiers["unproven"]]
    board = {lab: [e["name"] for e in tiers["items"] if e["tier"] == lab] for lab in order}
    board_s = "; ".join(f"{k}: {', '.join(v)}" for k, v in board.items() if v)

    log("extras: başlık, açıklama ve etiketler (LLM)")
    r = LLM(cfg).chat_json(SYSTEM, PROMPT.format(topic=project.topic, board=board_s, script=script[:12000]))

    starts = {sc["id"]: sc["start"] for sc in timing["scenes"]}
    chapters, seen = [], set()
    for s in sb["scenes"]:
        if s["section"] not in seen:
            seen.add(s["section"])
            chapters.append(f"{fmt(0 if not chapters else starts.get(s['id'], 0))} {s['section']}")

    refs, done = [], set()
    for it in research["items"]:
        ps = [p for p in it.get("papers", []) if p["pmid"] not in done]
        if not ps:
            continue
        refs.append(f"{it['name']}:")
        for p in ps:
            done.add(p["pmid"])
            refs.append(reference(p))
        refs.append("")

    md = ["# YouTube metadata", "", "## Title options", *[f"- {t}" for t in r.get("titles", [])], "",
          "## Description", "", r.get("description", ""), "",
          "Final board:", *[f"{k}: {', '.join(v)}" for k, v in board.items() if v], "",
          *chapters, "", "References:", *refs, DISCLAIMER, "",
          "## Tags", ", ".join(r.get("tags", [])), "",
          "## Thumbnail text ideas", *[f"- {t}" for t in r.get("thumbnail_text", [])]]
    out.write_text("\n".join(md) + "\n", encoding="utf-8")

    # thumbnail base: the full board (last board scene, usually the recap)
    boards = [s for s in sb["scenes"] if s["kind"] == "board"]
    if boards:
        img = project.path("images", "long", f"scene_{boards[-1]['id']:03d}.png")
        if img.exists():
            shutil.copy(img, project.path("output", "thumbnail_base.png"))
    log(f"extras: tamam -> {out}")
