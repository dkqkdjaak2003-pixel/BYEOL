"""Visual design: fonts, caption styling, badges, step rail, title/CTA cards.

Everything here draws 1080x1920 RGBA PNGs with Pillow; render.py composites
them over footage with ffmpeg.

Caption markup: wrap a keyword in square brackets to highlight it,
e.g. "블록 하나로 [이글루 완성]". A "\n" forces a line break; in two-line
headlines the second line is drawn in the accent colour.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920


# ── theme ────────────────────────────────────────────────────────────────
def _rgb(hex_: str) -> tuple[int, int, int]:
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


@dataclass
class Theme:
    layout: str = "full"          # "full" (full-bleed reels) | "frame" (dark card)
    brand: str = ""               # small brand name shown top-left
    accent: str = "#FF7A1A"       # STEP pill, counter, 2nd headline line
    highlight: str = "#FFD400"    # [keyword] colour in captions
    background: str = "#0B0B0D"   # frame layout / card background
    step_rail: bool = True        # show the left rail at all (full layout)
    rail: str = "steps"           # "steps" (STEP 1..N list) | "ranking" (1위..N위 thumbnails)
    ranking_order: str = "countdown"   # countdown: N위 → 1위 순서로 공개 | countup: 1위 → N위
    cta_button: str = "구매하러 가기 →"

    @classmethod
    def from_product(cls, product: dict) -> "Theme":
        s = dict(product.get("style") or {})
        t = cls(**{k: v for k, v in s.items() if k in cls.__dataclass_fields__})
        if not t.brand:
            t.brand = str(product.get("brand") or "")
        if t.layout not in ("full", "frame"):
            raise ValueError(f"style.layout must be 'full' or 'frame', got {t.layout!r}")
        if t.rail not in ("steps", "ranking"):
            raise ValueError(f"style.rail must be 'steps' or 'ranking', got {t.rail!r}")
        if t.ranking_order not in ("countdown", "countup"):
            raise ValueError("style.ranking_order must be 'countdown' or 'countup'")
        return t

    @property
    def accent_rgb(self): return _rgb(self.accent)
    @property
    def highlight_rgb(self): return _rgb(self.highlight)
    @property
    def bg_rgb(self): return _rgb(self.background)


# ── fonts ────────────────────────────────────────────────────────────────
_FONT_DIRS = [Path.home() / "Library/Fonts", Path("/Library/Fonts"),
              Path("/opt/homebrew/share/fonts"), Path("/usr/local/share/fonts"),
              Path("/usr/share/fonts"), Path.home() / ".local/share/fonts"]


@lru_cache(maxsize=None)
def _font_file(style: str) -> str:
    # 1) direct file search — macOS (Homebrew cask font-noto-sans-cjk-kr installs
    #    ~/Library/Fonts/NotoSansCJKkr-<Weight>.otf) has no fc-match by default
    names = [f"NotoSansCJKkr-{style}.otf", f"NotoSansKR-{style}.otf", f"NotoSansKR-{style}.ttf",
             f"NotoSansCJK-{style}.ttc"]
    for d in _FONT_DIRS:
        if d.is_dir():
            for n in names:
                hits = list(d.rglob(n))
                if hits:
                    return str(hits[0])
    # 2) fontconfig (Linux)
    try:
        path = subprocess.run(
            ["fc-match", "-f", "%{file}", f"Noto Sans CJK KR:style={style}"],
            capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        path = ""
    if not path or "CJK" not in path and "KR" not in path:
        raise RuntimeError("한글 폰트가 없습니다. 맥: brew install --cask font-noto-sans-cjk-kr / "
                           "우분투: sudo apt install fonts-noto-cjk fonts-noto-cjk-extra")
    return path


@lru_cache(maxsize=None)
def font(size: int, weight: str = "Black") -> ImageFont.FreeTypeFont:
    path = _font_file(weight)
    # .ttc collections hold JP/KR/SC/TC/HK faces; pick the Korean one by name
    if path.endswith(".ttc"):
        for idx in range(10):
            try:
                f = ImageFont.truetype(path, size, index=idx)
            except OSError:
                break
            if " KR" in " ".join(f.getname()):
                return f
    return ImageFont.truetype(path, size)


# ── rich text (highlighted keywords) ─────────────────────────────────────
Run = tuple[str, bool]   # (text, highlighted)


def parse_markup(text: str) -> list[list[Run]]:
    """'a [b] c\\nd' -> [[('a ',F),('b',T),(' c',F)], [('d',F)]]"""
    lines = []
    for raw in text.split("\n"):
        runs: list[Run] = []
        buf, hl = "", False
        for ch in raw:
            if ch == "[" and not hl:
                if buf: runs.append((buf, False))
                buf, hl = "", True
            elif ch == "]" and hl:
                if buf: runs.append((buf, True))
                buf, hl = "", False
            else:
                buf += ch
        if buf:
            runs.append((buf, hl))
        lines.append(runs)
    return lines


def strip_markup(text: str) -> str:
    return text.replace("[", "").replace("]", "")


def _wrap_runs(runs: list[Run], f: ImageFont.FreeTypeFont, max_w: int) -> list[list[Run]]:
    """Greedy wrap that prefers breaking at spaces and keeps highlight flags."""
    chars = [(c, hl) for t, hl in runs for c in t]
    lines, cur = [], []
    for c, hl in chars:
        cur.append((c, hl))
        if len(cur) > 1 and f.getlength("".join(x for x, _ in cur)) > max_w:
            spaces = [i for i, (x, _) in enumerate(cur) if x == " "]
            if spaces and spaces[-1] > 0:
                cut = spaces[-1]
                lines.append(cur[:cut])
                cur = cur[cut + 1:]
            else:
                lines.append(cur[:-1])
                cur = cur[-1:]
    if cur:
        lines.append(cur)
    out = []
    for line in lines:
        merged: list[Run] = []
        for c, hl in line:
            if merged and merged[-1][1] == hl:
                merged[-1] = (merged[-1][0] + c, hl)
            else:
                merged.append((c, hl))
        out.append(merged)
    return out


def draw_rich(d: ImageDraw.ImageDraw, text: str, *, y: int, size: int, max_w: int,
              color, hl_color, second_line_color=None, stroke: int = 0,
              stroke_color=(0, 0, 0), line_gap: float = 1.22, align: str = "center",
              x: int = 0, weight: str = "Black", anchor_bottom: bool = False) -> int:
    """Draw markup text; returns the y just below the last line."""
    f = font(size, weight)
    lines: list[list[Run]] = []
    for runs in parse_markup(text):
        lines += _wrap_runs(runs, f, max_w)
    lh = int(size * line_gap)
    if anchor_bottom:
        y -= lh * len(lines)
    for i, runs in enumerate(lines):
        total = sum(f.getlength(t) for t, _ in runs)
        cx = (W - total) / 2 if align == "center" else x
        base = second_line_color if (second_line_color and i == 1) else color
        for t, hl in runs:
            fill = hl_color if hl else base
            d.text((cx, y), t, font=f, fill=fill,
                   stroke_width=stroke, stroke_fill=stroke_color)
            cx += f.getlength(t)
        y += lh
    return y


# ── small components ─────────────────────────────────────────────────────
def pill(d: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, *, size: int = 34,
         fill=(255, 122, 26), color=(255, 255, 255), outline=None, pad=(22, 12),
         weight: str = "Bold") -> tuple[int, int]:
    f = font(size, weight)
    l, t, r, b = d.textbbox((0, 0), text, font=f)
    x, y = xy
    w, h = (r - l) + pad[0] * 2, (b - t) + pad[1] * 2
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=fill,
                        outline=outline, width=3 if outline else 0)
    d.text((x + pad[0] - l, y + pad[1] - t), text, font=f, fill=color)
    return w, h


def header(d: ImageDraw.ImageDraw, th: Theme, step: int | None, total: int | None,
           step_label: str | None, badges: list[str], y: int = 96,
           rank: int | None = None) -> None:
    """Brand + STEP (or rank) pill on the left, big counter on the right."""
    x = 56
    if th.brand:
        f = font(36, "Black")
        d.text((x, y + 4), th.brand, font=f, fill=(255, 255, 255),
               stroke_width=3, stroke_fill=(0, 0, 0, 120))
        x += int(f.getlength(th.brand)) + 22
    if rank:
        label = f"{rank}위" + (f" · {strip_markup(step_label)}" if step_label else "")
        pill(d, (x, y), label, size=32, fill=th.accent_rgb)
        fb, fs = font(96, "Black"), font(44, "Black")
        tw = fb.getlength(str(rank)) + 6 + fs.getlength("위")
        rx = W - 56 - tw
        d.text((rx, y - 32), str(rank), font=fb, fill=th.accent_rgb,
               stroke_width=3, stroke_fill=(0, 0, 0, 120))
        d.text((rx + fb.getlength(str(rank)) + 6, y + 14), "위", font=fs, fill=(255, 255, 255),
               stroke_width=3, stroke_fill=(0, 0, 0, 120))
    elif step:
        label = f"STEP {step}" + (f" · {step_label}" if step_label else "")
        pill(d, (x, y), label, size=32, fill=th.accent_rgb)
    if step and total and not rank:
        fb, fs = font(88, "Black"), font(34, "Bold")
        num, tot = f"{step:02d}", f"/{total:02d}"
        tw = fb.getlength(num) + 8 + fs.getlength(tot)
        rx = W - 56 - tw
        d.text((rx, y - 26), num, font=fb, fill=th.accent_rgb,
               stroke_width=3, stroke_fill=(0, 0, 0, 120))
        d.text((rx + fb.getlength(num) + 8, y + 26), tot, font=fs, fill=(200, 200, 200))
    bx = 56
    for b in badges:
        w, _ = pill(d, (bx, y + 70), b, size=26, fill=(0, 0, 0, 150), pad=(16, 8))
        bx += w + 10


def step_rail(img: Image.Image, th: Theme, labels: list[str], current: int) -> None:
    """Vertical STEP list (like a ranking widget); current step lit in accent."""
    n = len(labels)
    row, pad = 104, 18
    x0, y0 = 36, 300
    w = 236
    panel = Image.new("RGBA", img.size, (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle((x0, y0, x0 + w, y0 + pad * 2 + row * n), radius=36,
                         fill=(15, 15, 18, 170))
    for i, lab in enumerate(labels, 1):
        y = y0 + pad + (i - 1) * row
        active, done = i == current, i < current
        if active:
            pd.rounded_rectangle((x0 + 10, y + 6, x0 + w - 10, y + row - 6), radius=26,
                                 fill=th.accent_rgb + (255,))
        num_col = (255, 255, 255, 255) if active else (255, 255, 255, 140 if done else 210)
        fnum, flab = font(40, "Black"), font(32, "Bold")
        pd.text((x0 + 30, y + 24), f"{i}", font=fnum, fill=num_col)
        short = strip_markup(lab)[:4]
        pd.text((x0 + 82, y + 31), short, font=flab, fill=num_col)
    img.alpha_composite(panel)


@dataclass
class RankRow:
    rank: int
    thumb: Path | None
    revealed: bool
    active: bool


def _square_thumb(src: Path, size: int) -> Image.Image:
    im = Image.open(src).convert("RGB")
    side = min(im.width, im.height)
    l, t = (im.width - side) // 2, (im.height - side) // 2
    return im.crop((l, t, l + side, t + side)).resize((size, size), Image.LANCZOS)


def ranking_rail(img: Image.Image, th: Theme, rows: list[RankRow]) -> None:
    """'1위 [thumb]' list; empty slots until an item is revealed, current one lit."""
    rows = sorted(rows, key=lambda r: r.rank)
    n = len(rows)
    row, pad, thumb = 118, 20, 92
    x0, y0, w = 36, 290, 236
    panel = Image.new("RGBA", img.size, (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle((x0, y0, x0 + w, y0 + pad * 2 + row * n), radius=40,
                         fill=(15, 15, 18, 185), outline=(255, 255, 255, 40), width=2)
    frank = font(44, "Black")
    for i, r in enumerate(rows):
        y = y0 + pad + i * row
        cy = y + row // 2
        col = th.accent_rgb + (255,) if r.active else \
            ((255, 255, 255, 255) if r.revealed else (255, 255, 255, 150))
        label = f"{r.rank}위"
        l, t, rr, b = pd.textbbox((0, 0), label, font=frank)
        pd.text((x0 + 22 - l, cy - (b - t) // 2 - t), label, font=frank, fill=col,
                stroke_width=2, stroke_fill=(0, 0, 0, 160))
        tx, ty = x0 + w - thumb - 20, cy - thumb // 2
        box = (tx, ty, tx + thumb, ty + thumb)
        if r.revealed and r.thumb and r.thumb.exists():
            mask = Image.new("L", (thumb, thumb), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, thumb, thumb), radius=22, fill=255)
            panel.paste(_square_thumb(r.thumb, thumb).convert("RGBA"), (tx, ty), mask)
        else:
            pd.rounded_rectangle(box, radius=22, fill=(44, 44, 50, 235),
                                 outline=(255, 255, 255, 110), width=3)
        if r.active:
            pd.rounded_rectangle((tx - 6, ty - 6, tx + thumb + 6, ty + thumb + 6), radius=28,
                                 outline=th.accent_rgb + (255,), width=6)
    img.alpha_composite(panel)


def gradient(img: Image.Image, top: int, bottom: int, alpha_top: int, alpha_bottom: int) -> None:
    g = Image.new("L", (1, bottom - top))
    for yy in range(bottom - top):
        g.putpixel((0, yy), int(alpha_top + (alpha_bottom - alpha_top) * yy / (bottom - top)))
    shade = Image.new("RGBA", (W, bottom - top), (0, 0, 0, 255))
    shade.putalpha(g.resize((W, bottom - top)))
    img.alpha_composite(shade, (0, top))


# ── frame layout geometry ────────────────────────────────────────────────
FRAME_BOX = (90, 560, 990, 1760)   # where footage sits in the "frame" layout
FRAME_RADIUS = 40


def frame_box_for(aspect: float) -> tuple[int, int, int, int]:
    """Fit footage of width/height `aspect` inside FRAME_BOX, centred."""
    x0, y0, x1, y1 = FRAME_BOX
    bw, bh = x1 - x0, y1 - y0
    w, h = (bw, int(bw / aspect)) if bw / aspect <= bh else (int(bh * aspect), bh)
    w, h = w - w % 2, h - h % 2
    x = x0 + (bw - w) // 2
    return x, y0, w, h


# ── overlays for footage segments ────────────────────────────────────────
def footage_overlay(out: Path, th: Theme, *, caption: str, step: int, total: int,
                    step_labels: list[str], badges: list[str], aspect: float,
                    note: str | None = None, rank: int | None = None,
                    rank_rows: list[RankRow] | None = None) -> Path:
    label = step_labels[step - 1] if step_labels and step else None
    if th.layout == "frame":
        img = Image.new("RGBA", (W, H), th.bg_rgb + (255,))
        x, y, w, h = frame_box_for(aspect)
        hole = Image.new("L", (W, H), 255)
        ImageDraw.Draw(hole).rounded_rectangle((x, y, x + w, y + h), radius=FRAME_RADIUS, fill=0)
        img.putalpha(hole)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((x - 3, y - 3, x + w + 3, y + h + 3), radius=FRAME_RADIUS + 3,
                            outline=(48, 48, 54), width=4)
        header(d, th, step, total, label, badges, rank=rank)
        draw_rich(d, caption, y=250, size=96, max_w=W - 120, color=(255, 255, 255),
                  hl_color=th.accent_rgb, second_line_color=th.accent_rgb,
                  align="left", x=60)
        if note:
            d.text((60, y + h + 40), f"※ {note}", font=font(28, "Regular"),
                   fill=(150, 150, 156))
    else:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gradient(img, 0, 420, 170, 0)
        gradient(img, 1180, H, 0, 200)
        if th.step_rail and th.rail == "ranking" and rank_rows:
            ranking_rail(img, th, rank_rows)
        elif th.step_rail and step_labels:
            step_rail(img, th, step_labels, step)
        d = ImageDraw.Draw(img)
        header(d, th, step, total, label, badges, rank=rank)
        draw_rich(d, caption, y=1640, size=94, max_w=W - 140, color=(255, 255, 255),
                  hl_color=th.highlight_rgb, stroke=9, stroke_color=(0, 0, 0),
                  anchor_bottom=True)
        if note:
            f = font(26, "Regular")
            d.text(((W - f.getlength(note)) / 2, 1700), note, font=f, fill=(220, 220, 220))
    img.save(out)
    return out


# ── title / CTA cards ────────────────────────────────────────────────────
def _cover(src: Path, size: tuple[int, int]) -> Image.Image:
    im = Image.open(src).convert("RGB")
    s = max(size[0] / im.width, size[1] / im.height)
    im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.LANCZOS)
    l, t = (im.width - size[0]) // 2, (im.height - size[1]) // 2
    return im.crop((l, t, l + size[0], t + size[1]))


def card(out: Path, th: Theme, *, headline: str, sub: str | None, hero: Path | None,
         badges: list[str], kind: str = "hook", tag: str | None = None) -> Path:
    """Title (hook) or closing (cta) card as a still image."""
    if th.layout == "frame" or hero is None or not hero.exists():
        img = Image.new("RGBA", (W, H), th.bg_rgb + (255,))
        d = ImageDraw.Draw(img)
        header(d, th, None, None, None, badges)
        if tag:
            pill(d, (60, 210), tag, size=30, fill=th.accent_rgb)
        yb = draw_rich(d, headline, y=290, size=118, max_w=W - 120, color=(255, 255, 255),
                       hl_color=th.accent_rgb, second_line_color=th.accent_rgb,
                       align="left", x=60)
        if sub:
            yb = draw_rich(d, sub, y=yb + 24, size=40, max_w=W - 120, color=(205, 205, 210),
                           hl_color=th.highlight_rgb, align="left", x=60, weight="Regular")
        if hero is not None and hero.exists():
            top = max(yb + 60, 820)
            bw = 900
            bottom = 1500 if kind == "cta" else 1780   # leave room for the CTA button
            bh = min(bottom - top, int(bw * 4 / 3))
            photo = _cover(hero, (bw, bh)).convert("RGBA")
            mask = Image.new("L", (bw, bh), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, bw, bh), radius=FRAME_RADIUS, fill=255)
            img.paste(photo, ((W - bw) // 2, top), mask)
            ImageDraw.Draw(img).rounded_rectangle(
                ((W - bw) // 2 - 3, top - 3, (W + bw) // 2 + 3, top + bh + 3),
                radius=FRAME_RADIUS + 3, outline=(48, 48, 54), width=4)
    else:
        bg = _cover(hero, (W, H)).filter(ImageFilter.GaussianBlur(6)).convert("RGBA")
        img = bg
        gradient(img, 0, H, 120, 225)
        d = ImageDraw.Draw(img)
        header(d, th, None, None, None, badges)
        y = 700 if kind == "hook" else 640
        if tag:
            f = font(34, "Bold")
            tw = f.getlength(tag) + 44
            pill(d, (int((W - tw) / 2), y - 110), tag, size=34, fill=th.accent_rgb)
        yb = draw_rich(d, headline, y=y, size=128, max_w=W - 120, color=(255, 255, 255),
                       hl_color=th.highlight_rgb, second_line_color=th.accent_rgb,
                       stroke=8, stroke_color=(0, 0, 0))
        if sub:
            draw_rich(d, sub, y=yb + 30, size=46, max_w=W - 160, color=(235, 235, 235),
                      hl_color=th.highlight_rgb, stroke=4, weight="Bold")
    if kind == "cta" and th.cta_button:
        d = ImageDraw.Draw(img)
        f = font(44, "Black")
        tw = int(f.getlength(th.cta_button)) + 80
        y = 1600 if th.layout == "frame" else 1560
        pill(d, ((W - tw) // 2, y), th.cta_button, size=44, weight="Black",
             fill=(0, 0, 0, 160), color=th.accent_rgb, outline=th.accent_rgb, pad=(40, 22))
    img.convert("RGB").save(out, quality=95)
    return out
