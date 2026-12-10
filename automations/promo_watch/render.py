"""Draw the Promo Watch pictures — every metric day by day ("ongoing", Raf 12/9).

    1. Cancel Rate            Rep x the last 7 days
    2. New Internet Churn     4 blocks (0-30 / 30 / 60 / 90 day) of Rep x day
    3. Wireless Churn         same

Each cell = rate + the counts behind it ("11.1%  4/36"), shaded with Tableau's
own Green / Yellow / Red for that rep and day. Newest day on the left, like
the Ongoing Cancel and churn boards in the metrics threads. A team row on top
of every block (counts summed, then divided). Cream title band, gold rule.
Python 3.9-safe; macOS + Windows fonts.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 2                                   # draw at 2x so it's sharp in Slack
PAD = 16
TITLE_H = 66
BAND_H = 26
HEAD_H = 26
TEAM_H = 32
ROW_H = 28
GAP = 14
FOOT_H = 34
REP_W = 220
DAY_W = 124

CREAM = (251, 246, 233)
GOLD = (201, 162, 39)
TEAM_BG = (243, 233, 198)
NAVY = (31, 42, 68)
NAVY_2 = (46, 59, 94)
WHITE = (255, 255, 255)
INK = (25, 25, 30)
GRAY = (110, 110, 120)
LINE = (222, 222, 228)
FILL = {"Green": (197, 224, 180), "Yellow": (255, 230, 153), "Red": (244, 200, 200)}

_FONTS = {
    False: ["/System/Library/Fonts/Supplemental/Arial.ttf", "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    True: ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}


def _font(size: int, bold: bool = False):
    for path in _FONTS[bold]:
        try:
            return ImageFont.truetype(path, size * S)
        except Exception:  # noqa: BLE001
            continue
    try:
        return ImageFont.load_default(size * S)
    except TypeError:
        return ImageFont.load_default()


def _n(v) -> str:
    return f"{int(round(v or 0)):,}"


def day_label(d: dt.date) -> str:
    return f"{d.strftime('%a')} {d.month}/{d.day}"


def _draw(title: str, subtitle: str, days: list, blocks: list, footer: str,
          out_path: Path) -> Path:
    """blocks = [{"band": str|None, "team": {date: cell}, "rows": [{"rep", "cells"}]}]"""
    f_title, f_sub = _font(22, True), _font(13)
    f_band, f_head = _font(12, True), _font(12, True)
    f_cell, f_cell_b, f_small = _font(13), _font(13, True), _font(11)

    # Few days (churn's first week) -> wider day columns, never an empty strip.
    n_days = max(len(days), 1)
    need = max(f_title.getlength(title) / S + 40, f_sub.getlength(subtitle) / S + 40,
               f_small.getlength(footer) / S + 8)
    day_w = max(DAY_W, (need - REP_W) / n_days)
    table_w = int(REP_W + day_w * n_days)
    W = PAD * 2 + table_w
    H = PAD + TITLE_H + FOOT_H + PAD
    for b in blocks:
        H += (BAND_H if b.get("band") else 0) + HEAD_H + TEAM_H + ROW_H * len(b["rows"]) + GAP

    img = Image.new("RGB", (W * S, H * S), WHITE)
    d = ImageDraw.Draw(img)

    def box(x0, y0, x1, y1, fill):
        d.rectangle([x0 * S, y0 * S, x1 * S - 1, y1 * S - 1], fill=fill)

    def text(x, y, s, font, fill=INK, anchor="lm"):
        d.text((x * S, y * S), s, font=font, fill=fill, anchor=anchor)

    x0, y = PAD, PAD
    box(x0, y, x0 + table_w, y + TITLE_H, CREAM)
    box(x0, y + TITLE_H - 4, x0 + table_w, y + TITLE_H, GOLD)
    text(x0 + 14, y + 24, title, f_title)
    text(x0 + 14, y + 48, subtitle, f_sub, GRAY)
    y += TITLE_H

    def cell(cx, cy, h, slot, bold, shade):
        if slot and shade and FILL.get(slot.get("color", "")):
            box(cx + 1, cy + 1, cx + day_w - 1, cy + h - 1, FILL[slot["color"]])
        if not slot or not slot.get("pct"):
            text(cx + day_w / 2, cy + h / 2, "—", f_cell, GRAY, "mm")
            return
        if slot.get("denom"):
            text(cx + 10, cy + h / 2, slot["pct"], f_cell_b if bold else f_cell)
            text(cx + day_w - 10, cy + h / 2, f"{_n(slot.get('num'))}/{_n(slot['denom'])}",
                 f_small, GRAY, "rm")
        else:
            text(cx + day_w / 2, cy + h / 2, slot["pct"], f_cell_b if bold else f_cell, INK, "mm")

    for b in blocks:
        top = y
        if b.get("band"):
            box(x0, y, x0 + table_w, y + BAND_H, NAVY)
            text(x0 + 12, y + BAND_H / 2, b["band"], f_band, WHITE)
            y += BAND_H
        box(x0, y, x0 + table_w, y + HEAD_H, NAVY_2)
        text(x0 + 12, y + HEAD_H / 2, "Rep", f_head, WHITE)
        for i, day in enumerate(days):
            text(x0 + REP_W + day_w * i + day_w / 2, y + HEAD_H / 2, day_label(day),
                 f_head, WHITE, "mm")
        y += HEAD_H
        body_top = y
        box(x0, y, x0 + table_w, y + TEAM_H, TEAM_BG)
        text(x0 + 12, y + TEAM_H / 2, f"Team ({len(b['rows'])} reps)", f_cell_b)
        for i, day in enumerate(days):
            cell(x0 + REP_W + day_w * i, y, TEAM_H, b["team"].get(day), True, False)
        box(x0, y + TEAM_H - 1, x0 + table_w, y + TEAM_H, LINE)
        y += TEAM_H
        for r in b["rows"]:
            text(x0 + 12, y + ROW_H / 2, r["rep"], f_cell)
            for i, day in enumerate(days):
                cell(x0 + REP_W + day_w * i, y, ROW_H, r["cells"].get(day), False, True)
            box(x0, y + ROW_H - 1, x0 + table_w, y + ROW_H, LINE)
            y += ROW_H
        for i in range(1, len(days)):                       # column rules
            cx = x0 + REP_W + day_w * i
            box(cx, body_top, cx + 1, y, LINE)
        box(x0 + REP_W - 1, top, x0 + REP_W + 1, y, GOLD)   # rule after the names
        y += GAP

    text(x0 + 2, y + 10, footer, f_small, GRAY)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def render_cancel(title: str, cancel: dict, today: dt.date, out_path: Path) -> Path:
    """cancel = history.ongoing_cancel()."""
    return _draw(
        f"{title}  ·  Cancel Rate",
        f"Ongoing, day by day  ·  {today.strftime('%A')} {today.month}/{today.day}",
        cancel["days"],
        [{"band": None, "team": cancel["team"], "rows": cancel["rows"]}],
        "Each day = canceled ÷ sold internet orders, running total over Tableau's 30-day window.  "
        "Colors are Tableau's.  — = no data.",
        out_path)


def render_churn(title: str, product: str, churn: dict, today: dt.date, out_path: Path) -> Path:
    """churn = history.ongoing_churn(); product = 'New Internet' / 'Wireless'."""
    first = churn.get("first_day")
    since = f"  ·  tracked since {first.month}/{first.day}" if first else ""
    blocks = [{"band": f"{p} DAY CHURN", "team": churn["periods"][p]["team"],
               "rows": churn["periods"][p]["rows"]} for p in ("0-30", "30", "60", "90")]
    return _draw(
        f"{title}  ·  {product} Churn",
        f"Ongoing, day by day{since}  ·  {today.strftime('%A')} {today.month}/{today.day}",
        churn["days"], blocks,
        "Churn = disconnects ÷ activations, as Tableau showed it that morning.  "
        "Colors are Tableau's.  — = no data.",
        out_path)
