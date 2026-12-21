"""Step 1: gather sources (Wikipedia + optional URLs) and extract a fact sheet."""
from __future__ import annotations

import html
import re

import requests

from .common import Project, log, write_json
from .llm import LLM

UA = {"User-Agent": "shipwreck-video-pipeline/0.1 (open-source research script)"}


def wiki_search(query: str, lang: str = "en", limit: int = 5) -> list[str]:
    r = requests.get(f"https://{lang}.wikipedia.org/w/api.php", headers=UA, timeout=30, params={
        "action": "query", "list": "search", "srsearch": query, "srlimit": limit, "format": "json"})
    r.raise_for_status()
    return [h["title"] for h in r.json()["query"]["search"]]


def wiki_page(title: str, lang: str = "en") -> tuple[str, str]:
    r = requests.get(f"https://{lang}.wikipedia.org/w/api.php", headers=UA, timeout=30, params={
        "action": "query", "prop": "extracts|info", "explaintext": 1, "inprop": "url",
        "redirects": 1, "titles": title, "format": "json"})
    r.raise_for_status()
    page = next(iter(r.json()["query"]["pages"].values()))
    return page.get("extract", ""), page.get("fullurl", "")


def fetch_url_text(url: str) -> str:
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    t = re.sub(r"(?is)<(script|style|nav|footer|header).*?</\1>", " ", r.text)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def clean_wiki(text: str) -> str:
    # Drop trailing reference-ish sections
    cut = re.split(r"\n==+\s*(See also|References|Notes|Further reading|External links|Bibliography|Sources)\s*==+",
                   text)[0]
    return cut.strip()


FACTS_SYSTEM = """You are a meticulous maritime historian. Extract ONLY facts that are
explicitly supported by the provided sources. Never invent names, numbers or dates.
If sources disagree, record both values and note the disagreement."""

FACTS_PROMPT = """Topic: {topic}

SOURCES:
{sources}

Return JSON with this shape:
{{
  "ship_name": str,
  "ship_type": str,
  "built": str, "owner": str, "route": str,
  "date_of_loss": str, "location": str,
  "people_aboard": str, "deaths": str, "survivors": str,
  "cause": str,
  "timeline": [{{"when": str, "event": str}}],
  "key_people": [{{"name": str, "role": str, "detail": str}}],
  "human_stories": [str],
  "aftermath": [str],
  "disputed_points": [str],
  "surprising_facts": [str],
  "visual_bible": {{
     "ship_appearance": "concise visual description of the ship for an illustrator (hull color, funnels, masts, size, era)",
     "era_clothing": str,
     "environment": "weather, sea state, time of day at the disaster"
  }}
}}"""


SELECT_SYSTEM = """You choose sources for a documentary about one specific shipwreck. Keep only pages about
that ship, its loss, its wreck, or another vessel or person directly involved in the disaster. Reject the ship's
namesakes (people, places, other ships with the same name), films, books and general topics."""

SELECT_PROMPT = """Topic: {topic}

CANDIDATE PAGES:
{pages}

Return JSON: {{"main": <number of the page about the ship or disaster itself>,
"related": [<numbers of other relevant pages, most useful first>]}}"""

EVENT = re.compile(r"\b(sinking|wreck|loss|collision|disaster|foundering|capsizing|grounding|burning)\b", re.I)


def select_pages(topic: str, pages: list[dict], llm: LLM, limit: int = 3) -> list[dict]:
    """Main page first, then the related ones. Search results alone also contain namesakes and films."""
    if len(pages) < 2:
        return pages
    listing = "\n\n".join(f"[{i}] {p['title']}\n{p['text'][:400]}" for i, p in enumerate(pages))
    try:
        r = llm.chat_json(SELECT_SYSTEM, SELECT_PROMPT.format(topic=topic, pages=listing), temperature=0.1)
        order = [int(r["main"]), *(int(i) for i in r.get("related") or [])]
        if not all(0 <= i < len(pages) for i in order):
            raise ValueError(f"unknown page number in {order}")
    except Exception as e:  # noqa: BLE001
        log(f"research: kaynak seçimi başarısız ({e}), sadece ana sayfa ve olay sayfaları kullanılacak")
        name = re.sub(r"^(ss|rms|ms|mv|hms|uss|mts)\s+", "", pages[0]["title"].split("(")[0].strip().lower())
        order = [0, *(i for i, p in enumerate(pages) if i and name in p["title"].lower() and EVENT.search(p["title"]))]
    return [pages[i] for i in dict.fromkeys(order)][:limit]


