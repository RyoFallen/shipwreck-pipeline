"""Documentary format tests: fake LLM and Wikipedia, silent narration, test cards, real FFmpeg."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shipwreck import cli, images, llm, research  # noqa: E402
from shipwreck.common import Project, load_config, read_json, split_sentences, write_json  # noqa: E402

LONG = """## Hook

Capt. Calamai stood on the bridge with a WRONG claim. The fog was thick and the sea was calm.

## The Ship

She was the pride of Italy after the war. Everyone on the pier loved her.

## Legacy

The wreck still lies on its side today. Divers call it the Everest of the deep.
"""
SHORTS = "The fog hid everything that night at sea. Then came a WRONG claim and nothing was the same again."


class FakeLLM:
    def __init__(self):
        self.calls = []

    def __call__(self, system, user, *, json_mode=False, temperature=None):
        if "choose sources" in system:
            return self.log("select", '{"main": 0, "related": [2]}')
        if "fact-checker" in system:
            return self.log("check", "The WRONG claim is not supported.")
        if user.startswith("Here is a documentary"):
            return self.log("revise", user.split("SCRIPT:\n")[-1].replace("WRONG", "corrected"))
        if "Shorts narration" in user:
            return self.log("shorts", SHORTS)
        if "full narration" in user:
            return self.log("long", LONG)
        if "storyboard artist" in system:
            ids = [int(i) for i in re.findall(r"^\[(\d+)\]", user, re.M)]
            self.log("prompts", ids)
            n = self.calls.count("prompts")
            return json.dumps({"scenes": [{"id": i, "prompt": f"ship {n}-{i}", "motion": "zoom_in"} for i in ids]})
        if "strategist" in system:
            return json.dumps({"titles": ["T"], "description": "D", "tags": [], "thumbnail_text": [],
                               "thumbnail_scene_id": 0})
        return json.dumps({"ship_name": "SS Andrea Doria", "visual_bible": {}})

    def log(self, name, value):
        self.calls.append(name)
        return value


PAGES = {"SS Andrea Doria": "M" * 60000, "Andrea Doria": "Z" * 5000, "MS Stockholm": "S" * 3000}


class Pipe:
    def __init__(self, tmp_path, fake):
        self.fake = fake
        self.cfg = load_config()
        self.cfg["projects_dir"] = str(tmp_path)
        self.cfg["tts"]["engine"] = "dummy"
        self.cfg["images"].update(engine="placeholder", long={"width": 160, "height": 90},
                                  shorts={"width": 90, "height": 160})
        self.cfg["video"].update(codec="libx264", long_size=[160, 90], shorts_size=[90, 160], fps=10)
        self.project = Project.open("SS Andrea Doria", self.cfg)
        self.dir = self.project.dir

    def step(self, *names, force=False, variants=("long",), scenes=None):
        for n in names:
            cli.run_step(n, self.project, self.cfg, list(variants), force, scenes)

    def json(self, rel):
        return read_json(self.dir / rel)

    def edit(self, old, new, rel="script/long.md"):
        p = self.dir / rel
        s = p.read_text(encoding="utf-8")
        assert old in s
        p.write_text(s.replace(old, new), encoding="utf-8")


@pytest.fixture
def pipe(tmp_path, monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(llm.LLM, "chat", fake)
    monkeypatch.setattr(research, "wiki_search", lambda *a, **k: list(PAGES))
    monkeypatch.setattr(research, "wiki_page", lambda t, lang="en": (PAGES[t], f"https://x/{t}"))
    p = Pipe(tmp_path, fake)
    p.step("research", "script")
    return p


@pytest.fixture
def sd(monkeypatch):
    """Records image requests; each picture's content is its request."""
    made = []

    def fake_sd(path, w, h, prompt, negative, seed, ic):
        made.append((prompt.split(",")[0], seed))
        path.write_bytes(repr(made[-1]).encode())
    monkeypatch.setattr(images, "sdcpp", fake_sd)
    return made


def durations(path):
    out = {}
    for kind in "va":
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_entries", "stream=duration",
                            "-of", "json", str(path)], capture_output=True, text=True, check=True)
        out[kind] = float(json.loads(r.stdout)["streams"][0]["duration"])
    return out


