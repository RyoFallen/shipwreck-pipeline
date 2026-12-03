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

    sources = []
    main_text, main_url = wiki_page(titles[0], lang)
    sources.append({"title": titles[0], "url": main_url, "text": clean_wiki(main_text)})
    # Pull a couple of related pages (e.g. "Sinking of the X") if they look relevant
    key = titles[0].split("(")[0].strip().lower().replace("ss ", "").replace("rms ", "")
    for t in titles[1:]:
        if key.split()[-1] in t.lower() and len(sources) < 3:
            txt, url = wiki_page(t, lang)
            sources.append({"title": t, "url": url, "text": clean_wiki(txt)})
    for url in rc.get("extra_urls") or []:
        try:
            sources.append({"title": url, "url": url, "text": fetch_url_text(url)})
        except Exception as e:  # noqa: BLE001
            log(f"research: {url} alınamadı: {e}")

    budget = rc.get("max_source_chars", 40000)
    per = budget // len(sources)
    blob = "\n\n".join(f"### SOURCE {i+1}: {s['title']} ({s['url']})\n{s['text'][:per]}"
                       for i, s in enumerate(sources))
    project.path("research", "sources.md").write_text(
        f"# Sources for {project.topic}\n\n" + "\n".join(f"- [{s['title']}]({s['url']})" for s in sources)
        + "\n\n" + blob, encoding="utf-8")

    log(f"research: {len(sources)} kaynaktan bilgi çıkarılıyor (LLM)")
    facts = LLM(cfg).chat_json(FACTS_SYSTEM, FACTS_PROMPT.format(topic=project.topic, sources=blob),
                               temperature=0.2)
    facts["sources"] = [{"title": s["title"], "url": s["url"]} for s in sources]
    write_json(out_facts, facts)
    log(f"research: tamam -> {out_facts}")
