"""Step 2: write the narration script (long + shorts) and fact-check it."""
from __future__ import annotations

import json
import re

from .common import Project, log, read_json
from .llm import LLM

WRITER_SYSTEM = """You are the head writer of a respected YouTube documentary channel about
historical shipwrecks. Your narration is vivid, suspenseful and emotionally grounded, but
strictly factual: every name, number and date must come from the fact sheet. Write for the ear:
short-to-medium sentences, no lists, no stage directions, no emojis, no markdown except the
section headings requested. Spell out numbers that a narrator would read aloud awkwardly."""

LONG_PROMPT = """Write the full narration script for a documentary video about: {topic}

FACT SHEET (JSON):
{facts}

Requirements:
- Decide the length based on how rich the story is: between {min_w} and {max_w} words.
- Structure with these markdown headings (exactly, each on its own line):
  ## Hook
  ## The Ship
  ## The Voyage
  ## The Disaster
  ## Aftermath
  ## Legacy
- The Hook (60-120 words) opens in the most dramatic moment, then pulls back.
- Weave in the human stories and key people. Mention disputed points honestly.
- End with a reflective closing line. Do not ask viewers to like or subscribe.
Return only the script."""

SHORTS_PROMPT = """Write a YouTube Shorts narration (about {words} words, max 60 seconds) about: {topic}

FACT SHEET (JSON):
{facts}

Open with a one-sentence hook that creates curiosity in the first 2 seconds. Tell the single most
gripping part of the story. End with a punchy final line. No headings, no hashtags. Return only the narration."""

CHECK_SYSTEM = """You are a strict fact-checker for a history channel."""

CHECK_PROMPT = """Compare the SCRIPT against the SOURCES. List every claim in the script that is
NOT supported by the sources, or contradicts them. For each, quote the script sentence, explain the
problem and suggest a corrected sentence. If everything is supported, say "No issues found."

SOURCES:
{sources}

SCRIPT:
{script}"""


REVISE_PROMPT = """Here is a documentary narration script and a fact-check report about it.
Rewrite the script applying EVERY fix in the report: correct factual errors, remove or soften
unsupported claims exactly as suggested. Keep everything else (structure, headings, tone, length)
as close to the original as possible. Return only the full revised script.

FACT-CHECK REPORT:
{report}

SCRIPT:
{script}"""


def words(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


REVIEWS = {"long": "factcheck", "shorts": "factcheck_shorts"}


def write_script(project: Project, name: str, text: str) -> None:
    """Save a newly written script. The old report and draft belong to the old script; left in place
    they would block the correction of the new one."""
    project.path("script", f"{REVIEWS[name]}.md").unlink(missing_ok=True)
    project.path("script", f"{name}_draft.md").unlink(missing_ok=True)
    project.path("script", f"{name}.md").write_text(text.strip() + "\n", encoding="utf-8")
    log(f"script[{name}]: {words(text)} kelime (~{words(text) / 150:.1f} dk)")


def check_and_revise(project: Project, cfg: dict, name: str, check, revise) -> None:
    """Fact-check script/<name>.md and apply the fixes. Skips what is already done.
    check(script) returns the report, revise(script, report) the corrected script."""
    script_p = project.path("script", f"{name}.md")
    review_p = project.path("script", f"{REVIEWS[name]}.md")
    draft_p = project.path("script", f"{name}_draft.md")
    if not review_p.exists():
        log(f"script[{name}]: doğruluk kontrolü (LLM)")
        report = check(script_p.read_text(encoding="utf-8"))
        review_p.write_text("# Fact-check report\n\n" + report + "\n", encoding="utf-8")
        log(f"script[{name}]: rapor -> {review_p}")

    report = review_p.read_text(encoding="utf-8")
    if cfg["script"].get("auto_revise", True) and not draft_p.exists() and "no issues found" not in report.lower():
        log(f"script[{name}]: rapordaki düzeltmeler senaryoya uygulanıyor (LLM)")
        original = script_p.read_text(encoding="utf-8")
        revised = revise(original, report)
        draft_p.write_text(original, encoding="utf-8")
        script_p.write_text(revised.strip() + "\n", encoding="utf-8")
        log(f"script[{name}]: düzeltilmiş senaryo -> {script_p} (ilk hali: {draft_p.name})")


def run(project: Project, cfg: dict, force: bool = False) -> None:
    facts = read_json(project.path("research", "facts.json"))
    facts_s = json.dumps({k: v for k, v in facts.items() if k != "visual_bible"}, ensure_ascii=False, indent=1)
    sc = cfg["script"]
    llm = LLM(cfg)
    prompts = {
        "long": LONG_PROMPT.format(topic=project.topic, facts=facts_s, min_w=sc["min_words"], max_w=sc["max_words"]),
        "shorts": SHORTS_PROMPT.format(topic=project.topic, facts=facts_s, words=sc["shorts_words"]),
    }

    def check(script: str) -> str:
        sources = project.path("research", "sources.md").read_text(encoding="utf-8")
        return llm.chat(CHECK_SYSTEM, CHECK_PROMPT.format(sources=sources, script=script), temperature=0.1)

    def revise(script: str, report: str) -> str:
        return llm.chat(WRITER_SYSTEM, REVISE_PROMPT.format(report=report, script=script), temperature=0.3)

    for name, prompt in prompts.items():
        if force or not project.path("script", f"{name}.md").exists():
            log(f"script[{name}]: senaryo yazılıyor (LLM)")
            write_script(project, name, llm.chat(WRITER_SYSTEM, prompt))
        else:
            log(f"script[{name}]: zaten var, atlanıyor")
        check_and_revise(project, cfg, name, check, revise)


def narration_paragraphs(md: str) -> list[tuple[str, str]]:
    """Return [(section, paragraph_text)] from a script markdown file."""
    section, out = "Intro", []
    for block in re.split(r"\n\s*\n", md):
        block = block.strip()
        if not block:
            continue
        lines = block.splitlines()
        if lines[0].startswith("#"):
            section = lines[0].lstrip("#").strip()
            lines = lines[1:]
        text = " ".join(l.strip() for l in lines if l.strip())
        text = re.sub(r"[*_`]+", "", text)
        if text:
            out.append((section, text))
    return out