# 1. The Shorts script is fact-checked and corrected too
def test_shorts_are_fact_checked(pipe):
    assert (pipe.dir / "script/factcheck_shorts.md").exists()
    for name in ("long", "shorts"):
        text = (pipe.dir / f"script/{name}.md").read_text(encoding="utf-8")
        assert "WRONG" not in text and "corrected" in text
        assert "WRONG" in (pipe.dir / f"script/{name}_draft.md").read_text(encoding="utf-8")


# 2. A regenerated script is corrected again; a finished one is left alone
def test_force_applies_corrections_again(pipe):
    pipe.fake.calls.clear()
    pipe.step("script")
    assert pipe.fake.calls == []
    pipe.step("script", force=True)
    assert pipe.fake.calls == ["long", "check", "revise", "shorts", "check", "revise"]
    assert "WRONG" not in (pipe.dir / "script/long.md").read_text(encoding="utf-8")


# 3. Script edits reach the narration, subtitles and video without --force
def test_script_edit_reaches_the_video(pipe):
    rest = ("storyboard", "tts", "images", "subtitles", "assemble", "extras")
    pipe.step(*rest)
    before = pipe.json("audio/long/timing.json")["total"]
    pipe.edit("loved her.", "loved her. Nobody imagined how short her life would turn out to be.")
    pipe.step(*rest)
    timing = pipe.json("audio/long/timing.json")
    assert timing["total"] > before
    assert "Nobody imagined" in (pipe.dir / "subtitles/long.srt").read_text(encoding="utf-8")
    assert (pipe.dir / "output/youtube_previous.md").exists()
    d = durations(pipe.dir / "output/ss-andrea-doria_long.mp4")
    assert d["v"] == pytest.approx(timing["total"], abs=0.2) and d["a"] == pytest.approx(timing["total"], abs=0.2)


def test_new_voice_timing_rerenders_clips(pipe):
    pipe.step("storyboard", "tts", "images", "assemble")
    pipe.cfg["tts"]["scene_pause"] = 3.0
    pipe.step("tts", force=True)
    pipe.step("assemble")
    d = durations(pipe.dir / "output/ss-andrea-doria_long.mp4")
    assert d["v"] == pytest.approx(d["a"], abs=0.2)


def test_script_edit_keeps_other_images(pipe, sd):
    pipe.cfg["images"]["engine"] = "sdcpp"
    pipe.step("storyboard", "images")
    old = pipe.json("storyboard/long.json")["scenes"]
    old_img = {s["text"]: (pipe.dir / f"images/long/scene_{s['id']:03d}.png").read_bytes() for s in old}
    sd.clear()
    # A new first section renumbers every scene
    pipe.edit("## Hook", "## Cold open\n\nIt began with a single green dot on a radar screen.\n\n## Hook")
    pipe.step("storyboard", "images")
    new = pipe.json("storyboard/long.json")["scenes"]
    assert len(new) == len(old) + 1 and len(sd) == 1
    for s in new[1:]:
        assert (pipe.dir / f"images/long/scene_{s['id']:03d}.png").read_bytes() == old_img[s["text"]]


def test_prompt_edit_regenerates_only_that_image(pipe, sd):
    pipe.cfg["images"]["engine"] = "sdcpp"
    pipe.step("storyboard", "images")
    sd.clear()
    sb = pipe.json("storyboard/long.json")
    sb["scenes"][1]["prompt"] = "edited by hand"
    write_json(pipe.dir / "storyboard/long.json", sb)
    pipe.step("storyboard", "images")
    assert [p for p, _ in sd] == ["edited by hand"]


def test_projects_from_before_fingerprints_keep_their_images(pipe, sd):
    pipe.cfg["images"]["engine"] = "sdcpp"
    pipe.step("storyboard", "images")
    (pipe.dir / "images/long/stamps.json").unlink()
    sb = pipe.json("storyboard/long.json")
    for s in sb["scenes"]:
        del s["seed"]
    write_json(pipe.dir / "storyboard/long.json", sb)
    sd.clear()
    pipe.step("storyboard", "images")
    assert sd == []
    pipe.edit("## Hook", "## Cold open\n\nIt began with a single green dot on a radar screen.\n\n## Hook")
    (pipe.dir / "images/long/stamps.json").unlink()
    pipe.step("storyboard", "images")
    assert len(sd) == 1


