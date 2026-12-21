"""Step 4: narration audio per scene with sentence-level timings."""
from __future__ import annotations

import numpy as np
import soundfile as sf

from .common import Project, log, read_json, resolve, split_sentences, write_json

SR_DUMMY = 24000


def _ascii_espeak_config():
    """espeak-ng cannot open its data from paths with non-ASCII characters (e.g. 'Videoları').
    If needed, copy the bundled espeak-ng library + data to an ASCII-only folder."""
    import os
    import shutil
    from pathlib import Path

    import espeakng_loader
    from kokoro_onnx.config import EspeakConfig

    lib, data = espeakng_loader.get_library_path(), espeakng_loader.get_data_path()
    if (lib + data).isascii():
        return None
    candidates = [os.environ.get("LOCALAPPDATA", ""), os.environ.get("TEMP", ""),
                  os.environ.get("SystemDrive", "C:") + "\\", str(Path.home())]
    base = next((Path(c) / "shipwreck-espeak" for c in candidates if c and c.isascii()), None)
    if base is None:
        raise SystemExit("espeak-ng için Türkçe karakter içermeyen bir klasör bulunamadı.")
    new_data, new_lib = base / "espeak-ng-data", base / Path(lib).name
    if not (new_data / "phontab").exists():
        shutil.copytree(data, new_data, dirs_exist_ok=True)
    if not new_lib.exists():
        shutil.copy2(lib, new_lib)
    log(f"tts: espeak-ng verisi {base} klasörüne kopyalandı (klasör yolunda Türkçe karakter var)")
    return EspeakConfig(lib_path=str(new_lib), data_path=str(new_data))


class KokoroEngine:
    def __init__(self, tc: dict):
        from kokoro_onnx import Kokoro  # imported lazily
        mp, vp = resolve(tc["model_path"]), resolve(tc["voices_path"])
        if not mp.exists() or not vp.exists():
            raise SystemExit(f"Kokoro model dosyaları bulunamadı: {mp} / {vp}. README'deki indirme adımına bak.")
        self.k = Kokoro(str(mp), str(vp), espeak_config=_ascii_espeak_config())
        self.voice, self.speed = tc.get("voice", "am_michael"), tc.get("speed", 1.0)

    def say(self, text: str) -> tuple[np.ndarray, int]:
        samples, sr = self.k.create(text, voice=self.voice, speed=self.speed, lang="en-us")
        return np.asarray(samples, dtype=np.float32), sr


class DummyEngine:
    """Silence sized like speech (2.5 words/s). For testing the rest of the pipeline."""
    def say(self, text: str):
        return np.zeros(int(SR_DUMMY * max(0.6, len(text.split()) / 2.5)), np.float32), SR_DUMMY


def make_engine(tc: dict):
    return {"kokoro": KokoroEngine, "dummy": lambda _tc: DummyEngine()}[tc.get("engine", "kokoro")](tc)


def run(project: Project, cfg: dict, variant: str = "long", force: bool = False) -> None:
    timing_p = project.path("audio", variant, "timing.json")
    tc = cfg["tts"]
    sb = read_json(project.path("storyboard", f"{variant}.json"))
    settings = {k: tc.get(k) for k in ("engine", "voice", "speed", "sentence_pause", "scene_pause")}
    if timing_p.exists() and not force:
        old = read_json(timing_p)
        spoken = [(s["id"], [x["text"] for x in s["sentences"]]) for s in old["scenes"]]
        # timing files from before settings were stored only have the text to compare
        if (spoken == [(s["id"], split_sentences(s["text"])) for s in sb["scenes"]]
                and old.get("settings", settings) == settings):
            log(f"tts[{variant}]: güncel, atlanıyor")
            return
        log(f"tts[{variant}]: metin ya da ses ayarları değişmiş, yeniden seslendiriliyor")
    eng = make_engine(tc)
    sp, scp = tc.get("sentence_pause", 0.35), tc.get("scene_pause", 0.6)
    all_audio, t, sr = [], 0.0, None
    scenes_out = []
    log(f"tts[{variant}]: {len(sb['scenes'])} sahne seslendiriliyor ({tc.get('engine')})")
    for s in sb["scenes"]:
        pieces, sents, local = [], [], 0.0
        for sent in split_sentences(s["text"]):
            audio, sr = eng.say(sent)
            dur = len(audio) / sr
            sents.append({"text": sent, "start": round(t + local, 3), "end": round(t + local + dur, 3)})
            pieces += [audio, np.zeros(int(sr * sp), np.float32)]
            local += dur + sp
        pieces.append(np.zeros(int(sr * scp), np.float32))
        local += scp
        scene_audio = np.concatenate(pieces)
        sf.write(project.path("audio", variant, f"scene_{s['id']:03d}.wav"), scene_audio, sr)
        all_audio.append(scene_audio)
        scenes_out.append({"id": s["id"], "start": round(t, 3), "duration": round(len(scene_audio) / sr, 3),
                           "sentences": sents})
        t += len(scene_audio) / sr
    full = np.concatenate(all_audio)
    peak = float(np.max(np.abs(full))) or 1.0
    full = full * min(1.0, 0.9 / peak)
    sf.write(project.path("audio", variant, "narration.wav"), full, sr)
    write_json(timing_p, {"settings": settings, "sample_rate": sr, "total": round(t, 3), "scenes": scenes_out})
    log(f"tts[{variant}]: tamam, toplam {t / 60:.1f} dk")
