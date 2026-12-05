"""Command line entry point.

Two formats share the same voice, subtitle and editing steps:
  documentary (default): shipwreck stories from Wikipedia sources
  tierlist:              research-backed tier list videos (PubMed + Semantic Scholar)

Examples:
  python -m shipwreck run "SS Andrea Doria"
  python -m shipwreck run "SS Andrea Doria" --until script      # stop to review the script
  python -m shipwreck run "SS Andrea Doria" --from storyboard   # continue after editing
  python -m shipwreck step images "SS Andrea Doria" --scenes 3 7 --force

  python -m shipwreck run "Lean bulk methods" --format tierlist --until tiers   # review tiers.json
  python -m shipwreck run "Lean bulk methods" --from script                     # format is remembered
"""
from __future__ import annotations

import argparse

from . import assemble, extras, images, research, script, storyboard, subtitles, tts
from .common import FORMATS, Project, deep_merge, load_config, log

DOC_STEPS = ["research", "script", "storyboard", "tts", "images", "subtitles", "assemble", "extras"]
TIER_STEPS = ["research", "tiers", "script", "storyboard", "tts", "images", "subtitles", "assemble", "extras"]
ALL_STEPS = list(dict.fromkeys(DOC_STEPS + TIER_STEPS))


def steps_for(fmt: str) -> list[str]:
    return TIER_STEPS if fmt == "tierlist" else DOC_STEPS


def modules_for(fmt: str) -> dict:
    mods = {"research": research, "script": script, "storyboard": storyboard, "tts": tts,
            "images": images, "subtitles": subtitles, "assemble": assemble, "extras": extras}
    if fmt == "tierlist":
        from .tierlist import extras as t_extras, research as t_research, script as t_script
        from .tierlist import storyboard as t_storyboard, tiers as t_tiers, visuals as t_visuals
        mods.update(research=t_research, tiers=t_tiers, script=t_script, storyboard=t_storyboard,
                    images=t_visuals, extras=t_extras)
    return mods


def run_step(name: str, project: Project, cfg: dict, variants: list[str], force: bool, scenes=None):
    mod = modules_for(project.format)[name]
    if name in ("research", "tiers", "script"):
        mod.run(project, cfg, force)
    elif name == "extras":
        if "long" in variants:
            mod.run(project, cfg, force)
    else:
        for v in variants:
            if name == "images":
                mod.run(project, cfg, v, force, only=scenes)
            else:
                mod.run(project, cfg, v, force)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="shipwreck", description="Faceless YouTube video pipeline")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run the pipeline end to end")
    r.add_argument("topic")
    r.add_argument("--format", choices=FORMATS, default=None,
                   help="video format (default: the project's saved format, else documentary)")
    r.add_argument("--from", dest="start", choices=ALL_STEPS, default=None)
    r.add_argument("--until", dest="end", choices=ALL_STEPS, default=None)
    r.add_argument("--variant", choices=["long", "shorts", "both"], default="both")
    r.add_argument("--force", action="store_true", help="regenerate outputs that already exist")

    s = sub.add_parser("step", help="run a single step")
    s.add_argument("name", choices=ALL_STEPS)
    s.add_argument("topic")
    s.add_argument("--format", choices=FORMATS, default=None)
    s.add_argument("--variant", choices=["long", "shorts", "both"], default="both")
    s.add_argument("--scenes", type=int, nargs="*", help="(images) only these scene ids")
    s.add_argument("--force", action="store_true")

    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    project = Project.open(a.topic, cfg, a.format)
    if project.format == "tierlist":
        cfg = deep_merge(cfg, (cfg.get("tierlist") or {}).get("overrides") or {})
    steps = steps_for(project.format)
    variants = ["long", "shorts"] if a.variant == "both" else [a.variant]
    log(f"proje: {project.dir} (format: {project.format})")

    if a.cmd == "step":
        if a.name not in steps:
            raise SystemExit(f"'{a.name}' adımı {project.format} formatında yok. Adımlar: {', '.join(steps)}")
        run_step(a.name, project, cfg, variants, a.force, a.scenes)
    else:
        start, end = a.start or steps[0], a.end or steps[-1]
        for n in (start, end):
            if n not in steps:
                raise SystemExit(f"'{n}' adımı {project.format} formatında yok. Adımlar: {', '.join(steps)}")
        for name in steps[steps.index(start): steps.index(end) + 1]:
            run_step(name, project, cfg, variants, a.force)
    log("bitti")


if __name__ == "__main__":
    main()
