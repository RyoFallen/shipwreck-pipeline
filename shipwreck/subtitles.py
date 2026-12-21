"""Step 6: SRT subtitles from TTS sentence timings."""
from __future__ import annotations

from .common import Project, log, read_json


def ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def chunks(text: str, start: float, end: float, max_words: int):
    words = text.split()
    groups = [words[i:i + max_words] for i in range(0, len(words), max_words)]
    if len(groups) > 1 and len(groups[-1]) < max_words // 3:
        tail = groups.pop()
        groups[-1] += tail
    total = sum(len(" ".join(g)) for g in groups) or 1
    t = start
    for g in groups:
        seg = " ".join(g)
        dur = (end - start) * len(seg) / total
        yield seg, t, t + dur
        t += dur


def run(project: Project, cfg: dict, variant: str = "long", force: bool = False) -> None:
    out = project.path("subtitles", f"{variant}.srt")
    timing_p = project.path("audio", variant, "timing.json")
    if out.exists() and not force and out.stat().st_mtime >= timing_p.stat().st_mtime:
        log(f"subtitles[{variant}]: güncel, atlanıyor")
        return
    timing = read_json(timing_p)
    max_words = 9 if variant == "long" else 4
    lines, n = [], 1
    for sc in timing["scenes"]:
        for s in sc["sentences"]:
            for seg, a, b in chunks(s["text"], s["start"], s["end"], max_words):
                lines.append(f"{n}\n{ts(a)} --> {ts(b)}\n{seg}\n")
                n += 1
    out.write_text("\n".join(lines), encoding="utf-8")
    log(f"subtitles[{variant}]: {n - 1} satır -> {out}")
