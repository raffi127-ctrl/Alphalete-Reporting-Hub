"""Indeed photos channel audit (Eve 2026-12-08): "revisá todos los ad indeed
channels y que se estén actualizando todos los días con imágenes ... creemos
una auditoría que me informe a mí".

Why: the nightly post only complains when it CRASHES. Two silent failures in
one week went unseen until an owner asked:
  - Rashad (10/27 -> 12/7): his interviewer renamed the 1st-rounds thread, so
    every person went out as "No screenshot" -- the post ran fine, empty.
  - Tre (12/1 -> 12/8): his 1st rounds moved in-house to a Slack thread and his
    ARS tab stopped, so Lucy read 0 candidates -- and a day with 0 candidates
    just isn't posted, with no message at all.

So every morning (AUDIT_AT on Central, 7 days a week -- Eve 12/14: "que salga
todos los días"; Sunday and Monday look at Friday again) this looks at the last posting
day of every live office from three sides and DMs Eve one summary:

  recruiting room   the day's 1st-rounds thread: found? how many replies/photos
  what Lucy read    candidates for the day, how many matched to a photo
  photos channel    did the indeed-photos channel get anything since that day

and flags, per office:
  RED     1st rounds in Slack but Lucy read nobody (Tre)
          people on the sheet but no 1st-rounds thread found (renamed / moved)
          people read but none with a photo (Rashad)
          people read but the photos channel didn't move since
          the ARS tab is gone / the read crashed
  YELLOW  under half the people with a photo, or MIN_MISSING+ without one
          no 1st rounds at all two posting days in a row (paused? renamed?)
  OK / no 1st rounds that day

Manual (prints; add --dm to send it to Eve; Windows' token is Evelyn's, so
from Windows it only prints):
    python -m automations.ad_photo_threads.channel_audit --date 2026-12-07
    python -m automations.ad_photo_threads.channel_audit --office tre --date 2026-12-04

Python 3.9-safe (runs on the mini): no runtime `X | Y`, no 3.10+ syntax.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from typing import Dict, List, Optional

from automations.ad_photo_threads import collect, config

EVE = "U088E2KJEV8"
AUDIT_AT = (8, 0)                 # Central, the morning after
STATE_KEY = "_channel_audit_sent_on"   # the mornings it went out, not the days it looked at

RED, YELLOW, OK, QUIET, PAUSED = "red", "yellow", "ok", "quiet", "paused"
ICON = {RED: ":red_circle:", YELLOW: ":large_yellow_circle:", OK: ":white_check_mark:",
        QUIET: ":white_circle:", PAUSED: ":double_vertical_bar:"}

# Offices that stopped posting a 1st-rounds thread (Eve 12/8; none on ARS's
# coverage list 12/8), {office key: last thread day}. One line at the bottom
# instead of a daily yellow -- but the day one posts a 1st-rounds thread again
# (any name) it goes RED, so it gets reconnected (Tre interviewed in-house for
# a week before anyone knew). Take the key out once it's back.
PAUSED_OFFICES = {
    "valeria": "2026-11-25",   # #valeria-recruiting, last "FIRST ROUND THREAD: 11/25"
    "mercy": "2026-12-01",     # last "MERCEL MANAGEMENT - 1ST ROUNDS - DECEMBER 1st"
    "luke": "2026-11-06",      # last Takeoff thread 11/6; ARS tab gone
}
# Announced breaks with a return date, {office key: (first day, last day)}:
# quiet inside the dates, judged as usual by itself after. A 1st-rounds thread
# during the break still goes RED. The Focus Report audit reads this list too
# (recruiting_report/recheck.py): no "0 booked" alert inside the dates.
BREAKS = {
    "nii": ("2026-12-22", "2027-01-10"),   # room, 12/21: "paused from Dec 22 through Jan 10"
}
MIN_FOR_ZERO = 3                  # "nobody has a photo" only counts from 3 people
MIN_FOR_RATIO = 4                 # "under half" only from 4 people
MIN_MISSING = 4                   # this many without a photo = always said (Eve 12/14)
MIN_THREAD_REPLIES = 3            # a thread with this many replies = 1st rounds happened
# Lucy's own accounts: her posts don't prove people still work in a room.
LUCY_IDS = {"U0BCG8F9B5Z", "U0BCFGCR5PV"}


# (month, day) nobody interviews. Christmas 12/25/2026: 30 of 37 offices went
# RED with "nobody wrote in the recruiting room". Skipped like a weekend.
HOLIDAYS = {(12, 25), (1, 1)}


def prev_post_day(today: dt.date) -> dt.date:
    d = today - dt.timedelta(days=1)
    while d.weekday() not in config.POST_WEEKDAYS or (d.month, d.day) in HOLIDAYS:
        d -= dt.timedelta(days=1)
    return d


# Any post that looks like a day's 1st-rounds thread, whatever the office's
# own wording -- minus Lucy's own posts about 1st rounds.
# Tre 12/10-12/11: "THURSDAY 12/10 FIRST RNDS", "FRIDAY 12/11 INTERVIEWS" -- a
# title opening with weekday + date counts too, so a new wording goes RED with
# its title instead of "office paused?".
_ANY_FIRST_ROUNDS = re.compile(
    r"\b(1st|first)\s*(rounds?|rnds?|rds?)\b"
    r"|^\W*(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\W*\d{1,2}/\d{1,2}\b(?!.*\b(?:2nd|second)\b)", re.I)
_NOT_THE_THREAD = re.compile(r"scorecard|recording|not being recorded|calendar|booked", re.I)

# Luke and Mercy 12/18: people TALKING about 1st rounds ("We are not booking
# enough first rounds", 20 replies) went RED as a thread. The day's thread has
# a date or the word "thread" in its title, or screenshots in its replies.
_TITLE_MARK = re.compile(
    r"\b\d{1,2}/\d{1,2}\b|\b(?:rounds?|rnds?|rds?)\W+thread\b"
    r"|\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?\s+\d{1,2}", re.I)


def _is_day_thread(cl, ch: str, msg: dict, first: str) -> bool:
    if _TITLE_MARK.search(first):
        return True
    shots = sum(len(collect._images(m)) for m in collect._replies(cl, msg["ts"], ch))
    return shots >= MIN_THREAD_REPLIES


def _known_patterns() -> list:
    """The titles of the offices that post in THIS office's room(s) (Raf's
    funnels share one). Not every office's: Salik's "1ST ROUND THREAD 11/30"
    reads like Jacob's title, so it was taken for known and never flagged."""
    rooms = set(collect.source_channels())

    def rooms_of(o):
        ch = o["source_channel"]
        return {ch} if isinstance(ch, str) else set(ch or [])
    return [src["thread_re"] for o in config.OFFICES if rooms & rooms_of(o)
            for src in o["sources"]]


