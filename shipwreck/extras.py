"""Step 8: title ideas, description with chapters + sources, tags, thumbnail."""
from __future__ import annotations

import shutil

from .common import Project, log, read_json
from .llm import LLM

SYSTEM = "You are a YouTube strategist for a history documentary channel. Be honest, no clickbait lies."

PROMPT = """Video topic: {topic}
Script:
{script}

Return JSON: {{"titles": [5 title options, max 70 chars],
"description": "2 short paragraphs, no hashtags",
"tags": [15 tags],
"thumbnail_text": [3 options, max 4 words],
"thumbnail_scene_id": <int id of the most dramatic scene from the list below>}}

Scenes: {scenes}"""


def fmt(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def up_to_date(out, inputs: list, force: bool) -> bool:
    """False if youtube.md has to be written. An outdated one is kept, in case it was edited."""
    if force or not out.exists():
        return False
    if all(out.stat().st_mtime >= p.stat().st_mtime for p in inputs):
        log("extras: güncel, atlanıyor")
        return True
    shutil.copy(out, out.with_name("youtube_previous.md"))
    log("extras: video değişmiş, yenileniyor (eskisi: youtube_previous.md)")
    return False


def run(project: Project, cfg: dict, force: bool = False) -> None:
    out = project.path("output", "youtube.md")
    timing_p = project.path("audio", "long", "timing.json")
    if up_to_date(out, [timing_p], force):
        return
    facts = read_json(project.path("research", "facts.json"))
    sb = read_json(project.path("storyboard", "long.json"))
    timing = read_json(timing_p)
    script = project.path("script", "long.md").read_text(encoding="utf-8")
    scene_list = "; ".join(f"[{s['id']}] {s['prompt'][:80]}" for s in sb["scenes"])
    log("extras: başlık, açıklama ve etiketler (LLM)")
    r = LLM(cfg).chat_json(SYSTEM, PROMPT.format(topic=project.topic, script=script[:12000], scenes=scene_list[:6000]))

    starts = {sc["id"]: sc["start"] for sc in timing["scenes"]}
    chapters, seen = [], set()
    for s in sb["scenes"]:
        if s["section"] not in seen:
            seen.add(s["section"])
            chapters.append(f"{fmt(0 if not chapters else starts.get(s['id'], 0))} {s['section']}")

    md = ["# YouTube metadata", "", "## Title options", *[f"- {t}" for t in r.get("titles", [])], "",
          "## Description", "", r.get("description", ""), "", *chapters, "", "Sources:",
          *[f"- {s['title']}: {s['url']}" for s in facts.get("sources", [])], "",
          "## Tags", ", ".join(r.get("tags", [])), "",
          "## Thumbnail text ideas", *[f"- {t}" for t in r.get("thumbnail_text", [])]]
    out.write_text("\n".join(md) + "\n", encoding="utf-8")

    tid = r.get("thumbnail_scene_id")
    img = project.path("images", "long", f"scene_{int(tid):03d}.png") if isinstance(tid, (int, float)) else None
    if img and img.exists():
        shutil.copy(img, project.path("output", "thumbnail_base.png"))
    log(f"extras: tamam -> {out}")
