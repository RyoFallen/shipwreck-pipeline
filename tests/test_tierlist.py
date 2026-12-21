"""End-to-end smoke test of the tier list format with a fake LLM and fake PubMed.

Runs every step (research -> extras) with silent dummy TTS and real FFmpeg.
  pip install pytest && pytest -q tests
"""
from __future__ import annotations

import json
import re
import shutil

import pytest
import yaml

from shipwreck import cli, llm as llm_mod
from shipwreck.common import ROOT
from shipwreck.tierlist import research, script as t_script, tiers as t_tiers

ITEMS = [
    {"name": "Slow Surplus", "description": "Eating a few hundred calories above maintenance.", "query": "surplus[tiab]"},
    {"name": "Creatine", "description": "A cheap, well studied supplement.", "query": "creatine[tiab]"},
    {"name": "Dirty Bulk", "description": "Eating everything in sight.", "query": "overfeeding[tiab]"},
    {"name": "Moon Water", "description": "Water left out under a full moon.", "query": "moonwater[tiab]"},
]
PMIDS = {"surplus": ["101", "102"], "creatine": ["201", "202", "203"], "overfeeding": ["301"], "moonwater": []}
TYPES = {"1": "Meta-Analysis", "2": "Randomized Controlled Trial", "3": "Observational Study"}


def article(pmid: str) -> str:
    ptype = TYPES[pmid[-1]] if pmid[-1] in TYPES else "Review"
    return f"""<PubmedArticle><MedlineCitation><PMID>{pmid}</PMID><Article>
<Journal><JournalIssue><PubDate><Year>2021</Year></PubDate></JournalIssue><Title>Journal of Testing</Title>
<ISOAbbreviation>J Test</ISOAbbreviation></Journal><ArticleTitle>Effects of thing {pmid} on lean mass in trained adults: a study</ArticleTitle>
<Abstract><AbstractText Label="RESULTS">Thing {pmid} increased lean mass by 1 kg in 40 participants.</AbstractText></Abstract>
<AuthorList><Author><LastName>Smith</LastName></Author><Author><LastName>Lee</LastName></Author></AuthorList>
<PublicationTypeList><PublicationType>Journal Article</PublicationType><PublicationType>{ptype}</PublicationType></PublicationTypeList>
</Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1000/{pmid}</ArticleId></ArticleIdList></PubmedData></PubmedArticle>"""


class Resp:
    def __init__(self, status=200, js=None, text=""):
        self.status_code, self._js, self.text = status, js, text

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def fake_get(url, params=None, **kw):
    if url.endswith("esearch.fcgi"):
        key = next(k for k in PMIDS if k in params["term"])
        return Resp(js={"esearchresult": {"idlist": PMIDS[key]}})
    ids = params["id"].split(",")
    return Resp(text="<PubmedArticleSet>" + "".join(article(i) for i in ids) + "</PubmedArticleSet>")


def fake_post(url, params=None, json=None, **kw):
    return Resp(js=[{"citationCount": 42, "openAccessPdf": None, "tldr": None} for _ in json["ids"]])


def fake_chat(self, system, user, *, json_mode=False, temperature=None):
    if system == research.PLAN_SYSTEM:
        return json_dumps({"title": "Bulking Methods Ranked", "outcome": "muscle gain", "items": ITEMS})
    if system == research.EXTRACT_SYSTEM:
        ids = re.findall(r"\[PMID (\d+)\]", user)
        return json_dumps({"relevant": ids, "findings": [{"pmid": i, "finding": f"Study {i} found a small gain in lean mass.",
                                                          "population": "trained adults", "n": "40", "direction": "positive"} for i in ids],
                           "summary": "Some evidence.", "limitations": ["small samples"], "practicality": ""})
    if system == t_tiers.SYSTEM:
        names = re.findall(r"^### (.+?):", user, re.M)
        tiers = {"Slow Surplus": "S", "Creatine": "S", "Dirty Bulk": "D"}
        return json_dumps({"items": [{"name": n, "tier": tiers.get(n, "B"), "reason": "Because studies.",
                                      "verdict": "Solid pick", "pmids": []} for n in names]})
    if system == t_script.WRITER_SYSTEM:
        if user.startswith("Write a YouTube Shorts"):
            name = re.search(r'"## (.+?)"', user).group(1)
            return f"## {name}\n\nIs {name} worth it? A meta-analysis says yes. That makes it S tier. Go eat."
        if user.startswith("Here is a narration"):
            return user.split("SCRIPT:\n", 1)[1]
        heads = re.findall(r"^  ## (.+)$", user, re.M)
        body = []
        for h in heads:
            body.append(f"## {h}\n\n" + " ".join(f"This is sentence {k} about {h} and the research behind it." for k in range(12)))
        return "\n\n".join(body)
    if system == t_script.CHECK_SYSTEM:
        return "No issues found."
    return json_dumps({"titles": ["Ranked"], "description": "Desc.", "tags": ["fitness"], "thumbnail_text": ["RANKED"]})


