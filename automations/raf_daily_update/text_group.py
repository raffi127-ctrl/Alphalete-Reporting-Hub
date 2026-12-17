"""The Daily Update as a group TEXT, for an office with no leaders' Slack room.

Cody Cannon (#aeon-sales, 2026-12-16): "post the 2nd interview BoB results
around 4pm or so and post the people who accepts the position and their phone
number in the leaders slack or in the text chat". His one Slack room is the
whole sales floor, so Megan (2026-12-17): "the daily update should be sent to
his text group to be leaders only".

SAME REPORT, DIFFERENT DOOR. run.py reads the day off ApplicantStream and
draws the same picture it posts for every other office. For an office with
`text_group` set (offices.py) that picture goes to the group instead of
Slack, under a short text listing who accepted the position with their phone
number -- the part Cody asked for, readable without opening the picture.

HOW A DAY RUNS (the recruiting day texts' pattern, same clock):
  1. Lucy 1's recruiting-day-texts clock (its 6:30 PM CT tick, added for this)
     calls dispatch(), which queues `rerun daily_update_offices --office <key>
     --post` with NO machine for each office whose own clock is at its
     `text_at` (6:30 PM -- Megan 2026-12-17: "move it to send at 6:30 pm
     local time") -- routing gives the AppStream read to the lightest Lucy.
  2. That Lucy reads the day and calls send().
  3. The TEXT always leaves from Lucy 1: Lucy 1 is the number in the office
     groups. send() queues `--deliver-text <rows>` there, and Lucy 1 redraws
     the picture and texts it (deliver()). If the reader IS Lucy 1 it sends.

UNTIL MEGAN'S GO (`text_live` False) nothing is texted: the day's picture and
the exact text go to her DM instead, the way every new office's first Daily
Updates have.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import zlib
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

from automations.raf_daily_update import layout as L
from automations.raf_daily_update import offices as OFF

SENDER = "Lucy 1"
MEGAN_DM = "U04G5HJBGFN"
REPORT_ID = "daily_update_offices"
DUE_WINDOW_MIN = 45        # the clock ticks hourly: one tick lands in it
STATE = Path.home() / ".config" / "recruiting-report" / "daily_update_texts.json"
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "raf_daily_update"

# Only what the picture and the text read -- no email, no ad.
_ROW_KEYS = ("date", "int1", "int2", "first", "last", "phone", "status",
             "bob_date", "time")


def _log(m: str) -> None:
    print("[daily-update-text] " + m, flush=True)


# ------------------------------------------------------------------ text ---

def pretty_phone(p: str) -> str:
    d = "".join(ch for ch in str(p or "") if ch.isdigit())
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    if len(d) != 10:
        return str(p or "").strip()
    return "(%s) %s-%s" % (d[:3], d[3:6], d[6:])


def body(rows: List[dict], day: dt.date) -> str:
    """The message over the picture: who accepted, with their phone."""
    hired = [r for h in L.hires_by_leader(rows).values() for r in h]
    showed = sum(r["status"] != L.NO_SHOW for r in rows)
    to_call = sum(r["status"] == L.TO_CALL for r in rows)
    lines = ["Daily Update %d/%d — 2nd Rounds" % (day.month, day.day)]
    if hired:
        lines.append("Accepted the position (%d):" % len(hired))
        for r in hired:
            name = ("%s %s" % (r["first"], r["last"])).strip()
            bits = [name, pretty_phone(r["phone"])]
            if r.get("bob_date"):
                bits.append("starts " + r["bob_date"])
            leader = (r.get("int2") or "").split()
            if leader:
                bits.append(leader[0] + "'s hire")
            lines.append("• " + " · ".join(b for b in bits if b))
    else:
        lines.append("No one has accepted the position yet today.")
    tail = "%d showed · %d accepted" % (showed, len(hired))
    if to_call:
        tail += " · %d still to call" % to_call
    lines.append(tail)
    return "\n".join(lines)


# ----------------------------------------------------------------- clock ---

def local_time(o: OFF.Office) -> str:
    """'6:30 PM' -- the office's text_at, for people."""
    h, m = o.text_at
    return "%d:%02d %s" % ((h - 1) % 12 + 1, m, "PM" if h >= 12 else "AM")


def is_due(o: OFF.Office, now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now(dt.timezone.utc).astimezone()
    loc = now.astimezone(ZoneInfo(o.tz))
    h, m = o.text_at
    start = loc.replace(hour=h, minute=m, second=0, microsecond=0)
    mins = (loc - start).total_seconds() / 60.0
    return 0 <= mins < DUE_WINDOW_MIN and loc.weekday() != 6   # never Sunday


def due(now: Optional[dt.datetime] = None) -> List[OFF.Office]:
    return [o for o in OFF.text_offices().values() if is_due(o, now)]


def dispatch(dry_run: bool = False, log=_log) -> int:
    """Queue today's read for every text-group office whose clock is due.
    Called from recruiting_day_texts.dispatch (Lucy 1's clock)."""
    queued = 0
    for o in due():
        args = "%s --office %s --post" % (REPORT_ID, o.key)
        if dry_run:
            log("dry run -- would queue: rerun " + args)
            continue
        from automations.day_orchestrator import mini_control as mc
        # NOT auto=True: a plain row is what lets routing move the READ to the
        # lightest Lucy with AppStream. Only the send is pinned to Lucy 1.
        mc.enqueue("rerun", args, by="daily update text dispatch")
        log("queued: rerun " + args + " (routing picks the Lucy)")
        queued += 1
    return queued


# ----------------------------------------------------------------- state ---

def _state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _key(o: OFF.Office, day: dt.date, what: str) -> str:
    return "%s|%s|%s" % (o.key, what, day.isoformat())


def _done(k: str) -> bool:
    return k in _state()


def _remember(k: str) -> None:
    s = _state()
    s[k] = dt.datetime.now().isoformat(timespec="seconds")
    cut = (dt.date.today() - dt.timedelta(days=14)).isoformat()
    s = {a: b for a, b in s.items() if a.rsplit("|", 1)[-1] >= cut}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, indent=1), encoding="utf-8")