def share_budget(lengths: list[int], budget: int, main_share: float = 0.7) -> list[int]:
    """Characters kept per source. The first (main) source gets at least main_share of the budget if it
    needs it, and whatever a short source leaves unused goes to the others."""
    if sum(lengths) <= budget:
        return list(lengths)
    main_min = min(lengths[0], int(budget * main_share)) if len(lengths) > 1 else budget
    keep, left = [0] * len(lengths), budget - main_min
    others = sorted(range(1, len(lengths)), key=lambda i: lengths[i])
    for n, i in enumerate(others):  # shortest first, so its unused part is passed on
        keep[i] = min(lengths[i], left // (len(others) - n))
        left -= keep[i]
    keep[0] = min(lengths[0], main_min + left)
    return keep


def run(project: Project, cfg: dict, force: bool = False) -> None:
    out_facts = project.path("research", "facts.json")
    if out_facts.exists() and not force:
        log("research: zaten var, atlanıyor (--force ile yeniden üret)")
        return
    rc = cfg["research"]
    lang = rc.get("language", "en")
    log(f"research: Wikipedia'da aranıyor: {project.topic}")
    titles = wiki_search(project.topic, lang)
    if not titles:
        raise SystemExit("Wikipedia'da sonuç bulunamadı. Konuyu daha açık yaz (örn. 'SS Andrea Doria').")

    pages = []
    for t in titles:
        txt, url = wiki_page(t, lang)
        if txt.strip() and url not in {p["url"] for p in pages}:
            pages.append({"title": t, "url": url, "text": clean_wiki(txt)})
    if not pages:
        raise SystemExit("Wikipedia sayfaları boş döndü. Konuyu daha açık yaz (örn. 'SS Andrea Doria').")
    llm = LLM(cfg)
    sources = select_pages(project.topic, pages, llm)
    log("research: kaynaklar: " + ", ".join(s["title"] for s in sources))
    for url in rc.get("extra_urls") or []:
        try:
            sources.append({"title": url, "url": url, "text": fetch_url_text(url)})
        except Exception as e:  # noqa: BLE001
            log(f"research: {url} alınamadı: {e}")

    budget = rc.get("max_source_chars", 40000)
    keep = share_budget([len(s["text"]) for s in sources], budget)
    for s, k in zip(sources, keep):
        if k < len(s["text"]):
            log(f"research: {s['title']} kısaltıldı ({k}/{len(s['text'])} karakter, research.max_source_chars)")
    blob = "\n\n".join(f"### SOURCE {i+1}: {s['title']} ({s['url']})\n{s['text'][:k]}"
                       for i, (s, k) in enumerate(zip(sources, keep)))
    project.path("research", "sources.md").write_text(
        f"# Sources for {project.topic}\n\n" + "\n".join(f"- [{s['title']}]({s['url']})" for s in sources)
        + "\n\n" + blob, encoding="utf-8")

    log(f"research: {len(sources)} kaynaktan bilgi çıkarılıyor (LLM)")
    facts = llm.chat_json(FACTS_SYSTEM, FACTS_PROMPT.format(topic=project.topic, sources=blob),
                          temperature=0.2)
    facts["sources"] = [{"title": s["title"], "url": s["url"]} for s in sources]
    write_json(out_facts, facts)
    log(f"research: tamam -> {out_facts}")
