"""Step 5: generate one image per scene (stable-diffusion.cpp / Vulkan, or placeholder)."""
from __future__ import annotations

import os
import subprocess
import textwrap
import time

from PIL import Image, ImageDraw, ImageFont

from .common import ROOT, Project, log, read_json, resolve


def placeholder(path, w, h, idx, prompt):
    palette = [(32, 52, 74), (58, 46, 70), (24, 66, 66), (70, 52, 36)]
    top = palette[idx % 4]
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        k = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(c * (1 - k) + 10 * k) for c in top))
    # simple sea + ship silhouette so motion is visible
    d.rectangle([0, int(h * .65), w, h], fill=(15, 30, 45))
    sx, sy = int(w * .3), int(h * .58)
    d.polygon([(sx, sy), (sx + int(w * .4), sy), (sx + int(w * .36), sy + int(h * .08)), (sx + int(w * .04), sy + int(h * .08))],
              fill=(10, 10, 12))
    for i in range(3):
        fx = sx + int(w * (.1 + i * .1))
        d.rectangle([fx, sy - int(h * .12), fx + int(w * .03), sy], fill=(12, 12, 14))
    try:
        font = ImageFont.truetype("arial.ttf", max(18, w // 50))
    except OSError:
        font = ImageFont.load_default()
    d.text((30, 30), f"Scene {idx}", fill=(230, 230, 230), font=font)
    d.multiline_text((30, 80), textwrap.fill(prompt, 70), fill=(200, 200, 200), font=font)
    img.save(path)


def sdcpp(path, w, h, prompt, negative, seed, ic):
    exe = resolve(ic["sd_binary"])
    if not exe.exists():
        raise SystemExit(f"stable-diffusion.cpp bulunamadı: {exe}. README'deki kurulum adımına bak.")
    # Run from the repo root with RELATIVE paths: sd.cpp on Windows may not open files whose
    # absolute path contains non-ASCII characters (e.g. "Gemi Videoları").
    args = list(ic.get("args", []))
    try:
        out_arg = path.relative_to(ROOT).as_posix()
    except ValueError:
        out_arg = str(path)
    cmd = [str(exe), *args, "-p", prompt, "-n", negative, "-W", str(w), "-H", str(h),
           "-s", str(seed), "-o", out_arg]
    env = {**os.environ, **{k: str(v) for k, v in (ic.get("env") or {}).items()}}
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, env=env, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not path.exists():
        raise RuntimeError(f"sd.cpp hata verdi:\n{res.stderr[-2000:]}")


def run(project: Project, cfg: dict, variant: str = "long", force: bool = False,
        only: list[int] | None = None) -> None:
    ic = cfg["images"]
    sb = read_json(project.path("storyboard", f"{variant}.json"))
    size = ic["long"] if variant == "long" else ic["shorts"]
    w, h = size["width"], size["height"]
    engine = ic.get("engine", "sdcpp")
    todo = [s for s in sb["scenes"] if only is None or s["id"] in only]
    log(f"images[{variant}]: {len(todo)} görsel ({engine}, {w}x{h})")
    for n, s in enumerate(todo, 1):
        out = project.path("images", variant, f"scene_{s['id']:03d}.png")
        if out.exists() and not force and only is None:
            continue
        prompt = f"{s['prompt']}, {sb['style']}"
        t0 = time.time()
        if engine == "placeholder":
            placeholder(out, w, h, s["id"], s["prompt"])
        else:
            sdcpp(out, w, h, prompt, sb["negative"], ic.get("seed", 42) + s["id"], ic)
        log(f"images[{variant}]: {n}/{len(todo)} sahne {s['id']} ({time.time() - t0:.0f} sn)")