def unrecognised_thread(cl, day: dt.date) -> str:
    """Jacob 12/4, Rashad 10/27: the interviewer renames the daily thread and
    the office's pattern stops matching. The title of a post that day that
    reads like a 1st-rounds thread (MIN_THREAD_REPLIES+ replies), or ""."""
    lo, hi = collect._day_bounds(day)
    best = None
    for ch in collect.source_channels():
        resp = cl.conversations_history(channel=ch, oldest=str(lo), latest=str(hi), limit=200)
        for m in resp.get("messages", []):
            text = m.get("text") or ""
            first = text.strip().splitlines()[0] if text.strip() else ""
            if any(rx.search(text) for rx in _known_patterns()):
                continue          # another office's thread (Raf's funnels share a room)
            if (_ANY_FIRST_ROUNDS.search(first) and not _NOT_THE_THREAD.search(first)
                    and (m.get("reply_count") or 0) >= MIN_THREAD_REPLIES
                    and (best is None or m["reply_count"] > best["reply_count"])
                    and _is_day_thread(cl, ch, m, first)):
                best = m
    if not best:
        return ""
    title = collect._slack_plain(best["text"].strip().splitlines()[0]).strip(" *_:")
    return f"{title[:70]} ({best['reply_count']} replies)"


# Hasan 12/31: a half day, 16 replies (each slot's screenshot with "no show" or
# "no bookings", plus chat) and "EOD - No candidates showed up". Nobody to read
# is right there, not a source that changed.
_SLOT = re.compile(r"^\W*\d{1,2}:\d{2}\b")
_EMPTY_SLOT = re.compile(r"\bno[\s-]*(?:shows?|bookings?|candidates?)\b|\bcancell?ed\b", re.I)
_A_PERSON = re.compile(
    r":(?:white_check_mark|heavy_check_mark|x|star\d?|question|grey_question):|[✅✔❌⭐❔❓]|^\s*•", re.M)


