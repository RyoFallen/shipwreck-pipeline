"""Command line entry point.

Examples:
  python -m shipwreck run "SS Andrea Doria"
  python -m shipwreck run "SS Andrea Doria" --until script      # stop to review the script
  python -m shipwreck run "SS Andrea Doria" --from storyboard   # continue after editing
  python -m shipwreck step images "SS Andrea Doria" --scenes 3 7 --force
"""
from __future__ import annotations

import argparse

from . import assemble, extras, images, research, script, storyboard, subtitles, tts
from .common import Project, load_config, log

STEPS = ["research", "script", "storyboard", "tts", "images", "subtitles", "assemble", "extras"]


def run_step(name: str, project: Project, cfg: dict, variants: list[str], force: bool, scenes=None):
    if name == "research":
        research.run(project, cfg, force)
    elif name == "script":
        script.run(project, cfg, force)
    elif name == "extras":
        if "long" in variants:
            extras.run(project, cfg, force)
    else:
        mod = {"storyboard": storyboard, "tts": tts, "images": images,
               "subtitles": subtitles, "assemble": assemble}[name]
        for v in variants:
            if name == "images":
                mod.run(project, cfg, v, force, only=scenes)
            else:
                mod.run(project, cfg, v, force)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="shipwreck", description="Shipwreck documentary video pipeline")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run the pipeline end to end")
    r.add_argument("topic")
    r.add_argument("--from", dest="start", choices=STEPS, default=STEPS[0])
    r.add_argument("--until", dest="end", choices=STEPS, default=STEPS[-1])
    r.add_argument("--variant", choices=["long", "shorts", "both"], default="both")
    r.add_argument("--force", action="store_true", help="regenerate outputs that already exist")

    s = sub.add_parser("step", help="run a single step")
    s.add_argument("name", choices=STEPS)
    s.add_argument("topic")
    s.add_argument("--variant", choices=["long", "shorts", "both"], default="both")
    s.add_argument("--scenes", type=int, nargs="*", help="(images) only these scene ids")
    s.add_argument("--force", action="store_true")

    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    project = Project.open(a.topic, cfg)
    variants = ["long", "shorts"] if a.variant == "both" else [a.variant]
    log(f"proje: {project.dir}")

    if a.cmd == "step":
        run_step(a.name, project, cfg, variants, a.force, a.scenes)
    else:
        for name in STEPS[STEPS.index(a.start): STEPS.index(a.end) + 1]:
            run_step(name, project, cfg, variants, a.force)
    log("bitti")


if __name__ == "__main__":
    main()
