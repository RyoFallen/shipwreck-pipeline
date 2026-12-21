"""Step 3: split the script into scenes and write an image prompt for each."""
from __future__ import annotations

import json

from . import images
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
    sb = cfg["storyboard"]
    md = project.path("script", f"{variant}.md").read_text(encoding="utf-8")
    target = sb["words_per_scene"] if variant == "long" else max(12, sb["words_per_scene"] // 2)
    scenes = chunk_scenes(md, target)
    old = read_json(out) if out.exists() else None
    if old and not force and [s["text"] for s in old["scenes"]] == [s["text"] for s in scenes]:
        log(f"storyboard[{variant}]: güncel, atlanıyor")
        return
    if old:
        images.adopt(project, cfg, variant, old)  # so existing images can still be matched to their scenes
    base_seed = cfg["images"].get("seed", 42)
    for s in scenes:
        s["seed"] = base_seed + s["id"]
    style = {"style": sb["style"], "negative": sb["negative"]}
    if old and not force:
        # The script was edited: keep prompts (and so images) of scenes whose text did not change
        log(f"storyboard[{variant}]: senaryo değişmiş, değişen sahneler yenileniyor")
        style = {k: old[k] for k in style}
        same: dict[str, list[dict]] = {}
        for o in old["scenes"]:
            same.setdefault(o["text"], []).append(o)
        for s in scenes:
            if same.get(s["text"]):
                o = same[s["text"]].pop(0)
                s.update(prompt=o["prompt"], motion=o.get("motion"), seed=images.scene_seed(o, cfg))
    todo = [s for s in scenes if "prompt" not in s]
    facts = read_json(project.path("research", "facts.json"))
    bible = json.dumps({"ship_name": facts.get("ship_name"), **(facts.get("visual_bible") or {})},
                       ensure_ascii=False, indent=1)
    llm = LLM(cfg)
    log(f"storyboard[{variant}]: {len(todo)}/{len(scenes)} sahne için görsel promptları yazılıyor (LLM)")
    batch = 8
    for start in range(0, len(todo), batch):
        part = todo[start:start + batch]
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
    write_json(out, {"variant": variant, **style, "scenes": scenes})
    log(f"storyboard[{variant}]: tamam -> {out}  (promptları elle düzenleyebilirsin)")
