"""Draw the Promo Watch picture: one row per rep, a team row on top.

    Rep | CANCEL RATE (last 30 days) | NEW INTERNET CHURN: 0-30, 30, 60, 90
        | WIRELESS CHURN: 0-30, 30, 60, 90

Each cell = rate + the counts behind it ("11.1%  4/36"), shaded with Tableau's
own Green / Yellow / Red for that rep. Cream title band with a gold rule.
Python 3.9-safe; macOS + Windows fonts.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 2                                   # draw at 2x so it's sharp in Slack
PAD = 16
TITLE_H = 66
GROUP_H = 26
HEAD_H = 26
TEAM_H = 34
ROW_H = 30
FOOT_H = 46
REP_W = 220
CANCEL_W = 140
CHURN_W = 112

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


def render(board: dict, out_path: Path, today: dt.date) -> Path:
    periods = ("0-30", "30", "60", "90")
    groups = (("churn", "NEW INTERNET CHURN"), ("wl", "WIRELESS CHURN"))
    cols = [("rep", REP_W), ("cancel", CANCEL_W)] + \
           [(f"{g}:{p}", CHURN_W) for g, _ in groups for p in periods]
    table_w = sum(w for _, w in cols)
    rows = board["rows"]
    W = PAD * 2 + table_w
    foot_h = FOOT_H if board.get("missing") else FOOT_H - 18
    H = PAD + TITLE_H + GROUP_H + HEAD_H + TEAM_H + ROW_H * len(rows) + foot_h + PAD

    img = Image.new("RGB", (W * S, H * S), WHITE)
    d = ImageDraw.Draw(img)

    def box(x0, y0, x1, y1, fill):
        d.rectangle([x0 * S, y0 * S, x1 * S - 1, y1 * S - 1], fill=fill)

    def text(x, y, s, font, fill=INK, anchor="lm"):
        d.text((x * S, y * S), s, font=font, fill=fill, anchor=anchor)

    f_title, f_sub = _font(22, True), _font(13)
    f_group, f_head = _font(11, True), _font(12, True)
    f_cell, f_cell_b, f_small = _font(13), _font(13, True), _font(11)

    # Title band.
    x0, y = PAD, PAD
    box(x0, y, x0 + table_w, y + TITLE_H, CREAM)
    box(x0, y + TITLE_H - 4, x0 + table_w, y + TITLE_H, GOLD)
    text(x0 + 14, y + 24, board["title"], f_title)
    text(x0 + 14, y + 48, f"Churn & Cancel Rate  ·  {today.strftime('%A')} {today.month}/{today.day}",
         f_sub, GRAY)
    y += TITLE_H

    # Group header: CANCEL RATE over its column, each churn kind over its 4 periods.
    box(x0, y, x0 + table_w, y + GROUP_H, NAVY)
    cx = x0 + REP_W
    text(cx + CANCEL_W / 2, y + GROUP_H / 2, "CANCEL RATE", f_group, WHITE, "mm")
    cx += CANCEL_W
    group_x = [x0 + REP_W, cx]               # where each group starts (gold rules)
    for _, label in groups:
        text(cx + CHURN_W * 2, y + GROUP_H / 2, label, f_group, WHITE, "mm")
        cx += CHURN_W * len(periods)
        group_x.append(cx)
    group_x.pop()
    y += GROUP_H

    # Column header.
    box(x0, y, x0 + table_w, y + HEAD_H, NAVY_2)
    labels = {"rep": "Rep", "cancel": "Last 30 Days"}
    cx = x0
    for key, w in cols:
        if key == "rep":
            text(cx + 12, y + HEAD_H / 2, labels[key], f_head, WHITE)
        else:
            label = labels.get(key) or f"{key.split(':')[1]} Day"
            text(cx + w / 2, y + HEAD_H / 2, label, f_head, WHITE, "mm")
        cx += w
    y += HEAD_H

    def cell(cx, cy, w, h, slot, bold, shade):
        if slot and shade and FILL.get(slot.get("color", "")):
            box(cx + 1, cy + 1, cx + w - 1, cy + h - 1, FILL[slot["color"]])
        if not slot or not slot.get("pct"):
            text(cx + w / 2, cy + h / 2, "—", f_cell, GRAY, "mm")
            return
        pct = slot["pct"]
        if slot.get("denom"):
            text(cx + 10, cy + h / 2, pct, f_cell_b if bold else f_cell)
            text(cx + w - 10, cy + h / 2, f"{_n(slot.get('num'))}/{_n(slot['denom'])}",
                 f_small, GRAY, "rm")
        else:
            text(cx + w / 2, cy + h / 2, pct, f_cell_b if bold else f_cell, INK, "mm")

    def draw_row(r, h, bold, bg, shade):
        nonlocal y
        if bg:
            box(x0, y, x0 + table_w, y + h, bg)
        text(x0 + 12, y + h / 2, r["rep"], f_cell_b if bold else f_cell)
        cx = x0 + REP_W
        cell(cx, y, CANCEL_W, h, r["cancel"], bold, shade)
        cx += CANCEL_W
        for g, _ in groups:
            for p in periods:
                cell(cx, y, CHURN_W, h, r[g].get(p), bold, shade)
                cx += CHURN_W
        box(x0, y + h - 1, x0 + table_w, y + h, LINE)
        y += h

    draw_row(board["team"], TEAM_H, True, TEAM_BG, False)
    for r in rows:
        draw_row(r, ROW_H, False, None, True)

    # Column rules (light), after the fills so they stay visible.
    cx = x0
    for _, w in cols[:-1]:
        cx += w
        top = PAD + TITLE_H + GROUP_H + HEAD_H
        box(cx, top, cx + 1, y, LINE)
    for gx in group_x:                       # gold rule between the three groups
        box(gx - 1, PAD + TITLE_H, gx + 1, y, GOLD)

    # Footer.
    y += 10
    text(x0 + 2, y + 8, "Cancel = canceled ÷ sold internet orders (last 30 days).  "
         "Churn = disconnects ÷ activations.  Colors are Tableau's.  — = no data yet.",
         f_small, GRAY)
    if board.get("missing"):
        text(x0 + 2, y + 26, "Not in Tableau today: " + ", ".join(board["missing"]),
             f_small, GRAY)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path
