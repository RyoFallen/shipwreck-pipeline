"""Tier list step 1: pick the items to rank, then find studies for each one.

1. The LLM turns the topic into 6-12 items, each with a PubMed search query.
2. For every item we search PubMed (free, no key needed), preferring meta-analyses,
   systematic reviews and RCTs, and fetch the abstracts.
3. Semantic Scholar adds citation counts and open-access links (best effort).
4. The LLM extracts findings ONLY from those abstracts, each tied to a PMID.

Output: research/items.json (everything), research/sources.md (all abstracts, used by the
fact-checker). Both are plain files you can read and edit.
"""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET

import requests

from ..common import Project, log, read_json, write_json
from ..llm import LLM

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
S2_BATCH = "https://api.semanticscholar.org/graph/v1/paper/batch"
UA = {"User-Agent": "shipwreck-video-pipeline/0.2 (open-source research script)"}

STRONG_FILTER = ("(meta-analysis[pt] OR systematic review[pt] OR randomized controlled trial[pt])")

# Evidence level from PubMed publication types (higher = stronger)
LEVELS = [
    ("Meta-Analysis", 5, "meta-analysis"),
    ("Systematic Review", 4, "systematic review"),
    ("Randomized Controlled Trial", 3, "RCT"),
    ("Controlled Clinical Trial", 2, "controlled trial"),
    ("Clinical Trial", 2, "clinical trial"),
    ("Observational Study", 1, "observational study"),
    ("Review", 1, "narrative review"),
]


def evidence_level(pub_types: list[str]) -> tuple[int, str]:
    for name, lvl, label in LEVELS:
        if name in pub_types:
            return lvl, label
    return 1, "other study"


# ---------------------------------------------------------------- PubMed

class PubMed:
    def __init__(self, rc: dict):
        self.params = {"tool": "shipwreck-video-pipeline"}
        if rc.get("ncbi_email"):
            self.params["email"] = rc["ncbi_email"]
        if rc.get("ncbi_api_key"):
            self.params["api_key"] = rc["ncbi_api_key"]
        # NCBI allows 3 requests/s without a key, 10 with one
        self.gap = 0.12 if rc.get("ncbi_api_key") else 0.4
        self._last = 0.0

    def _get(self, endpoint: str, **params) -> requests.Response:
        wait = self.gap - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        for attempt in range(4):
            self._last = time.time()
            r = requests.get(f"{EUTILS}/{endpoint}", headers=UA, timeout=60, params={**self.params, **params})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r
        r.raise_for_status()
        return r

    def search(self, term: str, retmax: int) -> list[str]:
        r = self._get("esearch.fcgi", db="pubmed", term=term, retmode="json", retmax=retmax, sort="relevance")
        return r.json().get("esearchresult", {}).get("idlist", [])

    def fetch(self, pmids: list[str]) -> list[dict]:
        if not pmids:
            return []
        r = self._get("efetch.fcgi", db="pubmed", id=",".join(pmids), retmode="xml")
        return parse_pubmed_xml(r.text)


