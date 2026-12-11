"""The DM's picture: an Excel-style column chart of the last 7 days (Megan
2026-12-11: "I want like an excel chart posted ... the post should show the
last 7 days of numbers").

Bars = each day's 2nd round show-up %, with "4 of 5" under the date. Dashed
lines = the goal (80%) and where she was before the script (61%). The navy line
= the running % since the start date. Drawn with Pillow only (no matplotlib on
the Lucys), fonts found on Mac or Windows.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFont

W, H = 1500, 880
PLOT = (130, 175, 1440, 670)                 # left, top, right, bottom of the 0-100% area
GREEN, ORANGE, RED = "#63BE7B", "#F6B26B", "#E06666"
NAVY, GREY, INK, GRID = "#1F3A5F", "#8A8A8A", "#1D1C1D", "#D9D9D9"

_FONTS = {
    False: ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
            "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    True: ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
           "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}


def font(size: int, bold: bool = False):
    for p in _FONTS[bold]:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _y(p: float) -> float:
    top, bottom = PLOT[1], PLOT[3]
    return bottom - (bottom - top) * max(0.0, min(1.0, p))


def _center_text(d: ImageDraw.ImageDraw, x: float, y: float, text: str, f, fill=INK):
    w = d.textlength(text, font=f)
    d.text((x - w / 2, y), text, font=f, fill=fill)


def _dashed(d: ImageDraw.ImageDraw, y: float, color: str, width: int = 3, dash: int = 14, gap: int = 9):
    x = PLOT[0]
    while x < PLOT[2]:
        d.line([(x, y), (min(x + dash, PLOT[2]), y)], fill=color, width=width)
        x += dash + gap


def bar_color(p: float, goal: Optional[float], before: Optional[float]) -> str:
    """Green at/over the goal, orange between before-the-script and the goal,
    red under where she was before. Compared as shown (whole %)."""
    v = round(p * 100)
    if goal is not None and v >= round(goal * 100):
        return GREEN
    if before is not None and v < round(before * 100):
        return RED
    return ORANGE


def day_label(d: dt.date) -> str:
    return f"{d:%a} {d.month}/{d.day}"


def render(rows: List[dict], *, name: str, start: dt.date, goal: Optional[float],
           before: Optional[float], path: Path) -> Optional[Path]:
    """rows = history() rows (oldest first). Uses the last 7 that have a
    marked 2nd round. Returns the PNG path, or None when there is nothing to
    draw (never a blank chart)."""
    days = [r for r in rows if r.get("marked")][-7:]
    if not days:
        return None
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    d.text((PLOT[0], 28), f"{name} · 2nd Round Show-Up", font=font(40, True), fill=INK)
    d.text((PLOT[0], 82), f"Last {len(days)} days with 2nd rounds · new 1st round script since "
                          f"{day_label(start)}", font=font(24), fill=GREY)

    for k in range(0, 101, 20):                          # gridlines + y labels
        y = _y(k / 100)
        d.line([(PLOT[0], y), (PLOT[2], y)], fill=GRID, width=1)
        t = f"{k}%"
        d.text((PLOT[0] - 18 - d.textlength(t, font=font(22)), y - 12), t, font=font(22), fill=GREY)

    slot = (PLOT[2] - PLOT[0]) / len(days)
    bar_w = min(150, slot * 0.55)
    centers = []
    for i, r in enumerate(days):
        cx = PLOT[0] + slot * (i + 0.5)
        centers.append(cx)
        top = _y(r["pct"])
        d.rectangle([cx - bar_w / 2, top, cx + bar_w / 2, PLOT[3]],
                    fill=bar_color(r["pct"], goal, before))
        _center_text(d, cx, PLOT[3] + 14, day_label(r["day"]), font(24, True))
        _center_text(d, cx, PLOT[3] + 46, f"{r['showed']} of {r['marked']}", font(22), GREY)
    d.line([(PLOT[0], PLOT[3]), (PLOT[2], PLOT[3])], fill=INK, width=2)

    if goal is not None:
        _dashed(d, _y(goal), "#2E7D32")
    if before is not None:
        _dashed(d, _y(before), GREY)

    pts = [(cx, _y(r["since"])) for cx, r in zip(centers, days) if r.get("since") is not None]
    if len(pts) > 1:
        d.line(pts, fill=NAVY, width=5, joint="curve")
    for x, y in pts:
        d.ellipse([x - 8, y - 8, x + 8, y + 8], fill=NAVY, outline="white", width=2)

    # Day % labels last, so they sit on top. Where the running line's dot would
    # cover the label, the label moves inside the bar (or above the dot).
    since_y = {i: _y(r["since"]) for i, r in enumerate(days) if r.get("since") is not None}
    for i, (cx, r) in enumerate(zip(centers, days)):
        top, label, ly_ = _y(r["pct"]), f"{round(r['pct'] * 100)}%", None
        ly_ = top - 40
        py = since_y.get(i)
        if py is not None and py + 12 > ly_ - 2 and py - 12 < ly_ + 32:
            if PLOT[3] - top > 70:
                _center_text(d, cx, top + 12, label, font(28, True))
                continue
            ly_ = py - 52
        _center_text(d, cx, ly_, label, font(28, True))

    # legend
    lx, ly = PLOT[0], H - 95
    g = round(goal * 100) if goal is not None else None
    bf = round(before * 100) if before is not None else None
    items = []
    if g is not None:
        items.append(("box", GREEN, f"Day {g}%+"))
    if g is not None and bf is not None:
        items.append(("box", ORANGE, f"Day {bf}\u2013{g - 1}%"))
    if bf is not None:
        items.append(("box", RED, f"Day under {bf}%"))
    items.append(("line", NAVY, f"Since {start.month}/{start.day}: "
                                f"{round(days[-1]['since'] * 100) if days[-1].get('since') is not None else '-'}%"))
    if goal is not None:
        items.append(("dash", "#2E7D32", f"Goal {round(goal * 100)}%"))
    if before is not None:
        items.append(("dash", GREY, f"Before {round(before * 100)}%"))
    f = font(22)
    for kind, color, label in items:
        if kind == "box":
            d.rectangle([lx, ly + 4, lx + 22, ly + 26], fill=color)
        elif kind == "line":
            d.line([(lx, ly + 15), (lx + 34, ly + 15)], fill=color, width=5)
            d.ellipse([lx + 11, ly + 8, lx + 25, ly + 22], fill=color)
        else:
            d.line([(lx, ly + 15), (lx + 12, ly + 15)], fill=color, width=3)
            d.line([(lx + 20, ly + 15), (lx + 34, ly + 15)], fill=color, width=3)
        lx += 44
        d.text((lx, ly + 2), label, font=f, fill=INK)
        lx += d.textlength(label, font=f) + 36

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path
