"""Tier list step 5 ("images"): draw every scene with Pillow. No GPU needed.

For "drop" scenes it also writes scene_XXX_base.png (board without the new card),
scene_XXX_card.png (the card, transparent corners) and scene_XXX_anim.json; the shared
assemble step turns those into a short animation of the card landing in its row.
Colors, tier names and fonts come from config tierlist.tiers / tierlist.visuals.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..common import Project, digest, log, read_json, resolve, write_json
from ..images import read_stamps

FONT_CANDIDATES = {
    True: ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
           "arialbd.ttf", "DejaVuSans-Bold.ttf"],
    False: ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "arial.ttf", "DejaVuSans.ttf"],
}
_custom: dict[bool, str | None] = {True: None, False: None}


@lru_cache(maxsize=256)
def font(size: int, bold: bool = True):
    for path in ([_custom[bold]] if _custom[bold] else []) + FONT_CANDIDATES[bold]:
        try:
            return ImageFont.truetype(str(resolve(path)) if path == _custom[bold] else path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def hex2rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def text_w(d: ImageDraw.ImageDraw, s: str, f) -> int:
    return int(d.textlength(s, font=f))


def wrap_px(d, text: str, f, width: int) -> list[str]:
    lines = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            trial = f"{cur} {word}".strip()
            if text_w(d, trial, f) <= width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def fit_text(d, text: str, box_w: int, box_h: int, max_size: int, min_size: int = 14, bold=True, spacing=1.15):
    """Largest font size at which text wraps into the box. Returns (font, lines, line_height)."""
    size = max_size
    while True:
        f = font(size, bold)
        lines = wrap_px(d, text, f, box_w)
        lh = int(size * spacing)
        if (len(lines) * lh <= box_h and all(text_w(d, l, f) <= box_w for l in lines)) or size <= min_size:
            return f, lines, lh
        size -= 2


def draw_lines(d, lines, f, lh, x, y, fill, align="left", box_w=0):
    for i, l in enumerate(lines):
        lx = x + (box_w - text_w(d, l, f)) // 2 if align == "center" else x
        d.text((lx, y + i * lh), l, font=f, fill=fill)


class Theme:
    def __init__(self, cfg: dict, tiers_doc: dict):
        tc = cfg["tierlist"]
        vc = tc.get("visuals", {})
        _custom[True], _custom[False] = vc.get("font_bold"), vc.get("font")
        self.bg = hex2rgb(vc.get("background", "#15171e"))
        self.panel = hex2rgb(vc.get("panel", "#22252f"))
        self.card = hex2rgb(vc.get("card", "#f3efe6"))
        self.card_text = hex2rgb(vc.get("card_text", "#16171c"))
        self.text = hex2rgb(vc.get("text", "#f3efe6"))
        self.muted = hex2rgb(vc.get("muted", "#9aa0ad"))
        self.accent = hex2rgb(vc.get("accent", "#ffd166"))
        self.channel = vc.get("channel_name", "")
        self.colors = {t["label"]: hex2rgb(t["color"]) for t in tc["tiers"]}
        un = tc.get("unproven", {})
        self.colors[tiers_doc["unproven"]] = hex2rgb(un.get("color", "#5c6270"))
        self.unproven_title = un.get("title", "Not enough evidence")
        self.rows = list(tiers_doc["tiers"])
        if any(e["tier"] == tiers_doc["unproven"] for e in tiers_doc["items"]):
            self.rows.append(tiers_doc["unproven"])
        self.unproven = tiers_doc["unproven"]


# ---------------------------------------------------------------- board

class Board:
    def __init__(self, W: int, H: int, theme: Theme, title: str, tiers_doc: dict):
        self.W, self.H, self.t, self.title = W, H, theme, title
        self.tier_of = {e["name"]: e["tier"] for e in tiers_doc["items"]}
        vertical = H > W
        self.top = int(H * (0.13 if vertical else 0.115))
        self.bottom = H - int(H * (0.16 if vertical else 0.03))   # shorts: leave room for subtitles
        self.left = int(W * 0.03)
        self.right = W - self.left
        self.label_w = int(W * (0.15 if vertical else 0.085))
        self.gap = max(6, W // 240)
        n = len(theme.rows)
        self.row_h = (self.bottom - self.top - self.gap * (n - 1)) // n
        per_row: dict[str, int] = {}
        for _, tier in self.tier_of.items():
            per_row[tier] = per_row.get(tier, 0) + 1
        most = max([1, *per_row.values()])
        avail = self.right - self.left - self.label_w - self.gap * 2
        self.card_h = self.row_h - self.gap * 2
        self.card_w = int(min(self.card_h * 2.1, (avail - self.gap * (most - 1)) / most))

    def row_y(self, tier: str) -> int:
        return self.top + self.t.rows.index(tier) * (self.row_h + self.gap)

    def slot(self, name: str, order: list[str]) -> tuple[int, int]:
        tier = self.tier_of[name]
        same = [n for n in order if self.tier_of.get(n) == tier]
        i = same.index(name)
        x = self.left + self.label_w + self.gap * 2 + i * (self.card_w + self.gap)
        return x, self.row_y(tier) + self.gap

    def card(self, name: str, highlight: bool = False) -> Image.Image:
        w, h = self.card_w, self.card_h
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        r = max(8, h // 10)
        if highlight:
            d.rounded_rectangle([0, 0, w - 1, h - 1], r, fill=self.t.accent)
            d.rounded_rectangle([4, 4, w - 5, h - 5], r - 3, fill=self.t.card)
        else:
            d.rounded_rectangle([0, 0, w - 1, h - 1], r, fill=self.t.card)
        pad = max(6, w // 14)
        f, lines, lh = fit_text(d, name, w - 2 * pad, h - 2 * pad, max_size=int(h * 0.3), min_size=12)
        draw_lines(d, lines, f, lh, pad, (h - len(lines) * lh) // 2, self.t.card_text, "center", w - 2 * pad)
        return img

    def render(self, placed: list[str], target_tier: str | None = None) -> Image.Image:
        t = self.t
        img = Image.new("RGB", (self.W, self.H), t.bg)
        d = ImageDraw.Draw(img)
        tf, tl, tlh = fit_text(d, self.title, int(self.W * 0.9), self.top - int(self.H * 0.03),
                               max_size=int(self.top * 0.55), min_size=18)
        draw_lines(d, tl, tf, tlh, int(self.W * 0.05), (self.top - len(tl) * tlh) // 2, t.text, "center", int(self.W * 0.9))
        for tier in t.rows:
            y = self.row_y(tier)
            col = t.colors[tier]
            row_fill = tuple(min(255, c + 18) for c in t.panel) if tier == target_tier else t.panel
            d.rounded_rectangle([self.left, y, self.right, y + self.row_h], 10, fill=row_fill)
            d.rounded_rectangle([self.left, y, self.left + self.label_w, y + self.row_h], 10, fill=col)
            lf, ll, llh = fit_text(d, tier, self.label_w - 16, self.row_h - 16,
                                   max_size=int(self.row_h * 0.55), min_size=14)
            draw_lines(d, ll, lf, llh, self.left + 8, y + (self.row_h - len(ll) * llh) // 2, (20, 20, 24), "center",
                       self.label_w - 16)
            if tier == t.unproven:
                sf = font(max(12, self.row_h // 6), False)
                d.text((self.right - text_w(d, t.unproven_title, sf) - 14, y + 8), t.unproven_title, font=sf, fill=t.muted)
        for name in placed:
            if name in self.tier_of:
                x, y = self.slot(name, placed)
                c = self.card(name)
                img.paste(c, (x, y), c)
        return img


# ---------------------------------------------------------------- cards

def panel_canvas(W, H, t: Theme):
    img = Image.new("RGB", (W, H), t.bg)
    d = ImageDraw.Draw(img)
    m = int(min(W, H) * 0.06)
    bottom = H - (int(H * 0.17) if H > W else m)
    d.rounded_rectangle([m, m, W - m, bottom], 28, fill=t.panel)
    return img, d, m, bottom


def badge(d, x, y, text, fill, f, fg=(20, 20, 24)):
    pad = int(f.size * 0.45)
    w = text_w(d, text, f) + 2 * pad
    h = int(f.size * 1.5)
    d.rounded_rectangle([x, y, x + w, y + h], h // 2, fill=fill)
    d.text((x + pad, y + (h - f.size) // 2 - 2), text, font=f, fill=fg)
    return w, h


def title_card(W, H, t: Theme, title: str, subtitle: str):
    img = Image.new("RGB", (W, H), t.bg)
    d = ImageDraw.Draw(img)
    stripe = H // 40
    n = len(t.rows)
    for i, tier in enumerate(t.rows):
        d.rectangle([i * W // n, H - stripe, (i + 1) * W // n, H], fill=t.colors[tier])
    f, lines, lh = fit_text(d, title, int(W * 0.84), int(H * 0.45), max_size=int(min(W, H) * 0.13))
    y = int(H * 0.38) - len(lines) * lh // 2
    draw_lines(d, lines, f, lh, int(W * 0.08), y, t.text, "center", int(W * 0.84))
    sf, sl, slh = fit_text(d, subtitle, int(W * 0.8), int(H * 0.12), max_size=int(min(W, H) * 0.045), bold=False)
    draw_lines(d, sl, sf, slh, int(W * 0.1), y + len(lines) * lh + int(H * 0.04), t.muted, "center", int(W * 0.8))
    if t.channel:
        cf = font(int(min(W, H) * 0.03))
        d.text(((W - text_w(d, t.channel, cf)) // 2, int(H * 0.08)), t.channel, font=cf, fill=t.accent)
    return img


def item_card(W, H, t: Theme, item: dict):
    img, d, m, bottom = panel_canvas(W, H, t)
    inner = W - 4 * m
    small = font(int(min(W, H) * 0.035))
    d.text((2 * m, 2 * m), "NEXT UP", font=small, fill=t.accent)
    f, lines, lh = fit_text(d, item["name"], inner, int((bottom - m) * 0.32), max_size=int(min(W, H) * 0.14))
    y = 2 * m + int(small.size * 2)
    draw_lines(d, lines, f, lh, 2 * m, y, t.text)
    y += len(lines) * lh + int(H * 0.03)
    if item.get("description"):
        df, dl, dlh = fit_text(d, item["description"], inner, int((bottom - y) * 0.45),
                               max_size=int(min(W, H) * 0.05), bold=False)
        draw_lines(d, dl, df, dlh, 2 * m, y, t.muted)
        y += len(dl) * dlh + int(H * 0.04)
    papers = item.get("papers", [])
    ev = (f"{len(papers)} {'study' if len(papers) == 1 else 'studies'}  ·  strongest: {item.get('best_design', 'none')}"
          if papers else "No solid research found")
    ef = font(int(min(W, H) * 0.04), False)
    for ln in wrap_px(d, ev, ef, inner):
        d.text((2 * m, y), ln, font=ef, fill=t.text)
        y += int(ef.size * 1.3)
    qf = font(int(min(W, H) * 0.16))
    q = "?"
    d.text((W - 2 * m - text_w(d, q, qf), bottom - m - qf.size - 10), q, font=qf, fill=t.accent)
    return img


LEVEL_COLORS = {5: "#06d6a0", 4: "#4cc9f0", 3: "#ffd166", 2: "#ff9f43", 1: "#adb5bd", 0: "#adb5bd"}


def study_card(W, H, t: Theme, item_name: str, paper: dict, finding: dict | None):
    img, d, m, bottom = panel_canvas(W, H, t)
    inner = W - 4 * m
    unit = min(W, H)
    y = 2 * m
    bf = font(int(unit * 0.032))
    bw, bh = badge(d, 2 * m, y, paper["design"].upper(), hex2rgb(LEVEL_COLORS.get(paper["level"], "#adb5bd")), bf)
    yf = font(int(unit * 0.032), False)
    d.text((2 * m + bw + 20, y + (bh - yf.size) // 2 - 2), f"{paper['year']}  ·  {item_name}", font=yf, fill=t.muted)
    y += bh + int(H * 0.035)
    tf, tl, tlh = fit_text(d, paper["title"], inner, int((bottom - y) * 0.3), max_size=int(unit * 0.05), min_size=16)
    draw_lines(d, tl, tf, tlh, 2 * m, y, t.text)
    y += len(tl) * tlh + int(H * 0.015)
    who = f"{paper['first_author']}{' et al.' if paper.get('n_authors', 1) > 1 else ''}  ·  {paper['journal']}"
    wf = font(int(unit * 0.028), False)
    for ln in wrap_px(d, who, wf, inner)[:2]:
        d.text((2 * m, y), ln, font=wf, fill=t.muted)
        y += int(wf.size * 1.3)
    y += int(H * 0.035)
    d.rectangle([2 * m, y, 2 * m + 8, bottom - m - int(unit * 0.07)], fill=t.accent)
    text = (finding or {}).get("finding") or paper.get("tldr") or ""
    if text:
        ff, fl, flh = fit_text(d, text, inner - 40, bottom - m - int(unit * 0.08) - y,
                               max_size=int(unit * 0.06), min_size=16)
        draw_lines(d, fl, ff, flh, 2 * m + 32, y, t.text)
    foot = [f"PubMed {paper['pmid']}"]
    if finding and finding.get("n") and finding["n"] != "not stated":
        foot.insert(0, f"n = {finding['n']}")
    if paper.get("citation_count"):
        foot.append(f"cited {paper['citation_count']}x")
    ff2 = font(int(unit * 0.028), False)
    d.text((2 * m, bottom - m - ff2.size), "  ·  ".join(foot), font=ff2, fill=t.muted)
    return img


def sponsor_card(W, H, t: Theme, text: str):
    img = Image.new("RGB", (W, H), t.bg)
    d = ImageDraw.Draw(img)
    f = font(int(min(W, H) * 0.1))
    d.text(((W - text_w(d, text, f)) // 2, (H - f.size) // 2), text, font=f, fill=t.accent)
    return img


# ---------------------------------------------------------------- step

def run(project: Project, cfg: dict, variant: str = "long", force: bool = False,
        only: list[int] | None = None) -> None:
    sb = read_json(project.path("storyboard", f"{variant}.json"))
    tiers_doc = read_json(project.path("tiers", "tiers.json"))
    research = read_json(project.path("research", "items.json"))
    items = {i["name"]: i for i in research["items"]}
    W, H = cfg["video"]["long_size"] if variant == "long" else cfg["video"]["shorts_size"]
    t = Theme(cfg, tiers_doc)
    title = tiers_doc.get("title") or project.topic
    vc = cfg["tierlist"].get("visuals", {})
    board_title = vc.get("board_title") or title
    board = Board(W, H, t, board_title, tiers_doc)
    drop_s = float(vc.get("drop_seconds", 0.6))
    reveal = [e["name"] for e in sorted(tiers_doc["items"], key=lambda e: e.get("reveal", 0))]

    stamps_p, stamps = read_stamps(project, variant)
    look = {k: cfg["tierlist"].get(k) for k in ("visuals", "tiers", "unproven")}

    def stamp(s: dict) -> str:
        return digest(s, items.get(s.get("item")), tiers_doc, project.topic, look, W, H)

    def current(s: dict) -> bool:
        name = f"scene_{s['id']:03d}.png"
        return stamps.get(name) == stamp(s) and (stamps_p.parent / name).exists()

    todo = [s for s in sb["scenes"] if (s["id"] in only if only is not None else force or not current(s))]
    log(f"images[{variant}]: {len(todo)} sahne çiziliyor ({W}x{H})")
    for s in todo:
        out = project.path("images", variant, f"scene_{s['id']:03d}.png")
        anim_p = out.with_name(f"scene_{s['id']:03d}_anim.json")
        if anim_p.exists():
            anim_p.unlink()
        kind = s["kind"]
        if kind == "title":
            img = title_card(W, H, t, title, vc.get("subtitle", "Ranked by what the research actually says"))
        elif kind == "board":
            img = board.render([n for n in reveal if n in s.get("revealed", [])])
        elif kind == "item":
            img = item_card(W, H, t, items.get(s["item"], {"name": s["item"]}))
        elif kind == "study":
            it = items.get(s["item"], {})
            paper = next(p for p in it.get("papers", []) if p["pmid"] == s["pmid"])
            finding = next((f for f in it.get("findings", []) if str(f.get("pmid")) == s["pmid"]), None)
            img = study_card(W, H, t, s["item"], paper, finding)
        elif kind == "sponsor":
            img = sponsor_card(W, H, t, vc.get("sponsor_label", "Sponsor"))
        elif kind == "drop":
            before = [n for n in reveal if n in s.get("revealed", []) and n != s["item"]]
            placed = before + [s["item"]]
            tier = board.tier_of[s["item"]]
            base = board.render(before, target_tier=tier)
            card = board.card(s["item"], highlight=True)
            x, y = board.slot(s["item"], placed)
            base_p = out.with_name(f"scene_{s['id']:03d}_base.png")
            card_p = out.with_name(f"scene_{s['id']:03d}_card.png")
            base.save(base_p)
            card.save(card_p)
            img = base.copy()
            img.paste(card, (x, y), card)
            write_json(anim_p, {"type": "drop", "base": base_p.name, "overlay": card_p.name,
                                "x": x, "y": y, "y0": -card.height, "duration": drop_s})
        else:
            raise SystemExit(f"bilinmeyen sahne türü: {kind}")
        img.save(out)
        stamps[out.name] = stamp(s)
        write_json(stamps_p, stamps)
    log(f"images[{variant}]: tamam -> {Path(project.path('images', variant, 'x')).parent}")