def nobody_came(msgs: List[dict]) -> bool:
    """Every time slot in the thread says it was empty, and no reply has a
    person in it (a check, an x, stars, a name bullet). Any doubt = False."""
    texts = [m.get("text") or "" for m in msgs]
    slots = [t for t in texts if _SLOT.search(t)]
    return (bool(slots) and all(_EMPTY_SLOT.search(t) for t in slots)
            and not any(_A_PERSON.search(t) for t in texts))


def _thread_counts(cl, day: dt.date) -> Dict[str, object]:
    """The recruiting room's 1st-rounds thread for `day`, read on its own (not
    through the sheet): found?, replies, photos; when not found, a thread
    under another name (`other`)."""
    out = {"found": False, "replies": 0, "images": 0, "other": "", "nobody": False}
    read: List[dict] = []
    for src in config.SOURCES:
        parent = collect.find_thread(cl, src["thread_re"], day)
        if not parent:
            continue
        msgs = collect.day_replies(cl, parent)
        msgs = [m for m in msgs if m.get("ts") != parent["ts"]]
        read += msgs
        out["found"] = True
        out["replies"] += len(msgs)
        out["images"] += sum(len(collect._images(m)) for m in msgs)
    out["nobody"] = nobody_came(read)
    if not out["found"]:
        out["other"] = unrecognised_thread(cl, day)
        out["room_msgs"] = room_messages(cl, day)
    return out


def room_messages(cl, day: dt.date) -> int:
    """Algemar 12/7: the office moved to a new recruiting room and the old one
    went silent -- Lucy read 0 people and the audit only said "no 1st rounds".
    How many messages PEOPLE posted that day in the office's room(s): not
    Lucy, not bots, not joins/leaves. 0 two posting days in a row = the room
    moved."""
    lo, hi = collect._day_bounds(day)
    n = 0
    for ch in collect.source_channels():
        resp = cl.conversations_history(channel=ch, oldest=str(lo), latest=str(hi), limit=200)
        n += sum(1 for m in resp.get("messages", [])
                 if not m.get("bot_id") and not m.get("subtype")
                 and m.get("user") not in LUCY_IDS)
    return n


def read_day(day: dt.date, cl, cache: dict) -> Dict[str, object]:
    """One office (config.use already done), one day."""
    rep = collect.build(day, cl=cl, cache=cache)
    return {
        "day": day,
        "people": len(rep.candidates),
        "with_photo": sum(1 for c in rep.candidates if c.images),
        "unmatched": sum(len(u["images"]) for u in rep.unpaired),
        "missing_tabs": list(rep.missing_tabs),
        "missing_threads": list(rep.missing_threads),
        "thread": _thread_counts(cl, day),
    }


def channel_last_update(cl, channel: str) -> Optional[float]:
    """Newest activity in the photos channel: a post, or a reply in a thread
    (the weekly layout re-posts the week's block inside the ad's thread)."""
    resp = cl.conversations_history(channel=channel, limit=200)
    best = None
    for m in resp.get("messages", []):
        for k in ("ts", "latest_reply"):
            try:
                v = float(m.get(k) or 0)
            except ValueError:
                continue
            if v and (best is None or v > best):
                best = v
    return best


def _day(d: dt.date) -> str:
    return f"{d:%a} {d.month}/{d.day}"