# -------------------------------------------------------------- payloads ---

def encode(p: dict) -> str:
    """Queue-Args-safe: no quotes, commas or spaces (names like O'Brien)."""
    raw = zlib.compress(json.dumps(p, ensure_ascii=True).encode("utf-8"), 9)
    return "b64:" + base64.urlsafe_b64encode(raw).decode("ascii")


def decode(s: str) -> dict:
    if not s.startswith("b64:"):
        raise ValueError("not a daily update text payload")
    return json.loads(zlib.decompress(base64.urlsafe_b64decode(s[4:].encode("ascii"))))


def payload(o: OFF.Office, day: dt.date, rows: List[dict]) -> dict:
    return {"office": o.key, "day": day.isoformat(),
            "rows": [{k: str(r.get(k, "") or "") for k in _ROW_KEYS}
                     for r in rows]}


# ------------------------------------------------------------------ send ---

def _image(o: OFF.Office, day: dt.date, rows: List[dict]) -> Path:
    from automations.raf_daily_update.render import render
    return render(rows, OUT_DIR / ("daily_update_%s_%s.png" % (o.key, day.isoformat())),
                  "Daily Update %d/%d" % (day.month, day.day))


def dest_for(o: OFF.Office) -> dict:
    """The approved group, off the relay's Office Channels tab."""
    from automations.icd_alerts import post as P
    dests = P.approved_texts().get(o.text_key or o.key) or []
    hit = [d for d in dests if d.get("group") == o.text_group]
    if not hit:
        raise RuntimeError("%s: group %r is not an approved text destination "
                           "on Office Channels row %r (has: %s)"
                           % (o.key, o.text_group, o.text_key or o.key,
                              [d.get("group") for d in dests]))
    d = hit[0]
    return {k: d[k] for k in ("group", "chat_guid", "require_handles") if d.get(k)}


def _this_machine() -> str:
    try:
        from automations.gap_alerts import config as gc
        return gc.this_machine()
    except Exception:  # noqa: BLE001
        return ""


def send(rows: List[dict], day: dt.date, image: Path, o: OFF.Office,
         live: bool, force: bool = False, log=_log) -> None:
    """Called by run.py in place of the Slack post."""
    text = body(rows, day)
    where = (("text %s" % o.text_group) if o.text_live
             else "Megan's DM (preview -- %s not live yet)" % o.text_group)
    log("  -> " + where + ("" if live else "  (dry-run, not sent)"))
    for line in text.splitlines():
        log("    text  : " + line)
    log("    image : %s" % image)
    if not live:
        return
    if o.text_live:
        p = payload(o, day, rows)
        if _this_machine() == SENDER:
            deliver(p, force=force, log=log)
            return
        from automations.day_orchestrator import mini_control as mc
        mc.enqueue("rerun", "%s --office %s --deliver-text %s%s"
                   % (REPORT_ID, o.key, encode(p), " --force-post" if force else ""),
                   by="daily update text", machine=SENDER, auto=True)
        log("  queued on %s to text %s" % (SENDER, o.text_group))
        return
    k = _key(o, day, "preview")
    if _done(k) and not force:
        log("  preview already in Megan's DM for %s -- not again" % day)
        return
    _preview(o, day, text, image)
    _remember(k)
    log("  preview posted to Megan's DM")


def _preview(o: OFF.Office, day: dt.date, text: str, image: Path) -> None:
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    parent = ("Preview — %s's Daily Update %d/%d. Not texted yet: once you "
              "say go, this goes to his text group %s (leaders only) at %s."
              % (o.owner.split()[0], day.month, day.day, o.text_group,
                 local_time(o)))
    ts = client.chat_postMessage(channel=MEGAN_DM, text=parent)["ts"]
    smp.post_reply_with_image(image, comment=text, thread_ts=ts,
                              channel_id=MEGAN_DM, today=day, mirror=False,
                              wait_visible=True)


def deliver(p: dict, force: bool = False, log=_log) -> None:
    """On Lucy 1: redraw the picture and text it to the office's group."""
    o = OFF.get(p["office"])
    day = dt.date.fromisoformat(p["day"])
    rows = p["rows"]
    if not o.text_group or not o.text_live:
        log("%s: not a live text-group office -- not texting" % o.owner)
        return
    k = _key(o, day, "texted")
    if _done(k) and not force:
        log("%s: already texted the %s Daily Update -- skipping" % (o.owner, day))
        return
    if not any(r["status"] != L.NO_SHOW for r in rows):
        log("%s: nobody showed -- nothing to text (never post blank)" % o.owner)
        return
    image = _image(o, day, rows)
    from automations.b2b_dispositions import text_post as tp
    dest = dest_for(o)
    res = tp.send_to_group(dest["group"], body(rows, day), [image],
                           dry_run=False, dest=dest)
    if not res.get("ok"):
        raise RuntimeError("%s: text to %s did not go: %s"
                           % (o.owner, o.text_group, res.get("error") or res))
    _remember(k)
    log("%s: texted %r (%s participants) + picture"
        % (o.owner, res.get("resolved_name"), res.get("participants")))
