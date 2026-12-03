"""Step 3: split the script into scenes and write an image prompt for each."""
from __future__ import annotations

import json

from .common import Project, log, read_json, split_sentences, write_json
from .llm import LLM
from .script import narration_paragraphs

SYSTEM = """You are a storyboard artist for an animated documentary about shipwrecks.
For each narration chunk you design ONE illustration that matches what is being said.
Prompts are for an image model: describe the subject, action, setting, lighting and camera framing
in one or two concrete sentences (max 60 words). Never ask for text, captions or logos in the image.
Keep characters and the ship visually consistent using the visual bible."""

PROMPT = """VISUAL BIBLE:
{bible}

SCENES:
{scenes}

Return JSON: {{"scenes": [{{"id": <int>, "prompt": "<image prompt>",
"motion": "<one of: zoom_in, zoom_out, pan_left, pan_right>"}}]}} with one entry per scene id."""

MOTIONS = ["zoom_in", "pan_right", "zoom_out", "pan_left"]


def chunk_scenes(md: str, target_words: int) -> list[dict]:
    scenes = []
    for section, para in narration_paragraphs(md):
        buf: list[str] = []
        for sent in split_sentences(para):
            buf.append(sent)
            if sum(len(s.split()) for s in buf) >= target_words:
                scenes.append({"section": section, "text": " ".join(buf)})
                buf = []
        if buf:
            # merge a short tail into the previous scene of the same section
            tail = " ".join(buf)
            if scenes and scenes[-1]["section"] == section and len(tail.split()) < target_words / 3:
                scenes[-1]["text"] += " " + tail
            else:
                scenes.append({"section": section, "text": tail})
    for i, s in enumerate(scenes):
        s["id"] = i
    return scenes


def run(project: Project, cfg: dict, variant: str = "long", force: bool = False) -> None:
    out = project.path("storyboard", f"{variant}.json")
    if out.exists() and not force:
        log(f"storyboard[{variant}]: zaten var, atlanıyor")
        return
    sb = cfg["storyboard"]
    md = project.path("script", f"{variant}.md").read_text(encoding="utf-8")
    target = sb["words_per_scene"] if variant == "long" else max(12, sb["words_per_scene"] // 2)
    scenes = chunk_scenes(md, target)
    facts = read_json(project.path("research", "facts.json"))
    bible = json.dumps({"ship_name": facts.get("ship_name"), **(facts.get("visual_bible") or {})},
                       ensure_ascii=False, indent=1)
    llm = LLM(cfg)
    log(f"storyboard[{variant}]: {len(scenes)} sahne için görsel promptları yazılıyor (LLM)")
    batch = 8
    for start in range(0, len(scenes), batch):
        part = scenes[start:start + batch]
        listing = "\n".join(f"[{s['id']}] ({s['section']}) {s['text']}" for s in part)
        try:
            res = llm.chat_json(SYSTEM, PROMPT.format(bible=bible, scenes=listing), temperature=0.6)
            by_id = {int(x["id"]): x for x in res.get("scenes", []) if "id" in x}
        except Exception as e:  # noqa: BLE001
            log(f"storyboard: batch {start} başarısız ({e}), metin prompt olarak kullanılacak")
            by_id = {}
        for s in part:
            r = by_id.get(s["id"], {})
            s["prompt"] = r.get("prompt") or s["text"][:300]
            s["motion"] = r.get("motion") if r.get("motion") in MOTIONS else MOTIONS[s["id"] % 4]
    write_json(out, {"variant": variant, "style": sb["style"], "negative": sb["negative"], "scenes": scenes})
    log(f"storyboard[{variant}]: tamam -> {out}  (promptları elle düzenleyebilirsin)")
