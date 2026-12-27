"""The 1st-round interviewers' weekly report of one office, as ONE picture.

Raf, #lucy-projects 2026-12-27, about his Vincent / Rashad DM: "When Lucy sends
me the daily focus report can we also have her send me the interviewers report
please?" -- the purple / orange / blue / wine boxes the interviewers screenshot
from Camila's web every evening ("EOD ... 1ST ROUNDS").

SOURCE: "ARS Interview Tracker - data" -> tab 'Interviews' (one row per
interview, typed by the interviewers during the day), rows of that office.
THE RULES are the web's own (ars_interview_tracker_web/src/app.js, SPECS):
  Qualified, Answered / Booked   by Date 1st Rd,  Mon-Fri, total Mon-Sat
  2nd Round Showed               by Date 2nd Rd,  Mon-Sat, total Mon-Sat
  Offered | BOB                  by Date 2nd Rd,  Mon-Fri, total Mon-Fri
always listed under the 1ST-round interviewer. If a rule changes on the web,
change it here too.

READ-ONLY.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from automations.shared import ars_web_rows as W

GOAL = {"ok": 50, "mid": None}               # the web's default Retention Goal
Q60 = {"ok": 60, "mid": None}
A85 = {"ok": 85, "mid": 80}

# count key -> (column of the tab, value)
_F, _H, _I = W.QUALIFY, W.ANSWER, W.BOOKED
_K, _L, _M = W.SHOWED, "Offered Position", "BOB"

# column = (label, count key)  or  (label, [top], [bottom], rule or None)
SPECS = (
    {"key": "qualified", "title": "QUALIFIED RETENTION", "by": W.DATE,
     "days": 5, "total_days": 6,
     "pal": ("#20124D", "#B580FF", "#9900FF", "#FFFFFF", "#674EA7", "#FFFFFF"),
     "count": {"Q": (_F, "qualify"), "Di": (_F, "disqualify"),
               "De": (_F, "disqualify - declined")},
     "cols": (("Q", "Q"), ("Di", "Di"), ("De", "De"),
              ("QR", ["Q"], ["Q", "Di", "De"], Q60),
              ("DiR", ["Di"], ["Q", "Di", "De"], None),
              ("DR", ["De"], ["Q", "Di", "De"], None)),
     "total": (("Qualified", "Q"), ("Disqualified", "Di"), ("Declined", "De"),
               ("Qualified Retention", ["Q"], ["Q", "Di", "De"], Q60),
               ("Disqualified Retention", ["Di"], ["Q", "Di", "De"], None),
               ("Declined Retention", ["De"], ["Q", "Di", "De"], None))},
    {"key": "answered", "title": "ANSWERED / BOOKED RETENTION", "by": W.DATE,
     "days": 5, "total_days": 6,
     "pal": ("#783F04", "#FF9900", "#FF9900", "#1A0F00", "#F6B26B", "#1A0F00"),
     "count": {"Q": (_F, "qualify"), "A": (_H, "answered"),
               "B": (_I, "booked"), "NC": (_H, "not contacted")},
     "cols": (("Q", "Q"), ("A", "A"), ("B", "B"), ("NC", "NC"),
              ("AR", ["A"], ["Q"], A85), ("BR", ["B"], ["Q"], A85),
              ("NCR", ["NC"], ["Q"], None)),
     "total": (("Qualified", "Q"), ("Answered", "A"), ("Booked", "B"),
               ("Not Contacted", "NC"),
               ("Answered Retention", ["A"], ["Q"], A85),
               ("Booked Retention", ["B"], ["Q"], A85),
               ("Not Contacted Retention", ["NC"], ["Q"], None))},
    {"key": "showed", "title": "2ND ROUND SHOWED RETENTION", "by": W.DATE2,
     "days": 6, "total_days": 6,
     "pal": ("#073763", "#00FFFF", "#00FFFF", "#04202F", "#3D85C6", "#FFFFFF"),
     "count": {"B": (_I, "booked"), "S": (_K, "showed"), "NS": (_K, "no show"),
               "RR": (_K, "reschedule requested"), "C": (_K, "cancelled")},
     "cols": (("B", "B"), ("S", "S"), ("NS", "NS"), ("RR", "RR"), ("C", "C"),
              ("R", ["S"], ["B"], GOAL)),
     "total": (("2nd Rd Booked", "B"), ("2nd Rd Showed", "S"),
               ("2nd Showed Retention", ["S"], ["B"], GOAL))},
    {"key": "offered", "title": "OFFERED POSITION | BOB RETENTION", "by": W.DATE2,
     "days": 5, "total_days": 5,
     "pal": ("#4C1130", "#D5A6BD", "#A64D79", "#FFFFFF", "#741B47", "#FFFFFF"),
     "count": {"S": (_K, "showed"), "YES": (_L, "yes"), "NO": (_L, "no"),
               "NA": (_M, "no answer"), "D": (_M, "declined"), "BOB": (_M, "bob")},
     "cols": (("S", "S"), ("YES", "YES"), ("NO", "NO"), ("NA", "NA"), ("D", "D"),
              ("BOB", "BOB"), ("OPR", ["YES"], ["S"], GOAL),
              ("BOBR", ["BOB"], ["YES"], GOAL)),
     "total": (("2nd R Showed", "S"), ("Offered Position", "YES"), ("BOB", "BOB"),
               ("Offered Position Retention", ["YES"], ["S"], GOAL),
               ("BOB Retention", ["BOB"], ["YES"], GOAL))},
)

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


# ------------------------------------------------------------- the numbers
def _low(s) -> str:
    return str(s or "").strip().lower()


def monday_of(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def office_rows(owner: str, web=None, offices=None) -> List[Dict[str, str]]:
    """That owner's rows on the web. Raises when the web has no such office."""
    web = W.read_web() if web is None else web
    offices = W.office_names() if offices is None else offices
    slugs = set(W.slugs_for(owner, offices))
    if not slugs:
        raise RuntimeError("%s is not an office on the interviewers' web" % owner)
    return [r for r in web if r.get("office", "").strip() in slugs]