def judge(today: Dict[str, object], before: Optional[Dict[str, object]],
          last_update: Optional[float]) -> tuple:
    """(level, reason) for one office. Pure: everything already read."""
    day = today["day"]
    n, shots = today["people"], today["with_photo"]
    th = today["thread"]
    if today["missing_tabs"]:
        return RED, f"ARS tab not found ({', '.join(today['missing_tabs'])})"
    if not th["found"] and th.get("other"):
        return RED, (f"1st rounds thread has a new name Lucy doesn't recognise: "
                     f"\"{th['other']}\" -- add it to the office's pattern")
    # One silent day is just a day off (Jennifer 12/30: thread the day before,
    # same room). Two posting days in a row = the room moved (Eve 12/31).
    if n == 0 and not th["found"] and th.get("room_msgs") == 0 \
            and before is not None and before["thread"].get("room_msgs") == 0:
        return RED, (f"nobody wrote in the recruiting room {_day(before['day'])} or {_day(day)} "
                     f"-- did the office move to a new Slack channel? Give Lucy the new one")
    if n == 0 and th["found"] and th.get("nobody"):
        return QUIET, "nobody showed up to 1st rounds that day"
    if n == 0 and th["found"] and th["replies"] >= MIN_THREAD_REPLIES:
        return RED, (f"1st rounds thread had {th['replies']} replies ({th['images']} photos) "
                     f"but Lucy read 0 candidates -- source changed?")
    if n and today["missing_threads"]:
        return RED, (f"{n} people on the sheet but no 1st rounds thread found in Slack "
                     f"-- thread renamed or moved?")
    if n >= MIN_FOR_ZERO and shots == 0:
        extra = (f" (the thread has {th['images']} photos -- names not matching?)"
                 if th["images"] else " (no photos in the thread)")
        return RED, f"0 of {n} people with a photo{extra}"
    if n:
        start = dt.datetime.combine(day, dt.time(12, 0), collect.CENTRAL).timestamp()
        if last_update is None or last_update < start:
            when = ("never" if last_update is None else
                    _day(dt.datetime.fromtimestamp(last_update, collect.CENTRAL).date()))
            return RED, f"{n} people read but the photos channel wasn't updated (last: {when})"
    if n >= MIN_FOR_RATIO and (shots * 2 < n or n - shots >= MIN_MISSING):
        loose = today.get("unmatched") or 0
        extra = (f" ({loose} screenshot{'s' if loose > 1 else ''} in the thread "
                 f"matched nobody)" if loose else "")
        return YELLOW, f"{n - shots} of {n} people without a photo{extra}"
    if n == 0:
        if before is not None and before["people"] == 0 and not before["thread"]["found"] \
                and not th["found"]:
            return YELLOW, (f"no 1st rounds {_day(before['day'])} or {_day(day)} "
                            f"-- office paused, or thread renamed?")
        return QUIET, "no 1st rounds that day"
    return OK, f"{shots}/{n} with photo"


def on_break(key: str, day: dt.date) -> str:
    """The break's first day when `day` falls inside it, else ""."""
    first, last = BREAKS.get(key, ("", ""))
    return first if first and first <= day.isoformat() <= last else ""


def paused_check(day: dt.date, cl, since: str) -> tuple:
    """A paused office: only "did a 1st-rounds thread show up again?"."""
    th = _thread_counts(cl, day)
    if th["found"] or th["other"]:
        what = f"{th['replies']} replies" if th["found"] else f"\"{th['other']}\""
        return RED, (f"paused since {since[5:].replace('-', '/')}, but posted a 1st rounds "
                     f"thread again ({what}) -- reconnect it (take it out of PAUSED_OFFICES / BREAKS)")
    return PAUSED, f"since {int(since[5:7])}/{int(since[8:])}"


def _timed_out(e: BaseException) -> bool:
    return isinstance(e, TimeoutError) or "timed out" in str(e).lower()


def audit_office(o: dict, day: dt.date, cl) -> Dict[str, object]:
    """Salik 12/21: one slow answer ("The read operation timed out") went RED
    while his day was fine. Read the office once more before saying so."""
    try:
        return _audit_office(o, day, cl)
    except Exception as e:                    # noqa: BLE001 -- next office still runs
        if _timed_out(e):
            print(f"[{o['key']}] timed out -- reading it once more")
            try:
                return _audit_office(o, day, cl)
            except Exception as again:        # noqa: BLE001
                e = again
        err = getattr(e, "response", None)
        err = (err.get("error") if hasattr(err, "get") else None) or (str(e).splitlines() or [""])[0]
        return {"key": o["key"], "owner": o["owner"], "channel": o["live_channel"],
                "level": RED,
                "why": f"audit couldn't read it: {type(e).__name__}: {str(err)[:120]}"}


def _audit_office(o: dict, day: dt.date, cl) -> Dict[str, object]:
    config.use(o)
    cache: dict = {}
    since = PAUSED_OFFICES.get(o["key"]) or on_break(o["key"], day)
    if since:
        level, why = paused_check(day, cl, since)
        return {"key": o["key"], "owner": o["owner"], "channel": o["live_channel"],
                "level": level, "why": why}
    today = read_day(day, cl, cache)
    before = None
    if today["people"] == 0 and not today["thread"]["found"]:
        before = read_day(prev_post_day(day), cl, cache)
    last = channel_last_update(cl, o["live_channel"])
    level, why = judge(today, before, last)
    return {"key": o["key"], "owner": o["owner"], "channel": o["live_channel"],
            "level": level, "why": why, "people": today["people"],
            "with_photo": today["with_photo"]}


