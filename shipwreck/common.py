"""Shared helpers: config loading, project paths, JSON io."""
from __future__ import annotations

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


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"(?<=[.!?…])\s+(?=[\"'“A-Z0-9])", text)
    return [p.strip() for p in parts if p.strip()]


def log(msg: str) -> None:
    print(f"[shipwreck] {msg}", flush=True)