def box(spec: dict, rows: Iterable[dict], monday: dt.date) -> List[Tuple[str, list, dict]]:
    """[(interviewer, [counts per shown day], counts of the week total)], most
    interviews first, TOTALS last. Empty when nobody has a row that week."""
    week = [monday + dt.timedelta(days=i) for i in range(6)]
    by: Dict[str, Dict[dt.date, Dict[str, int]]] = {}
    size: Dict[str, int] = {}
    for r in rows:
        d, who = W.parse_date(r.get(spec["by"])), " ".join(r.get(W.WHO, "").split())
        if d not in week or not who:
            continue
        size[who] = size.get(who, 0) + 1
        cell = by.setdefault(who, {}).setdefault(d, {})
        for k, (col, value) in spec["count"].items():
            if _low(r.get(col)) == value:
                cell[k] = cell.get(k, 0) + 1

    def add(cells) -> Dict[str, int]:
        cells = list(cells)
        return {k: sum(c.get(k, 0) for c in cells) for k in spec["count"]}

    out = []
    for who in sorted(size, key=lambda n: (-size[n], n)):
        days = [add([by[who].get(d, {})]) for d in week]
        out.append((who, days[:spec["days"]], add(days[:spec["total_days"]])))
    if out:
        out.append(("TOTALS", [add(r[1][i] for r in out) for i in range(spec["days"])],
                    add(r[2] for r in out)))
    return out


def cell(col: tuple, counts: Dict[str, int]) -> Tuple[str, str]:
    """(text, 'ok' | 'mid' | 'bad' | 'zero' | '')"""
    if len(col) == 2:
        n = counts.get(col[1], 0)
        return str(n), "" if n else "zero"
    _, top, bottom, rule = col
    den = sum(counts.get(k, 0) for k in bottom)
    if not den:
        return "0%", "zero"
    p = int(100.0 * sum(counts.get(k, 0) for k in top) / den + 0.5)
    if rule is None:
        return "%d%%" % p, ""
    if p >= rule["ok"]:
        return "%d%%" % p, "ok"
    return "%d%%" % p, "mid" if rule["mid"] is not None and p >= rule["mid"] else "bad"


def entered_on(rows: Iterable[dict], day: dt.date) -> int:
    """1st rounds typed in for that day (0 = the interviewers have not yet)."""
    return sum(W.parse_date(r.get(W.DATE)) == day for r in rows)


# ------------------------------------------------------------- the picture
_FONTS = {
    False: ("/System/Library/Fonts/Supplemental/Arial.ttf", "C:/Windows/Fonts/arial.ttf"),
    True: ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"),
}
TINT = {"ok": ("#DFF3E7", "#17804A"), "bad": ("#FBE3E4", "#B4232C"),
        "mid": ("#E5E7EB", "#4B5563")}
NAME_W, COL_W, TOT_W, ROW, SUB, GAP = 380, 74, 150, 50, 96, 34


def _font(size: int, bold: bool = False):
    from PIL import ImageFont
    for p in _FONTS[bold]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def _width(spec: dict) -> int:
    return NAME_W + spec["days"] * len(spec["cols"]) * COL_W + len(spec["total"]) * TOT_W


def _tint(color: str, share: float) -> tuple:
    rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    return tuple(int(255 - (255 - c) * share) for c in rgb)


