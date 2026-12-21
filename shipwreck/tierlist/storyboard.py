"""Tier list step 4: split the script into scenes and decide what each scene shows.

No image prompts here: every visual is drawn in code (tierlist/visuals.py). Scene kinds:
  title    big title card (first intro scene)
  board    the tier board with the items revealed so far (intro, recap, outro)
  item     item intro card: name, what it is, how much evidence there is
  study    citation card for one study: design, title, authors, journal, year, finding, PMID
  drop     the item's card drops into its tier row (animated)
  sponsor  plain card behind the sponsor read
"""
from __future__ import annotations

import difflib

from ..common import Project, digest, log, read_json, write_json
from ..storyboard import chunk_scenes
from .script import SPONSOR_PLACEHOLDER


def match_item(section: str, names: list[str]) -> str | None:
    low = {n.lower(): n for n in names}
    if section.lower() in low:
        return low[section.lower()]
    close = difflib.get_close_matches(section.lower(), list(low), n=1, cutoff=0.6)
    return low[close[0]] if close else None


def run(project: Project, cfg: dict, variant: str = "long", force: bool = False) -> None:
    out = project.path("storyboard", f"{variant}.json")
    script_p = project.path("script", f"{variant}.md")
    md = script_p.read_text(encoding="utf-8")
    if SPONSOR_PLACEHOLDER in md:
        raise SystemExit("script/long.md içinde sponsor yer tutucusu duruyor. Metni yaz ya da "
                         "config'te tierlist.sponsor.enabled: false yap, sonra storyboard'u tekrar çalıştır.")
    tiers_p = project.path("tiers", "tiers.json")
    tiers = read_json(tiers_p)
    if tiers_p.stat().st_mtime > script_p.stat().st_mtime:
        log(f"storyboard[{variant}]: UYARI tiers.json senaryodan yeni. Sıralamayı değiştirdiysen senaryo eski "
            "sıralamayı anlatıyor olabilir: --from script --force ile yeniden yaz ya da elle düzelt.")
    research = read_json(project.path("research", "items.json"))
    papers = {i["name"]: i.get("papers", []) for i in research["items"]}
    entries = {e["name"]: e for e in tiers["items"]}
    names = list(entries)

    target = cfg["storyboard"]["words_per_scene"]
    if variant == "shorts":
        target = max(12, target // 2)
    source = digest(md, tiers, papers, target)
    if out.exists() and not force and read_json(out).get("source") == source:
        log(f"storyboard[{variant}]: güncel, atlanıyor")
        return
    chunks = chunk_scenes(md, target)

    # group consecutive chunks by section
    groups: list[tuple[str, list[dict]]] = []
    for c in chunks:
        if groups and groups[-1][0] == c["section"]:
            groups[-1][1].append(c)
        else:
            groups.append((c["section"], [c]))

    revealed: list[str] = []
    scenes: list[dict] = []
    for section, group in groups:
        item = match_item(section, names)
        key = section.lower()
        if item:
            e = entries[item]
            ordered = sorted(papers.get(item, []), key=lambda p: (p["pmid"] not in e.get("pmids", []), -p["level"]))
            for k, c in enumerate(group):
                last = k == len(group) - 1
                if last:
                    kind = "drop"
                elif k == 0:
                    kind = "item"
                else:
                    kind = "study" if ordered else "board"   # no studies: cut back to the board
                s = {**c, "kind": kind, "item": item}
                if kind == "board":
                    s["revealed"] = list(revealed)
                if kind == "study":
                    s["pmid"] = ordered[(k - 1) % len(ordered)]["pmid"]
                if kind == "drop":
                    # shorts: show the rest of the board as context for the one item
                    s["revealed"] = [n for n in names if n != item] if variant == "shorts" else list(revealed)
                scenes.append(s)
            if item not in revealed:
                revealed.append(item)
        elif key == "sponsor":
            scenes += [{**c, "kind": "sponsor"} for c in group]
        else:
            # intro / recap / outro and anything unknown: show the board as it stands
            for k, c in enumerate(group):
                kind = "title" if (key in ("intro", "hook") and k == 0 and variant == "long") else "board"
                full = key in ("recap", "outro")
                scenes.append({**c, "kind": kind, "revealed": names if full else list(revealed)})

    for i, s in enumerate(scenes):
        s["id"] = i
        s["motion"] = "drop" if s["kind"] == "drop" else ("static" if s["kind"] == "board" else "zoom_in")
        s["zoom"] = 1.0 if s["kind"] in ("board", "drop") else 1.04
        s["prompt"] = f"{s['kind']}: {s.get('item') or s['section']}"   # used by extras / logs
    unmatched = sorted({g[0] for g in groups} - {"Intro", "Hook", "Recap", "Outro", "Sponsor"}
                       - {s["section"] for s in scenes if s.get("item")})
    if unmatched:
        log(f"storyboard[{variant}]: UYARI şu başlıklar bir maddeyle eşleşmedi: {', '.join(unmatched)}")
    write_json(out, {"variant": variant, "format": "tierlist", "source": source, "scenes": scenes})
    log(f"storyboard[{variant}]: {len(scenes)} sahne -> {out}")