def _text(el) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def parse_pubmed_xml(xml: str) -> list[dict]:
    out = []
    root = ET.fromstring(xml)
    for art in root.iter("PubmedArticle"):
        mc = art.find("MedlineCitation")
        a = mc.find("Article")
        parts = []
        for ab in a.findall("Abstract/AbstractText"):
            label = ab.get("Label")
            parts.append(f"{label}: {_text(ab)}" if label else _text(ab))
        abstract = "\n".join(p for p in parts if p)
        pub = a.find("Journal/JournalIssue/PubDate")
        year = _text(pub.find("Year")) if pub is not None else ""
        if not year and pub is not None:
            year = _text(pub.find("MedlineDate"))[:4]
        authors = [_text(x.find("LastName")) for x in a.findall("AuthorList/Author") if x.find("LastName") is not None]
        doi = ""
        for aid in art.findall("PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi":
                doi = _text(aid)
        pmc = next((_text(x) for x in art.findall("PubmedData/ArticleIdList/ArticleId") if x.get("IdType") == "pmc"), "")
        types = [_text(x) for x in a.findall("PublicationTypeList/PublicationType")]
        lvl, label = evidence_level(types)
        pmid = _text(mc.find("PMID"))
        out.append({
            "pmid": pmid, "title": _text(a.find("ArticleTitle")), "journal": _text(a.find("Journal/Title")),
            "journal_abbrev": _text(a.find("Journal/ISOAbbreviation")), "year": year,
            "first_author": authors[0] if authors else "", "n_authors": len(authors),
            "doi": doi, "pmcid": pmc, "pub_types": types, "level": lvl, "design": label,
            "abstract": abstract, "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        })
    return out


def semantic_scholar(papers: list[dict], rc: dict) -> None:
    """Add citation_count / open_access_pdf / tldr in place. Never fails the run."""
    if not papers or not rc.get("semantic_scholar", True):
        return
    headers = dict(UA)
    if rc.get("s2_api_key"):
        headers["x-api-key"] = rc["s2_api_key"]
    for start in range(0, len(papers), 400):
        chunk = papers[start:start + 400]
        try:
            r = requests.post(S2_BATCH, headers=headers, timeout=60,
                              params={"fields": "citationCount,openAccessPdf,tldr"},
                              json={"ids": [f"PMID:{p['pmid']}" for p in chunk]})
            if r.status_code == 429:
                time.sleep(3)
                r = requests.post(S2_BATCH, headers=headers, timeout=60,
                                  params={"fields": "citationCount,openAccessPdf,tldr"},
                                  json={"ids": [f"PMID:{p['pmid']}" for p in chunk]})
            r.raise_for_status()
            for p, info in zip(chunk, r.json()):
                if not info:
                    continue
                p["citation_count"] = info.get("citationCount")
                if (info.get("openAccessPdf") or {}).get("url"):
                    p["open_access_pdf"] = info["openAccessPdf"]["url"]
                if (info.get("tldr") or {}).get("text"):
                    p["tldr"] = info["tldr"]["text"]
        except Exception as e:  # noqa: BLE001
            log(f"research: Semantic Scholar atlandı ({e})")
            return


# ---------------------------------------------------------------- LLM prompts

PLAN_SYSTEM = """You are a sports-nutrition researcher planning a research-backed tier list video.
You pick items that viewers actually argue about, and write precise PubMed queries for them."""

PLAN_PROMPT = """Topic of the tier list: {topic}

Pick {min_items}-{max_items} distinct items to rank (methods, foods, supplements, habits... whatever
fits the topic). Mix popular ones, controversial ones and a couple of surprising ones. Avoid items that
are the same thing under two names.

For each item write a PubMed search query using title/abstract field tags and synonyms, for example:
(creatine[tiab]) AND (muscle mass[tiab] OR lean mass[tiab] OR hypertrophy[tiab])
Do NOT add publication-type filters; the program adds those.

Return JSON:
{{"title": "short video title idea",
  "outcome": "the main outcome the ranking is about, e.g. 'muscle gain with minimal fat gain'",
  "items": [{{"name": "short display name (max 4 words)",
              "description": "one sentence: what it is",
              "query": "PubMed query"}}]}}"""

EXTRACT_SYSTEM = """You are a careful evidence reviewer. You extract findings ONLY from the abstracts
provided. Never use outside knowledge, never invent numbers, sample sizes or effect sizes. If the
abstracts do not answer the question, say so. Note limitations stated in the abstracts."""

EXTRACT_PROMPT = """Tier list topic: {topic}
Outcome being judged: {outcome}
Item: {name} ({description})

ABSTRACTS:
{abstracts}

Return JSON:
{{"relevant": [list of PMIDs (strings) that actually study this item for this outcome],
  "findings": [{{"pmid": "PMID", "finding": "one plain-English sentence stating what this study found",
                 "population": "who was studied, e.g. 'trained young men' or 'not stated'",
                 "n": "number of participants or studies as stated, else 'not stated'",
                 "direction": "positive | negative | no effect | mixed"}}],
  "summary": "2-3 sentences: what the evidence says overall, how strong and consistent it is",
  "limitations": ["short limitation stated or obvious from the abstracts (e.g. small samples, short duration)"],
  "practicality": "one sentence on cost/effort/side effects ONLY if mentioned in the abstracts, else ''"}}"""


def abstracts_block(papers: list[dict], max_chars: int) -> str:
    per = max(600, max_chars // max(1, len(papers)))
    return "\n\n".join(
        f"[PMID {p['pmid']}] {p['title']} ({p['first_author']} et al., {p['journal_abbrev'] or p['journal']}, "
        f"{p['year']}; {p['design']})\n{p['abstract'][:per]}" for p in papers)


def find_papers(pm: PubMed, query: str, rc: dict) -> list[dict]:
    per_item = rc.get("papers_per_item", 6)
    years = f" AND {rc['min_year']}:3000[dp]" if rc.get("min_year") else ""
    base = f"({query}) AND hasabstract AND humans[mh]{years}"
    ids = pm.search(f"{base} AND {STRONG_FILTER}", per_item)
    if len(ids) < max(2, per_item // 2):
        # widen: drop the design filter, then drop the humans filter
        for term in (base, f"({query}) AND hasabstract{years}"):
            more = [i for i in pm.search(term, per_item * 2) if i not in ids]
            ids += more[: per_item - len(ids)]
            if len(ids) >= per_item:
                break
    papers = pm.fetch(ids)
    papers.sort(key=lambda p: (-p["level"], -(int(p["year"]) if p["year"][:4].isdigit() else 0)))
    return papers


def run(project: Project, cfg: dict, force: bool = False) -> None:
    out = project.path("research", "items.json")
    if out.exists() and not force:
        log("research: zaten var, atlanıyor (--force ile yeniden üret)")
        return
    tc = cfg["tierlist"]
    rc = tc.get("research", {})
    llm = LLM(cfg)

    plan_p = project.path("research", "plan.json")
    if plan_p.exists() and not force:
        plan = read_json(plan_p)
        log(f"research: mevcut plan kullanılıyor ({len(plan['items'])} madde) -> {plan_p}")
    else:
        log(f"research: sıralanacak maddeler seçiliyor (LLM): {project.topic}")
        plan = llm.chat_json(PLAN_SYSTEM, PLAN_PROMPT.format(
            topic=project.topic, min_items=tc.get("min_items", 6), max_items=tc.get("max_items", 10)),
            temperature=0.6)
        for it in tc.get("extra_items") or []:
            plan["items"].append(it if isinstance(it, dict) else {"name": it, "description": "", "query": f"{it}[tiab]"})
        write_json(plan_p, plan)
        log(f"research: {len(plan['items'])} madde -> {plan_p} (düzenleyip tekrar çalıştırabilirsin)")

    pm = PubMed(rc)
    items, all_papers = [], []
    for n, it in enumerate(plan["items"], 1):
        log(f"research: [{n}/{len(plan['items'])}] PubMed: {it['name']}")
        try:
            papers = find_papers(pm, it["query"], rc)
        except Exception as e:  # noqa: BLE001
            log(f"research: {it['name']} için PubMed hatası: {e}")
            papers = []
        semantic_scholar(papers, rc)
        if papers:
            ev = llm.chat_json(EXTRACT_SYSTEM, EXTRACT_PROMPT.format(
                topic=project.topic, outcome=plan.get("outcome", ""), name=it["name"],
                description=it.get("description", ""),
                abstracts=abstracts_block(papers, rc.get("max_abstract_chars", 14000))), temperature=0.1)
        else:
            ev = {"relevant": [], "findings": [], "summary": "No studies with abstracts were found.",
                  "limitations": ["no research found"], "practicality": ""}
        known = {p["pmid"] for p in papers}
        relevant = [str(x) for x in ev.get("relevant", []) if str(x) in known]
        findings = [f for f in ev.get("findings", []) if str(f.get("pmid")) in relevant]
        used = [p for p in papers if p["pmid"] in relevant]
        items.append({
            **it, "papers": used, "other_papers": [p["pmid"] for p in papers if p["pmid"] not in relevant],
            "findings": findings, "summary": ev.get("summary", ""), "limitations": ev.get("limitations", []),
            "practicality": ev.get("practicality", ""),
            "best_level": max((p["level"] for p in used), default=0),
            "best_design": max(used, key=lambda p: p["level"])["design"] if used else "none",
        })
        all_papers += papers

    write_json(out, {"topic": project.topic, "title": plan.get("title", project.topic),
                     "outcome": plan.get("outcome", ""), "items": items})

    seen, lines = set(), [f"# Sources for {project.topic}", ""]
    for p in all_papers:
        if p["pmid"] in seen:
            continue
        seen.add(p["pmid"])
        lines += [f"### PMID {p['pmid']}: {p['title']}",
                  f"{p['first_author']} et al., {p['journal']}, {p['year']} ({p['design']}). {p['url']}", "",
                  p["abstract"], ""]
    project.path("research", "sources.md").write_text("\n".join(lines), encoding="utf-8")
    weak = [i["name"] for i in items if not i["papers"]]
    log(f"research: tamam -> {out} ({len(seen)} çalışma)" + (f". Kanıt bulunamayan: {', '.join(weak)}" if weak else ""))
