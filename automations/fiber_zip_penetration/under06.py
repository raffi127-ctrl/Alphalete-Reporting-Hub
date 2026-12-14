"""Once a day: how many of Raf's zips are still under 0.6%, and which ones.

WHY (Raf Loom 2026-12-13, "Daily Updates to Reduce Under 0.6% Zip Codes"): on
January 1 AT&T takes back the leads of every zip under 0.6% penetration. Raf
wants one Slack message a day, to him and Tiffani:
  1. a picture with the running count (34, 33, 32 ...), day by day;
  2. the zip codes still under 0.6%, as a plain list. "No other data."

Source: his own 'Zip Code Tracker' tab (tracker.py), which the 4am fill writes
from Tableau (ATT Tracker 2.1 D2D > Fiber Lead Performance > by zip, SCI Level).
Every day since 11/30 is on that tab, so the running record is just read back
-- nothing extra is stored and nothing is written to the Sheet. "Under" is
judged on the 2 decimals the tab shows: 0.59% counts, 0.60% doesn't.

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
import json
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from automations.fiber_zip_penetration import core, feed, tracker

LIMIT = 0.006
OWNER = "Rafael Hidalgo"
TIFFANI = "U0B9924FHCL"   # tiffanibrown8 -- resources/owner-slack-ids.md
NOTIFY_USERS = [feed.RAF, TIFFANI]   # not Eve -- her call, 2026-12-13
# OFF until Eve says to publish it. An OK on the sample is not a go-live.
ENABLED = False
GIVE_UP_HOUR = 12         # Central: stop waiting for a late Tableau

OUT_DIR = feed.REPO_ROOT / "output" / "fiber_zip_penetration"
STATE_PATH = OUT_DIR / "under06_state.json"

Day = Tuple[dt.date, List[str]]


def days_under(values: List[List[str]]) -> List[Day]:
    """[(day, [zips under 0.6%, lowest first])], oldest day first. A day with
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
    if not zips:
        return "*Zip codes under 0.6%: 0*" + late
    return "*Zip codes under 0.6%%: %d*%s\n%s" % (len(zips), late, "\n".join(zips))


# The Focus Report's Due Diligence box (Eve 2026-12-13: "el formato que tiene
# el due diligence en los focus reports, solo que los dias nuevos a la
# izquierda"): label on the left, dates on top, Arial bold. No band over the
# dates (Eve took it off).
HEAD, TODAY = "#a2c4c9", "#d0e0e3"
PICTURE_DAYS = 14         # more than this is unreadable on a phone
_ARIAL = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
          "C:/Windows/Fonts/arialbd.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def render(days: List[Day], path: Path) -> Path:
    """The running record, newest day on the left."""
    from PIL import Image, ImageDraw, ImageFont

    def font(size: int):
        for f in _ARIAL:
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
        return ImageFont.load_default()

    shown = list(reversed(days))[:PICTURE_DAYS]
    pad, lw, cw, head_h, num_h = 20, 330, 118, 70, 84
    img = Image.new("RGB", (pad * 2 + lw + cw * len(shown),
                            pad * 2 + head_h + num_h), "#FFFFFF")
    d = ImageDraw.Draw(img)

    def cell(x, y, w, h, fill, text, size):
        d.rectangle([x, y, x + w, y + h], fill=fill, outline="#000000", width=2)
        d.multiline_text((x + w / 2, y + h / 2), text, font=font(size), fill="#000000",
                         anchor="mm", align="center")

    x0 = pad + lw
    cell(pad, pad, lw, head_h, HEAD, "Zip Code Tracker", 28)
    cell(pad, pad + head_h, lw, num_h, "#FFFFFF",
         "Amount of Zip Codes\nunder 0.6%", 26)
    for i, (day, zips) in enumerate(shown):
        x = x0 + i * cw
        cell(x, pad, cw, head_h, HEAD, feed._day(day), 22)
        cell(x, pad + head_h, cw, num_h, TODAY if i == 0 else "#FFFFFF",
             str(len(zips)), 40)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def read_days() -> List[Day]:
    from automations.fiber_zip_penetration import config
    from automations.recruiting_report.fill import open_by_key
    o = next(t for t in config.TRACKERS if t["owner"] == OWNER)
    return days_under(open_by_key(o["sheet"]).worksheet(o["tab"]).get_all_values())


def _send(users: List[str], text: str, png: Path) -> bool:
    """Picture and list in ONE upload: both land or neither does."""
    from automations.icd_alerts.post import assert_posting_as_lucy
    from automations.shared import slack_metrics_post as smp
    assert_posting_as_lucy(log=print)
    client = smp._client()
    ch = client.conversations_open(users=",".join(users))["channel"]["id"]
    client.files_upload_v2(channel=ch, file=str(png), filename="zips-under-0.6.png",
                           title="Zip codes under 0.6%", initial_comment=text)
    return True


def tick(now: dt.datetime, *, dry_run: bool = False,
         read: Optional[Callable[[], List[Day]]] = None,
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
        days = (read or read_days)()
        if not days or days[-1][0] != today:
            log("  [under06] today isn't on the Zip Code Tracker yet -- next tick")
            return "not filled"
        text = message(days[-1][1], through)
        if dry_run:
            log("  [under06] DRY RUN -- would send:\n%s" % text)
            return "would send"
        png = render(days, OUT_DIR / "under06.png")
        if not (send or _send)(NOTIFY_USERS, text, png):
            return "failed"
        feed.save({"sent": True, "count": len(days[-1][1])}, today, path)
        log("  [under06] sent: %d zips under 0.6%%" % len(days[-1][1]))
        return "sent"
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- wrong-token guard exits
        log("  [under06] not sent: %s: %s" % (type(e).__name__, e))
        return "failed"


def preview(user: str) -> int:
    """'print' -> text here + picture on disk; a user id -> the sample, from
    Lucy, to that one person."""
    days = read_days()
    if not days:
        print("  [under06] nothing readable on the Zip Code Tracker")
        return 1
    png = render(days, OUT_DIR / "under06_sample.png")
    text = message(days[-1][1])
    print("%s\n\npicture: %s\nrecord: %s" % (
        text, png, json.dumps([[str(d), len(z)] for d, z in days])))
    if user != "print":
        _send([user], "[SAMPLE] " + text, png)
        print("  [under06] sample sent to %s" % user)
    return 0
