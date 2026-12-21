"""Shared helpers: config loading, project paths, JSON io."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config(path: str | Path | None = None) -> dict:
    path = Path(path) if path else ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s or "project"


def resolve(p: str | Path) -> Path:
    """Paths in config are relative to the repo root."""
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


def deep_merge(base: dict, over: dict) -> dict:
    """Return a copy of base with over merged in (nested dicts merged, other values replaced)."""
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


FORMATS = ("documentary", "tierlist")


@dataclass
class Project:
    topic: str
    dir: Path
    format: str = "documentary"

    @classmethod
    def open(cls, topic: str, cfg: dict, fmt: str | None = None) -> "Project":
        """fmt=None keeps the format stored in project.json (documentary for old projects)."""
        d = resolve(cfg.get("projects_dir", "projects")) / slugify(topic)
        d.mkdir(parents=True, exist_ok=True)
        meta_p = d / "project.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {"topic": topic}
        if fmt and meta.get("format") and meta["format"] != fmt:
            raise SystemExit(f"Bu proje '{meta['format']}' formatında oluşturulmuş: {d}. "
                             f"--format {fmt} için konuyu farklı yaz ya da klasörü sil.")
        meta["format"] = fmt or meta.get("format") or "documentary"
        meta_p.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        return cls(meta["topic"], d, meta["format"])

    def path(self, *parts: str) -> Path:
        p = self.dir.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


def read_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def digest(*parts) -> str:
    """Fingerprint of the inputs an output was made from, used to notice stale files."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


# Always followed by a name, so the dot never ends a sentence
_TITLES = {"capt", "cpt", "cmdr", "cdr", "lt", "col", "gen", "adm", "sgt", "maj", "mr", "mrs", "ms", "dr",
           "prof", "rev", "hon", "st", "mt", "ft", "vs", "messrs", "s.s", "h.m.s", "r.m.s", "m.v", "m.s", "u.s.s"}
# Only an abbreviation when a number follows ("No. 7", but "He said no. Then...")
_BEFORE_NUMBER = {"no", "nos", "approx", "ca", "vol", "pp", "fig"}
# Can also end a sentence, so the next word decides
_AMBIGUOUS = {"co", "corp", "inc", "ltd", "bros"}
_STARTERS = {"the", "a", "an", "it", "its", "he", "she", "they", "we", "i", "you", "his", "her", "their", "this",
             "that", "these", "those", "there", "then", "in", "on", "at", "by", "from", "for", "with", "but", "and",
             "or", "so", "yet", "when", "while", "after", "before", "as", "if", "what", "who", "how", "why", "where",
             "no", "not", "one", "some", "all", "many", "most", "only", "now", "still", "even", "every", "within",
             "until", "to", "of", "once", "nobody", "nothing", "today", "later", "instead", "both", "each"}


def _continues(left: str, right: str) -> bool:
    """True if the dot at the end of `left` belongs to an abbreviation, not to a sentence end."""
    word = left.split()[-1].lstrip("\"'“‘(").removesuffix(".")
    if not left.endswith(".") or not word:
        return False
    low, nxt = word.lower(), re.sub(r"[^\w].*", "", right.lstrip("\"'“‘").split()[0]).lower()
    if low in _TITLES:
        return True
    if low in _BEFORE_NUMBER:
        return right[0].isdigit()
    # "J." or "U.S.", but not the numeral in "World War I." or "George V."
    initials = re.fullmatch(r"[A-Z](\.[A-Z])*", word) is not None and word not in ("I", "V", "X")
    return (initials or low in _AMBIGUOUS) and nxt not in _STARTERS


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    out: list[str] = []
    for part in re.split(r"(?<=[.!?…])\s+(?=[\"'“A-Z0-9])", text):
        if out and part and _continues(out[-1], part):
            out[-1] += " " + part
        elif part:
            out.append(part)
    return out


def log(msg: str) -> None:
    print(f"[shipwreck] {msg}", flush=True)
