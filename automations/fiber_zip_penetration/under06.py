"""Once a day: how many of Raf's zips are still under 0.6%, and which ones.

WHY (Raf Loom 2026-12-13, "Daily Updates to Reduce Under 0.6% Zip Codes"): on
January 1 AT&T takes back the leads of every zip under 0.6% penetration. Raf
wants one Slack message a day, to him and Tiffani:
  - the zip codes still under 0.6%, as a plain list ("no other data");
  - the running count (34, 33, 32 ...), day by day.
Eve 2026-12-13, after two samples: ONE picture with both. A row per zip that was
under 0.6% on any of the last 7 days, a column per day (newest on the left), red
= under that day, yellow = 0.66-0.69% (close), green = 0.70% or more, and the
count of each day (reds only) on top. Zips that are yellow today are listed too,
so Raf sees them before they fall. A zip that got out stays until 7 days out.

Source: his own 'Zip Code Tracker' tab (tracker.py), which the 4am fill writes
from Tableau (ATT Tracker 2.1 D2D > Fiber Lead Performance > by zip, SCI Level).
Every day since 11/30 is on that tab, so the running record is just read back
-- nothing extra is stored and nothing is written to the Sheet. "Under" is
judged on the 2 decimals the tab shows: 0.65% counts, 0.66% doesn't.
The limit was 0.6% until Raf moved it to 0.66% on 2026-12-18 (LIMIT below).

When: the watcher that already ticks every 30 min from 6am on Lucy 1
(deploy/fiber_zip_catchup.sh -> run.py --catch-up) sends it on its first tick
once today's numbers are on the tab, so nobody's phone rings at 4am. Tableau
behind (feed.py) -> it waits for the refresh; still behind at noon -> it goes
out anyway and says through which day the sales are.

  python -m automations.fiber_zip_penetration.run --preview-under06 print
  python -m automations.fiber_zip_penetration.run --preview-under06 U088E2KJEV8

Python 3.9-safe. Never raises into the run.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from automations.fiber_zip_penetration import core, feed, tracker

# Raf 2026-12-18: "the number we gotta be at is 0.66%" (it was 0.6%). Every day
# on the picture and the box is counted against this, the old days too.
LIMIT = 0.0066
LIMIT_TEXT = "%.2f%%" % (LIMIT * 100)
# 0.66-0.69% = out, but not safe (Eve 2026-12-13; from 0.60 back then). Over
# the first 14 days on the
# tracker every zip that fell under from one day to the next came from 0.60-0.62,
# and 75034 went 0.68 -> under in less than a week; from 0.70 up only 75002 did.
SAFE = 0.007
OWNER = "Rafael Hidalgo"
TIFFANI = "U0B9924FHCL"   # tiffanibrown8 -- resources/owner-slack-ids.md
NOTIFY_USERS = [feed.RAF, TIFFANI]   # not Eve -- her call, 2026-12-13
# Raf picked this version (with the yellow) on 2026-12-13.
ENABLED = True
PICTURE_DAYS = 7          # Eve 2026-12-13; the Line Up box keeps them all
GIVE_UP_HOUR = 12         # Central: stop waiting for a late Tableau

OUT_DIR = feed.REPO_ROOT / "output" / "fiber_zip_penetration"
STATE_PATH = OUT_DIR / "under06_state.json"

Day = Tuple[dt.date, List[str]]


def days_under(values: List[List[str]]) -> List[Day]:
    """[(day, [zips under LIMIT, lowest first])], oldest day first. A day with
    no percentages at all (a fill that died half way) is left out, not a 0."""
    lay = tracker.layout(values)
    if not lay or lay["header_row"] < 1:
        return []
    out: Dict[dt.date, List[str]] = {}
    dates = values[lay["header_row"] - 1]
    for c in lay["groups"]:
        day = tracker.parse_date(dates[c] if c < len(dates) else "")
        if day is None or day in out:
            continue
        pcts = []
        for z, r in lay["zips"].items():
            p = core._num(values[r][c] if c < len(values[r]) else "")
            if p is not None:
                pcts.append((p, r, z))
        if pcts:
            out[day] = [z for p, _, z in sorted(pcts) if p < LIMIT]
    return sorted(out.items())


def message(zips: List[str], through: Optional[dt.date] = None) -> str:
    late = ("\n_Tableau is behind today: sales through %s._" % feed._day(through)
            if through else "")
    return "*Zip codes under %s: %d*%s" % (LIMIT_TEXT, len(zips), late)


def week(values: List[List[str]], n: int = PICTURE_DAYS, record: bool = False
         ) -> Optional[dict]:
    """{'days': [(day, count)] newest first, 'rows': [(city, zip, [(pct, under)
    per day])]}: still under today first (lowest on top), then the close and the
    ones that got out. record=True (the Line Up box): a zip stays listed if it
    was under OR close on any of the days, so nobody drops off the record."""
    days = list(reversed(days_under(values)))[:n]
    if not days:
        return None
    lay = tracker.layout(values)
    dates = values[lay["header_row"] - 1]
    col: Dict[dt.date, int] = {}
    for c in lay["groups"]:
        day = tracker.parse_date(dates[c] if c < len(dates) else "")
        if day is not None:
            col.setdefault(day, c)

    def pct(z: str, day: dt.date) -> Optional[float]:
        row = values[lay["zips"][z]]
        return core._num(row[col[day]] if col[day] < len(row) else "")

    today, now = days[0][0], set(days[0][1])
    look = [d for d, _ in days] if record else [today]
    close = {z for z in lay["zips"] if any(LIMIT <= (pct(z, d) or 0) < SAFE for d in look)}
    zips = sorted({z for _, zs in days for z in zs} | close,
                  key=lambda z: (z not in now, pct(z, today) or 0, z))
    return {"days": [(d, len(zs)) for d, zs in days],
            "rows": [(str(values[lay["zips"][z]][0]).strip(), z,
                      [(pct(z, d), z in zs) for d, zs in days]) for z in zips]}


# The Focus Report's Due Diligence box (Eve 2026-12-13: "el formato que tiene
# el due diligence en los focus reports, solo que los dias nuevos a la
# izquierda"): label on the left, dates on top, Arial bold. No band over the
# dates (Eve took it off).
HEAD, COUNT, RED, GREEN = "#a2c4c9", "#d0e0e3", "#f2b3b3", "#bfe0b0"
YELLOW = "#ffe48f"
_ARIAL = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
          "C:/Windows/Fonts/arialbd.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def _font(size: int):
    from PIL import ImageFont
    for f in _ARIAL:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _cell(d, x, y, w, h, fill, text, size) -> None:
    d.rectangle([x, y, x + w, y + h], fill=fill, outline="#000000", width=2)
    d.multiline_text((x + w / 2, y + h / 2), text, font=_font(size), fill="#000000",
                     anchor="mm", align="center")


def color(p: Optional[float], under: bool) -> str:
    if p is None:
        return "#FFFFFF"      # no number that day (not in Tableau): neither in nor out
    if under:
        return RED
    return YELLOW if p < SAFE else GREEN


def render(wk: dict, path: Path) -> Path:
    from PIL import Image, ImageDraw
    days, rows = wk["days"], wk["rows"]
    pad, cw, zw, dw, hh, nh, rh = 20, 250, 120, 124, 56, 60, 40
    x0 = pad + cw + zw
    img = Image.new("RGB", (x0 + dw * len(days) + pad,
                            pad * 2 + hh + nh + rh * len(rows)), "#FFFFFF")
    d = ImageDraw.Draw(img)
    _cell(d, pad, pad, cw, hh, HEAD, "City, State", 24)
    _cell(d, pad + cw, pad, zw, hh, HEAD, "Zip Code", 22)
    _cell(d, pad, pad + hh, cw + zw, nh, COUNT, "Zip Codes under " + LIMIT_TEXT, 26)
    for i, (day, n) in enumerate(days):
        _cell(d, x0 + i * dw, pad, dw, hh, HEAD, feed._day(day), 22)
        _cell(d, x0 + i * dw, pad + hh, dw, nh, COUNT, str(n), 34)
    for k, (city, z, cells) in enumerate(rows):
        y = pad + hh + nh + k * rh
        _cell(d, pad, y, cw, rh, "#FFFFFF", city, 21)
        _cell(d, pad + cw, y, zw, rh, "#FFFFFF", z, 21)
        for i, (p, under) in enumerate(cells):
            _cell(d, x0 + i * dw, y, dw, rh, color(p, under),
                  "" if p is None else "%.2f%%" % (p * 100), 21)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def read_sheet() -> List[List[str]]:
    from automations.fiber_zip_penetration import config
    from automations.recruiting_report.fill import open_by_key
    o = next(t for t in config.TRACKERS if t["owner"] == OWNER)
    return open_by_key(o["sheet"]).worksheet(o["tab"]).get_all_values()


def _send(users: List[str], text: str, png: Path) -> bool:
    from automations.icd_alerts.post import assert_posting_as_lucy
    from automations.shared import slack_metrics_post as smp
    assert_posting_as_lucy(log=print)
    client = smp._client()
    ch = client.conversations_open(users=",".join(users))["channel"]["id"]
    client.files_upload_v2(channel=ch, file=str(png), filename=png.name,
                           title="Zip codes under " + LIMIT_TEXT, initial_comment=text)
    return True


def tick(now: dt.datetime, *, dry_run: bool = False,
         read: Optional[Callable[[], List[List[str]]]] = None,
         send: Optional[Callable[[List[str], str, Path], bool]] = None,
         path: Path = STATE_PATH, feed_path: Path = feed.STATE_PATH, log=print) -> str:
    """One watcher pass. Returns 'off' / 'sent' / 'already' / 'waiting' /
    'not filled' / 'would send' / 'failed'."""
    if not ENABLED and not dry_run:
        return "off"
    today = now.date()
    try:
        if feed.load(today, path).get("sent"):
            return "already"
        through = None
        if feed.waiting(today, feed_path):
            if now.hour < GIVE_UP_HOUR:
                return "waiting"
            newest = feed.load(today, feed_path).get("newest")
            through = dt.date.fromisoformat(newest) if newest else None
        values = (read or read_sheet)()
        days = days_under(values)
        if not days or days[-1][0] != today:
            log("  [under06] today isn't on the Zip Code Tracker yet -- next tick")
            return "not filled"
        text = message(days[-1][1], through)
        if dry_run:
            log("  [under06] DRY RUN -- would send: %s\n%s" % (text, ", ".join(days[-1][1])))
            return "would send"
        png = render(week(values), OUT_DIR / "zips-under-0.66.png")
        if not (send or _send)(NOTIFY_USERS, text, png):
            return "failed"
        feed.save({"sent": True, "count": len(days[-1][1]), "limit": LIMIT_TEXT}, today, path)
        log("  [under06] sent: %d zips under %s" % (len(days[-1][1]), LIMIT_TEXT))
        return "sent"
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- wrong-token guard exits
        log("  [under06] not sent: %s: %s" % (type(e).__name__, e))
        return "failed"


def resend(now: dt.datetime, *, dry_run: bool = False,
           read: Optional[Callable[[], List[List[str]]]] = None,
           send: Optional[Callable[[List[str], str, Path], bool]] = None,
           path: Path = STATE_PATH) -> int:
    """Today's message once more, to the same people, because the limit changed
    after it went out (Eve 2026-12-18). Run twice, it still goes out once: the
    day's state keeps which limit was sent."""
    today = now.date()
    if feed.load(today, path).get("limit") == LIMIT_TEXT:
        print("  [under06] today's message already went out at %s" % LIMIT_TEXT)
        return 0
    values = (read or read_sheet)()
    days = days_under(values)
    if not days or days[-1][0] != today:
        print("  [under06] today isn't on the Zip Code Tracker -- nothing sent")
        return 1
    text = message(days[-1][1])
    if dry_run:
        print("  [under06] DRY RUN -- would resend: %s" % text)
        return 0
    png = render(week(values), OUT_DIR / "zips-under-0.66.png")
    if not (send or _send)(NOTIFY_USERS, text, png):
        return 1
    feed.save({"sent": True, "count": len(days[-1][1]), "limit": LIMIT_TEXT}, today, path)
    print("  [under06] resent: %d zips under %s" % (len(days[-1][1]), LIMIT_TEXT))
    return 0


def preview(user: str) -> int:
    """'print' -> picture on disk only; a user id -> the sample, from Lucy, to
    that one person."""
    values = read_sheet()
    days = days_under(values)
    if not days:
        print("  [under06] nothing readable on the Zip Code Tracker")
        return 1
    png = render(week(values), OUT_DIR / "zips-under-0.66_sample.png")
    text = message(days[-1][1])
    print("%s\n  %s" % (text, png))
    if user != "print":
        _send([user], "[SAMPLE] " + text, png)
        print("  [under06] sample sent to %s" % user)
    return 0