def render(owner: str, rows: List[dict], day: dt.date, out: Path) -> Optional[Path]:
    """The four boxes one under the other. None when the week is empty."""
    from PIL import Image, ImageDraw
    monday = monday_of(day)
    boxes = [(s, box(s, rows, monday)) for s in SPECS]
    boxes = [(s, b) for s, b in boxes if b]
    if not boxes:
        return None
    width = max(_width(s) for s, _ in boxes)
    top = 78
    height = top + sum(ROW * (2 + len(b)) + SUB + GAP for _, b in boxes) - GAP
    img = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(img)
    f, fb, small = _font(27), _font(27, True), _font(21, True)
    d.text((14, top / 2), "%s \u2014 Interviewers Report" % owner,
           font=_font(38, True), fill="#111111", anchor="lm")
    d.text((width - 14, top / 2), "Week %d/%d \u2013 %d/%d" % (
        monday.month, monday.day, (monday + dt.timedelta(days=5)).month,
        (monday + dt.timedelta(days=5)).day),
           font=_font(32), fill="#444444", anchor="rm")
    y = top
    for spec, body in boxes:
        hd, hdt, dy, dyt, sb, sbt = spec["pal"]
        w, day_w = _width(spec), len(spec["cols"]) * COL_W
        tot_x, y0 = NAME_W + spec["days"] * day_w, y
        d.rectangle([0, y, w, y + ROW], fill=hd)
        d.text((14, y + ROW / 2), spec["title"], font=_font(29, True), fill=hdt, anchor="lm")
        y += ROW
        d.rectangle([0, y, w, y + ROW], fill=dy)
        for i in range(spec["days"]):
            x, that = NAME_W + i * day_w, monday + dt.timedelta(days=i)
            d.text((x + day_w / 2, y + ROW / 2), "%s %d/%d" % (
                DAY_NAMES[i], that.month, that.day), font=fb, fill=dyt, anchor="mm")
        d.text((tot_x + (w - tot_x) / 2, y + ROW / 2), "TOTAL for the WEEK",
               font=fb, fill=dyt, anchor="mm")
        y += ROW
        d.rectangle([0, y, w, y + SUB], fill=sb)
        d.text((14, y + SUB / 2), "Interviewer", font=fb, fill=sbt, anchor="lm")
        for i in range(spec["days"]):
            for j, col in enumerate(spec["cols"]):
                d.text((NAME_W + i * day_w + (j + .5) * COL_W, y + SUB / 2), col[0],
                       font=small, fill=sbt, anchor="mm")
        for j, col in enumerate(spec["total"]):
            words = col[0].split()
            for n, word in enumerate(words):
                d.text((tot_x + (j + .5) * TOT_W,
                        y + SUB / 2 + (n - (len(words) - 1) / 2) * 25),
                       word, font=small, fill=sbt, anchor="mm")
        y += SUB
        for who, days, total in body:
            last = who == "TOTALS"
            d.rectangle([0, y, w, y + ROW], fill=_tint(sb, .22) if last else "white")
            name, nf = who, fb if last else f
            while d.textlength(name, font=nf) > NAME_W - 24:
                name = name[:-2] + "\u2026"
            d.text((14, y + ROW / 2), name, font=nf, fill="#111111", anchor="lm")
            cells = [(NAME_W + i * day_w + j * COL_W, COL_W, c, counts)
                     for i, counts in enumerate(days) for j, c in enumerate(spec["cols"])]
            cells += [(tot_x + j * TOT_W, TOT_W, c, total)
                      for j, c in enumerate(spec["total"])]
            for x, cw, col, counts in cells:
                text, kind = cell(col, counts)
                bg, fg = TINT.get(kind, (None, "#A3A3A3" if kind == "zero" else "#111111"))
                if bg:
                    d.rectangle([x + 1, y + 1, x + cw - 1, y + ROW - 1], fill=bg)
                d.text((x + cw / 2, y + ROW / 2), text, anchor="mm", fill=fg,
                       font=fb if last or bg else f)
            d.line([0, y, w, y], fill="#D9D9D9", width=1)
            y += ROW
        for x in [NAME_W + i * day_w for i in range(spec["days"])] + [tot_x]:
            d.line([x, y0 + ROW, x, y], fill=sb, width=3)
        d.rectangle([0, y0, w - 1, y], outline=hd, width=2)
        y += GAP
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def report(owner: str, day: dt.date, out: Path) -> Tuple[str, Optional[Path]]:
    """(caption, picture). The picture is None on a week with no interviews."""
    rows = office_rows(owner)
    text = "*%s* \u2014 Interviewers Report" % owner
    image = render(owner, rows, day, out)
    if image is None:
        return text + ": no interviews this week", None
    if day.weekday() < 5 and not entered_on(rows, day):
        text += " (no 1st rounds entered for %s %d/%d)" % (
            day.strftime("%A"), day.month, day.day)
    return text, image