def json_dumps(x):
    return json.dumps(x)


def setup(tmp_path, monkeypatch, chat=fake_chat, **video):
    """Fake services and a test config. Returns (run a command, project folder)."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg["projects_dir"] = str(tmp_path / "projects")
    cfg["tts"]["engine"] = "dummy"
    cfg["tierlist"]["overrides"]["tts"] = {"engine": "dummy"}
    cfg["tierlist"]["sponsor"] = {"enabled": True, "text": "This video is sponsored by nobody. Thanks, nobody.", "after_item": 2}
    cfg["video"].update(codec="libx264", **video)
    cfg_p = tmp_path / "config.yaml"
    cfg_p.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    monkeypatch.setattr(llm_mod.LLM, "chat", chat)
    monkeypatch.setattr(research.requests, "get", fake_get)
    monkeypatch.setattr(research.requests, "post", fake_post)
    monkeypatch.setattr(research.time, "sleep", lambda s: None)   # no rate limit on the fake PubMed

    return (lambda *a: cli.main(["--config", str(cfg_p), *a])), tmp_path / "projects" / "lean-bulk-methods"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_tierlist_end_to_end(tmp_path, monkeypatch):
    main, d = setup(tmp_path, monkeypatch)
    main("run", "Lean bulk methods", "--format", "tierlist")

    tiers = json.loads((d / "tiers" / "tiers.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in tiers["items"]}
    assert by["Moon Water"]["tier"] == "?"                 # no research -> unproven row
    assert by["Creatine"]["tier"] == "S"                   # meta-analysis behind it
    assert by["Slow Surplus"]["tier"] == "S"
    assert tiers["items"][-1]["tier"] == "S"               # worst first: best revealed last

    sb = json.loads((d / "storyboard" / "long.json").read_text(encoding="utf-8"))
    kinds = [s["kind"] for s in sb["scenes"]]
    assert kinds[0] == "title" and "study" in kinds and kinds.count("drop") == 4 and "sponsor" in kinds
    assert list((d / "images" / "long").glob("*_anim.json"))
    for v in ("long", "shorts"):
        assert (d / "output" / f"lean-bulk-methods_{v}.mp4").stat().st_size > 10_000
    yt = (d / "output" / "youtube.md").read_text(encoding="utf-8")
    assert "PMID 201" in yt and "not medical advice" in yt
    assert (d / "output" / "thumbnail_base.png").exists()

    # the format is remembered: no --format needed for later runs
    main("step", "extras", "Lean bulk methods", "--force")


SMALL = {"long_size": [640, 360], "shorts_size": [360, 640], "fps": 5}


def test_both_scripts_are_corrected_again_after_force(tmp_path, monkeypatch):
    checks = []

    def chat(self, system, user, **kw):
        if system == t_script.CHECK_SYSTEM:
            checks.append(user)
            return "'sentence 3' and 'says yes' are not supported."
        text = fake_chat(self, system, user, **kw)
        if user.startswith("Here is a narration"):   # a careless reviser that also drops the heading
            text = text.replace("sentence 3", "corrected").replace("says yes", "corrected")
            return text.split("\n\n", 1)[1] if text.count("## ") == 1 else text
        return text

    main, d = setup(tmp_path, monkeypatch, chat)
    topic = "Lean bulk methods"
    main("run", topic, "--format", "tierlist", "--until", "script")
    for extra in ([], ["--force"]):
        main("run", topic, "--from", "script", "--until", "script", *extra)
        long, shorts = ((d / "script" / f"{v}.md").read_text(encoding="utf-8") for v in ("long", "shorts"))
        assert "corrected" in long and "sentence 3" not in long
        assert "corrected" in shorts and "says yes" not in shorts and shorts.startswith("## Slow Surplus\n")
    assert len(checks) == 4                                # long + shorts, once per written script
    assert all(f"[PMID {p}]" in checks[0] for p in (101, 102, 201, 202, 203, 301))
    assert "[PMID 101]" in checks[1] and "[PMID 201]" not in checks[1]


def test_factcheck_sees_every_study(tmp_path, monkeypatch):
    seen = []

    def chat(self, system, user, **kw):
        if system == t_script.CHECK_SYSTEM:
            seen.append(user)
        return fake_chat(self, system, user, **kw)

    long_article = article
    monkeypatch.setitem(globals(), "article",
                        lambda p: long_article(p).replace("Thing", "Filler text. " * 400 + "Thing"))
    main, d = setup(tmp_path, monkeypatch, chat)
    cfg_p = tmp_path / "config.yaml"
    cfg_p.write_text(cfg_p.read_text(encoding="utf-8").replace("max_factcheck_chars: 60000", "max_factcheck_chars: 6000"),
                     encoding="utf-8")
    main("run", "Lean bulk methods", "--format", "tierlist", "--until", "script")
    assert all(f"[PMID {p}]" in seen[0] for p in (101, 102, 201, 202, 203, 301))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_tier_and_script_edits_reach_the_video(tmp_path, monkeypatch, capsys):
    def chat(self, system, user, **kw):                    # shorter sections keep the renders quick
        text = fake_chat(self, system, user, **kw)
        return re.sub(r" This is sentence ([1-46-9]|1\d) .*?behind it\.", "", text)

    main, d = setup(tmp_path, monkeypatch, chat, **SMALL)
    run = ("run", "Lean bulk methods", "--variant", "long")
    main(*run, "--format", "tierlist")
    images = lambda: {p.name: p.read_bytes() for p in (d / "images" / "long").glob("scene_???.png")}  # noqa: E731
    clips = lambda: {p.name: p.stat().st_mtime_ns for p in (d / "build" / "long").glob("*.mp4")}  # noqa: E731
    img, clip = images(), clips()

    main(*run)                                             # nothing changed: nothing is redone
    assert images() == img and clips() == clip

    tiers_p = d / "tiers" / "tiers.json"
    tiers = json.loads(tiers_p.read_text(encoding="utf-8"))
    next(e for e in tiers["items"] if e["name"] == "Dirty Bulk")["tier"] = "F"
    tiers_p.write_text(json.dumps(tiers), encoding="utf-8")
    capsys.readouterr()
    main(*run)
    assert "tiers.json senaryodan yeni" in capsys.readouterr().out
    assert images() != img and clips() != clip
    assert "F: Dirty Bulk" in (d / "output" / "youtube.md").read_text(encoding="utf-8")

    long_p = d / "script" / "long.md"
    long_p.write_text(long_p.read_text(encoding="utf-8").replace("sentence 5 about", "a brand new line about"),
                      encoding="utf-8")
    main(*run)
    assert "brand new line" in (d / "subtitles" / "long.srt").read_text(encoding="utf-8")


def test_rules_cap_weak_evidence():
    entry = {"name": "X", "tier": "S"}
    t_tiers.apply_rules(entry, {"papers": [{"level": 1}], "best_level": 1, "best_design": "observational study"},
                        ["S", "A", "B", "C"], {"S": 4, "A": 3, "B": 2}, "?")
    assert entry["tier"] == "C" and entry["rule"].startswith("capped")


def test_pubmed_parser():
    papers = research.parse_pubmed_xml("<PubmedArticleSet>" + article("201") + "</PubmedArticleSet>")
    p = papers[0]
    assert p["pmid"] == "201" and p["level"] == 5 and p["design"] == "meta-analysis"
    assert p["doi"] == "10.1000/201" and "RESULTS:" in p["abstract"] and p["year"] == "2021"