# 4. Test cards are replaced once real images are switched on
def test_placeholders_are_replaced(pipe, sd):
    pipe.step("storyboard", "images")
    assert sd == []
    pipe.cfg["images"]["engine"] = "sdcpp"
    pipe.step("images")
    assert len(sd) == len(pipe.json("storyboard/long.json")["scenes"])
    pipe.step("images")
    assert len(sd) == len(pipe.json("storyboard/long.json")["scenes"])


# 5. Redoing a scene gives a new picture, and the choice sticks
def test_redo_scene_changes_seed(pipe, sd):
    pipe.cfg["images"]["engine"] = "sdcpp"
    pipe.step("storyboard", "images")
    first = dict(sd)["ship 1-1"]
    sd.clear()
    pipe.step("images", scenes=[1])
    pipe.step("images", scenes=[1], force=True)
    seeds = [seed for _, seed in sd]
    assert len({first, *seeds}) == 3
    pipe.step("images")
    assert len(sd) == 2


# 6. Namesakes are dropped and the main article gets most of the text limit
def test_sources(pipe):
    assert [s["title"] for s in pipe.json("research/facts.json")["sources"]] == ["SS Andrea Doria", "MS Stockholm"]
    text = (pipe.dir / "research/sources.md").read_text(encoding="utf-8")
    assert text.count("M" * 1000) >= 36 and "S" * 3000 in text and "ZZZ" not in text


def test_source_selection_falls_back_without_llm(pipe, monkeypatch):
    monkeypatch.setattr(llm.LLM, "chat", lambda *a, **k: "not json")
    pages = [{"title": t, "text": "x", "url": t} for t in
             ("SS Andrea Doria", "Andrea Doria", "Sinking of the Andrea Doria", "Loss of the Lusitania")]
    got = research.select_pages("SS Andrea Doria", pages, llm.LLM(pipe.cfg))
    assert [p["title"] for p in got] == ["SS Andrea Doria", "Sinking of the Andrea Doria"]


@pytest.mark.parametrize("lengths, expected", [
    ([100, 100], [100, 100]),
    ([60000], [40000]),
    ([60000, 1000], [39000, 1000]),
    ([60000, 50000, 50000], [28000, 6000, 6000]),
    ([5000, 50000, 2000], [5000, 33000, 2000]),
])
def test_share_budget(lengths, expected):
    assert research.share_budget(lengths, 40000) == expected


# 7. Abbreviations don't end a sentence
@pytest.mark.parametrize("text, expected", [
    ("Capt. Piero Calamai turned to port. He was late.", ["Capt. Piero Calamai turned to port.", "He was late."]),
    ("The U.S. Navy sent help to St. Lawrence Bay.", ["The U.S. Navy sent help to St. Lawrence Bay."]),
    ("She sailed for the U.S. The fog came later.", ["She sailed for the U.S.", "The fog came later."]),
    ("Lifeboat No. 7 was lowered by Dr. Smith.", ["Lifeboat No. 7 was lowered by Dr. Smith."]),
    ("Was it safe? He said no. Then it sank.", ["Was it safe?", "He said no.", "Then it sank."]),
    ("J. Bruce Ismay survived. Edward J. Smith did not.", ["J. Bruce Ismay survived.", "Edward J. Smith did not."]),
    ("It was built after World War I. Italy was proud.", ["It was built after World War I.", "Italy was proud."]),
    ("", []),
])
def test_split_sentences(text, expected):
    assert split_sentences(text) == expected


# 10. The settings that worked on the RX 7600 are the defaults
def test_default_image_settings():
    ic = load_config()["images"]
    args = ic["args"]
    assert ic["sd_binary"].endswith("sd-cli.exe")
    assert args[args.index("--auto-fit") + 1] == "off"
    assert args[args.index("--vae") + 1] == "models/sd/sdxl_vae.safetensors"


def test_full_run_both_formats(pipe):
    pipe.step(*cli.DOC_STEPS, variants=("long", "shorts"))
    for v in ("long", "shorts"):
        d = durations(pipe.dir / f"output/ss-andrea-doria_{v}.mp4")
        assert d["v"] == pytest.approx(d["a"], abs=0.2)
    assert not list(pipe.dir.rglob("tmp_*"))
