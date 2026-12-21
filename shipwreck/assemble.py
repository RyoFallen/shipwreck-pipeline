"""Step 7: build the final video with FFmpeg (Ken Burns, crossfades, music, subtitles)."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from functools import lru_cache

from .common import Project, digest, log, read_json, resolve, write_json


def ffmpeg(*args: str, cwd=None) -> None:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args]
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg hata verdi:\n{' '.join(cmd)[:500]}\n{res.stderr[-3000:]}")


@lru_cache
def pick_codec(pref: str) -> list[str]:
    amf = ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]
    x264 = ["-c:v", "libx264", "-preset", "medium"]
    if pref == "libx264":
        return x264
    if pref in ("auto", "h264_amf"):
        test = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                               "color=black:s=256x256:d=0.1", *amf, "-f", "null", "-"],
                              capture_output=True)
        if test.returncode == 0:
            return amf
        if pref == "h264_amf":
            log("assemble: h264_amf çalışmadı, libx264 kullanılıyor")
    return x264


def motion_expr(motion: str, zoom: float, n: int) -> tuple[str, str, str]:
    p = f"(on/{n})"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if motion == "zoom_out":
        return f"{zoom}-({zoom}-1)*{p}", cx, cy
    if motion == "pan_right":
        return f"{zoom}", f"(iw-iw/zoom)*{p}", cy
    if motion == "pan_left":
        return f"{zoom}", f"(iw-iw/zoom)*(1-{p})", cy
    if motion == "static":
        return "1", "0", "0"
    return f"1+({zoom}-1)*{p}", cx, cy  # zoom_in


def anim_clip(spec: dict, folder, out, length: float, W: int, H: int, fps: int) -> None:
    """A card overlay sliding into place over a still base image (tier list 'drop' scenes)."""
    n = max(1, round(length * fps))
    d = max(0.05, float(spec.get("duration", 0.6)))
    x, y, y0 = int(spec["x"]), int(spec["y"]), int(spec.get("y0", -200))
    ease = f"{y0}+({y}-({y0}))*(1-pow(1-min(t/{d},1),3))"
    fc = (f"[0:v]scale={W}:{H},setsar=1[b];"
          f"[b][1:v]overlay=x={x}:y='{ease}':eval=frame,format=yuv420p[v]")
    ffmpeg("-loop", "1", "-framerate", str(fps), "-i", str(folder / spec["base"]),
           "-loop", "1", "-framerate", str(fps), "-i", str(folder / spec["overlay"]),
           "-filter_complex", fc, "-map", "[v]", "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "16", "-r", str(fps), str(out))


def scene_clip(img, out, length: float, motion: str, W: int, H: int, fps: int, zoom: float) -> None:
    n = max(1, round(length * fps))
    z, x, y = motion_expr(motion, zoom, n)
    vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={n}:s={W}x{H}:fps={fps},format=yuv420p")
    ffmpeg("-i", str(img), "-vf", vf, "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "16", "-r", str(fps), str(out))


def run(project: Project, cfg: dict, variant: str = "long", force: bool = False) -> None:
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg bulunamadı. README'deki kurulum adımına bak.")
    vc = cfg["video"]
    W, H = vc["long_size"] if variant == "long" else vc["shorts_size"]
    fps, cf, zoom = vc["fps"], float(vc.get("crossfade", 0.5)), float(vc.get("zoom", 1.12))
    sb = read_json(project.path("storyboard", f"{variant}.json"))
    timing = read_json(project.path("audio", variant, "timing.json"))
    motions = {s["id"]: s.get("motion", "zoom_in") for s in sb["scenes"]}
    zooms = {s["id"]: float(s.get("zoom", zoom)) for s in sb["scenes"]}
    scenes = timing["scenes"]

    # 1) per-scene clips (cached; re-rendered when the image, length, motion or video settings change)
    clips = []
    stamps_p = project.path("build", variant, "stamps.json")
    stamps = read_json(stamps_p) if stamps_p.exists() else {}
    log(f"assemble[{variant}]: {len(scenes)} sahne klibi hazırlanıyor")
    for i, sc in enumerate(scenes):
        img = project.path("images", variant, f"scene_{sc['id']:03d}.png")
        if not img.exists():
            raise SystemExit(f"Görsel eksik: {img}. Önce images adımını çalıştır.")
        clip = project.path("build", variant, f"clip_{sc['id']:03d}.mp4")
        length = sc["duration"] + (cf if i < len(scenes) - 1 else 0)
        motion, z = motions.get(sc["id"], "zoom_in"), zooms.get(sc["id"], zoom)
        anim_p = img.with_name(f"scene_{sc['id']:03d}_anim.json")
        anim = read_json(anim_p) if anim_p.exists() else None
        files = [img, *([img.with_name(anim["base"]), img.with_name(anim["overlay"])] if anim else [])]
        stamp = digest([hashlib.sha256(f.read_bytes()).hexdigest() for f in files], anim,
                       round(length, 3), motion, W, H, fps, z)
        if force or not clip.exists() or stamps.get(clip.name) != stamp:
            tmp = clip.with_name(f"tmp_{clip.name}")  # an interrupted render must not be reused
            if anim:
                anim_clip(anim, img.parent, tmp, length, W, H, fps)
            else:
                scene_clip(img, tmp, length, motion, W, H, fps, z)
            tmp.replace(clip)
            stamps[clip.name] = stamp
            write_json(stamps_p, stamps)
        clips.append(clip)

    # 2) crossfade chain
    log(f"assemble[{variant}]: geçişler ve ses birleştiriliyor")
    inputs, fc, last = [], [], "[0:v]"
    for c in clips:
        inputs += ["-i", str(c)]
    for i in range(1, len(clips)):
        off = scenes[i]["start"]
        lbl = f"[v{i}]"
        fc.append(f"{last}[{i}:v]xfade=transition=fade:duration={cf}:offset={off:.3f}{lbl}")
        last = lbl
    narr_idx = len(clips)
    inputs += ["-i", str(project.path("audio", variant, "narration.wav"))]
    audio_out = f"[{narr_idx}:a]"
    music = vc.get("music")
    if music and resolve(music).exists():
        inputs += ["-stream_loop", "-1", "-i", str(resolve(music))]
        m = narr_idx + 1
        fc.append(f"[{narr_idx}:a]asplit=2[narr][sc]")
        fc.append(f"[{m}:a]volume={vc.get('music_volume', 0.12)}[mus]")
        fc.append("[mus][sc]sidechaincompress=threshold=0.05:ratio=6:attack=20:release=400[duck]")
        fc.append("[narr][duck]amix=inputs=2:duration=first:normalize=0[aout]")
        audio_out = "[aout]"
    fc.append(f"{audio_out}loudnorm=I=-14:TP=-1.5:LRA=11[afinal]")

    burn = vc.get("burn_subtitles_long" if variant == "long" else "burn_subtitles_shorts")
    srt = project.path("subtitles", f"{variant}.srt")
    vlabel = last
    if burn and srt.exists():
        size = 16 if variant == "long" else 11
        margin = 40 if variant == "long" else 90
        style = (f"FontName=Arial,FontSize={size},Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                 f"BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV={margin}")
        rel = srt.relative_to(project.dir).as_posix()
        fc.append(f"{last}subtitles='{rel}':force_style='{style}'[vsub]")
        vlabel = "[vsub]"
    if vlabel == "[0:v]":  # single clip edge case
        fc.append("[0:v]null[vfinal]")
        vlabel = "[vfinal]"

    out = project.path("output", f"{project.dir.name}_{variant}.mp4")
    codec = list(pick_codec(vc.get("codec", "auto")))
    if "libx264" in codec:
        codec += ["-crf", str(vc.get("crf", 20))]
    ffmpeg(*inputs, "-filter_complex", ";".join(fc), "-map", vlabel, "-map", "[afinal]", *codec,
           "-pix_fmt", "yuv420p", "-r", str(fps), "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", "-t", f"{timing['total']:.3f}", str(out), cwd=project.dir)
    log(f"assemble[{variant}]: tamam -> {out}")