def message(day: dt.date, rows: List[Dict[str, object]], again: bool = False) -> str:
    """`again`: Sunday and Monday, when the last posting day was already told."""
    by = {lvl: [r for r in rows if r["level"] == lvl] for lvl in (RED, YELLOW)}
    head = f":camera: *Indeed photos audit – {_day(day)}* ({len(rows)} channels)"
    if again:
        head += " – checked again, no posting day since"
    lines = [head]
    if not by[RED] and not by[YELLOW]:
        lines.append(":white_check_mark: All channels updated with photos.")
    for lvl, label in ((RED, "need a look"), (YELLOW, "to watch")):
        if by[lvl]:
            lines.append(f"\n{ICON[lvl]} *{len(by[lvl])} {label}*")
            for r in by[lvl]:
                lines.append(f"• *{r['owner']}* <#{r['channel']}> – {r['why']}")
    # Eve 12/11: no per-office breakdown -- just the all-clear or the alerts.
    return "\n".join(lines)


def run(day: dt.date, *, only: Optional[str] = None, cl=None,
        again: bool = False) -> Dict[str, object]:
    cl = cl or collect._client()
    collect.wait_when_limited(cl)    # Haytham 12/18: one "ratelimited" and he went RED
    offices = [config.office(only)] if only else [o for o in config.OFFICES if o.get("live")]
    rows = []
    for o in offices:
        if day.isoformat() < (o.get("paused_before") or ""):
            continue
        r = audit_office(o, day, cl)
        print(f"[{r['key']}] {r['level'].upper():6} {r['why']}")
        rows.append(r)
    return {"rows": rows, "text": message(day, rows, again)}


def is_again(today: dt.date) -> bool:
    """Yesterday wasn't a posting day: this morning repeats the last one."""
    return prev_post_day(today) != today - dt.timedelta(days=1)


def _done(today: dt.date) -> bool:
    from automations.ad_photo_threads import post
    return today.isoformat() in (post._load_state().get(STATE_KEY) or [])


def _mark_done(today: dt.date) -> None:
    from automations.ad_photo_threads import post
    state = post._load_state()
    done = state.setdefault(STATE_KEY, [])
    done.append(today.isoformat())
    done[:] = sorted(set(done))[-30:]
    post._save_state(state)


def send(text: str, cl=None) -> None:
    cl = cl or collect._client()
    where = cl.conversations_open(users=EVE)["channel"]["id"]
    cl.chat_postMessage(channel=where, text=text, unfurl_links=False)


def if_due(now: dt.datetime) -> bool:
    """The 30-minute tick's entry (run.nightly), `now` on Central. Once a day,
    every day from AUDIT_AT, about the posting day before. Only from Lucy (the
    DM has to come from her, and the state file lives there)."""
    if (now.hour, now.minute) < AUDIT_AT:
        return False
    today = now.date()
    day = prev_post_day(today)
    if _done(today):
        # Eve 12/10: the 8:00 DM didn't come two days running and the log
        # was silent both times. One line per tick from AUDIT_AT on, so the
        # log always says which day it believes was already sent.
        print(f"[channel audit] {day}: skipped -- state already marks {today} sent")
        return False
    from automations.shared import incident_thread
    if not incident_thread.is_lucy():
        # Eve 12/9: the 8:00 DM never came and the log said nothing -- say why.
        print(f"[channel audit] {day}: not sent -- this token isn't Lucy "
              f"({incident_thread.whoami() or 'auth_test failed'})")
        return False
    print(f"[channel audit] {day}: running")
    got = run(day, again=is_again(today))
    send(got["text"])
    _mark_done(today)
    print(got["text"])
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Indeed photos channel audit")
    ap.add_argument("--date", help="Posting day to check, YYYY-MM-DD (default: the last one)")
    ap.add_argument("--office", help="One office key (config.OFFICES)")
    ap.add_argument("--dm", action="store_true", help="Also DM it to Eve (Lucy's token only).")
    ap.add_argument("--state", action="store_true",
                    help="Print the mornings the state file marks as sent, and stop.")
    a = ap.parse_args(argv)
    if a.state:
        from automations.ad_photo_threads import post
        print(f"[channel audit] marked sent: {post._load_state().get(STATE_KEY) or []}")
        return 0
    today = collect.central_today()
    day = dt.date.fromisoformat(a.date) if a.date else prev_post_day(today)
    got = run(day, only=a.office)
    print("\n" + got["text"])
    if a.dm:
        send(got["text"])
        if day == prev_post_day(today) and not a.office:
            _mark_done(today)             # it was this morning's own message
    return 0


if __name__ == "__main__":
    sys.exit(main())
