"""OUR side of the knocks board: draw it, and post it on each room's own clock.

THE LAPTOP HANDED OVER ROWS. Everything after that is here -- what the columns
mean, who counts as inactive, how the card looks, which rooms get it and how
often. That split is the same one the credit-check alerts use, and for the same
reason: an office can relay all day and still cannot put a message in Slack.

EACH DESTINATION HAS ITS OWN CLOCK. The owners' room every 15 minutes and the
rep channel once an hour is a normal answer (it is why the disposition
enrolment carries destinations rather than one cadence), so "is this due?" is
asked per room and answered from when THAT room last got one.

AND THE TYPED GAP LIST HAS A SECOND, SLOWER CLOCK of its own inside that: a
room can take a board every 30 minutes and the list once an hour, riding
every other board's caption rather than posting on its own (see
GAPS_IN_SLACK_KEY).

  python -m automations.icd_alerts.knocks_post                  # dry run
  python -m automations.icd_alerts.knocks_post --send
  python -m automations.icd_alerts.knocks_post --office kash --force
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.icd_alerts import (campaign_guard, knocks_map as M,
                                    offices as O, post as P)

KNOCKS_TAB = "ICD Knocks"
KN_OFFICE, KN_DAY, KN_ROWS, KN_TRACKER, KN_COUNT = 0, 1, 2, 3, 4
KN_RECEIVED, KN_LOCAL, KN_POSTED = 5, 6, 7

# HOW OLD A READING MAY BE AND STILL BE WORTH DRAWING. The agent relays every
# couple of minutes, so twenty-five is a dozen missed sweeps -- not a slow
# tick, a machine that has stopped. Below the 45 that marks an office QUIET,
# deliberately: the board should go silent before we start telling people an
# office is down, not after.
STALE_MINUTES = 25

GAP_THRESHOLD_MIN = 15
OUT_DIR = Path.home() / ".config" / "recruiting-report" / "icd_knocks_cards"

# THE TYPED GAP LIST IN A SLACK CHANNEL, on its own slower clock.
#
# Kash, 2026-09-24: he wants the "15 min of gaps" list "with his slack channel
# knock boards but on every other board post" -- his board posts every 30
# minutes and he wants the list once an hour. Until now the list only ever
# went to iMessage groups: a Slack destination got the header line and the
# picture, here and in gap_alerts both.
#
# ONE MESSAGE, NOT TWO (Raf 2026-09-24). It rides the board's own caption, so
# the room gets one notification and the list sits with the picture it
# describes rather than above or below a separate post.
#
# PER DESTINATION and OFF unless the approved JSON carries `gaps_min`, because
# which room wants a list is the same kind of decision as how often that room
# wants a board -- it belongs beside `cadence_min`, not in a table of offices.
# Set it with post.set_knocks_gaps(); #palace-sales is the only room with it
# today, and Raf's #alphalete-lvl1-chat is untouched.
GAPS_IN_SLACK_KEY = "gaps_min"

# Fixed-time destinations (cadence_min == 0) post at these moments, the same
# three knocks_intraday already uses. A slot counts as hit if we are within
# SLOT_GRACE_MIN after it -- the poster ticks every 10 minutes, so demanding
# the exact minute would mean a slot could be missed entirely.
SLOT_GRACE_MIN = 40


# SET TIMES PER OFFICE, IN CODE (Carlos 2026-09-29). His Box board (BOX-1)
# goes to Slack every two hours 12-6 and to the Box B2B text once, at 6. The
# code wins over the 'Office Channels' sheet here the same way offices.py's
# table does, so this needs no sheet edit -- and it is one place to look.
# "sat" is Saturday (his rule: nothing after 5:30 on a Saturday); Sunday is
# never. Keys: "slack" = every Slack room the office is approved for,
# "text" = every text group. A kind LEFT OUT keeps its own cadence.
#
# Valeria (2026-10-12: "change the knocks and dispos notifications to the
# custom 3 times") is the form's 2:00/5:15/9:00, but here rather than
# cadence 0 on the sheet: her day ends 6:30 PM, and a sheet slot more than
# RECAP_AFTER_MIN past the bell never posts, so 9:00 would silently vanish.
# Her LEADERS text follows the same 3 times since 2026-10-21.
SET_TIMES: Dict[str, Dict[str, Dict[str, List[str]]]] = {
    "carlos": {
        "slack": {"weekday": ["12:00", "14:00", "16:00", "18:00"],
                  "sat": ["12:00", "14:00", "16:00"]},
        "text": {"weekday": ["18:00"], "sat": ["16:00"]},
    },
    "valeria": {
        "slack": {"weekday": ["14:00", "17:15", "21:00"],
                  "sat": ["14:00", "17:15"]},
        # Her LEADERS text on the SAME 3 times (2026-10-21, her ask via Raf:
        # "still getting the dispos and knocks every 15 minutes" -- the 10/12
        # change covered Slack only and left the text every-30).
        "text": {"weekday": ["14:00", "17:15", "21:00"],
                 "sat": ["14:00", "17:15"]},
    },
}
# Offices whose board is NOT texted at all. Slack is untouched.
TEXTS_OFF: set = set()
# Offices whose board is OFF EVERYWHERE, Slack and text (Carlos 2026-09-29:
# "ATT 1 - stop", his B2B AT&T board). The relay keeps running; nothing posts.
BOARDS_OFF = {"carlos-b2batt"}
# Offices whose texts carry the board only, no typed gap list: Carlos's Box
# gaps are their own report now (BOX-3, b2b_dispositions --which gaps).
NO_GAP_LIST_IN_TEXTS = {"carlos"}
# A whole header of its own for an office (Carlos 2026-10-03: "Lets call
# 'Box Knocks Board' when we post it"). Replaces the shared
# "Knocks & Dispositions" header and its "ranked by" tail for that office.
BOARD_TITLE = {"carlos": "Box Knocks Board"}
TITLE_PREFIX: Dict[str, str] = {}


def _apply_set_times(key: str, dests: List[Dict], now: dt.datetime) -> List[Dict]:
    """TEXTS_OFF and SET_TIMES applied to one office's destination list.
    A destination with `times` is due at those clock times only (see is_due)."""
    if key in TEXTS_OFF:
        dests = [d for d in dests if not P.is_text_dest(d["channel_id"])]
    plan = SET_TIMES.get(key)
    if not plan:
        return dests
    from automations.shared.day_override import weekday as _wd
    day = "sat" if _wd(now) == 5 else "weekday"
    out = []
    for d in dests:
        kind = "text" if P.is_text_dest(d["channel_id"]) else "slack"
        if kind not in plan:
            out.append(d)
            continue
        d = dict(d)
        d["times"] = list(((plan.get(kind) or {}).get(day)) or [])
        if _wd(now) == 6:
            d["times"] = []
        out.append(d)
    return out


def _set_time_now(dests: List[Dict], now: dt.datetime) -> bool:
    """Is any destination inside one of its own set times' grace window?"""
    for d in dests:
        for text in d.get("times") or []:
            h, m = _hm(text)
            slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if slot <= now <= slot + dt.timedelta(minutes=SLOT_GRACE_MIN):
                return True
    return False


def _slots():
    try:
        from automations.disposition_signup.schema import CODY_SLOTS
        return list(CODY_SLOTS)
    except Exception:  # noqa: BLE001
        return ["14:00", "17:15", "21:00"]


def _office_now(office) -> dt.datetime:
    """Now, on the OFFICE's clock. One definition, in offices.py, because the
    quiet-laptop nudge asks the same question and the two must not drift."""
    return O.office_now(office)


# SATURDAY BOARDS STOP AT 6PM, EVERY OFFICE (Megan 2026-09-27: "Sat turn off
# all knock boards at 6pm local time"). An office's own Saturday hours still
# apply -- this only caps them. Read on the office's clock; Colten, Isaiah
# and Khalil are the ones whose Saturday runs past it.
SAT_BOARD_STOP_HHMM = (18, 0)


def _past_saturday_cap(now: dt.datetime) -> bool:
    from automations.shared.day_override import weekday as _wd
    return _wd(now) == 5 and (now.hour, now.minute) > SAT_BOARD_STOP_HHMM


def in_field_hours(office, now: Optional[dt.datetime] = None) -> bool:
    """Only post while THIS office's reps are out. One definition, in
    offices.py, because each office carries its own window now -- plus the
    org-wide Saturday 6pm cap on boards."""
    now = now or _office_now(office)
    if _past_saturday_cap(now):
        return False
    return O.in_field_hours(office, now)


# Re-exported: _slot_due still parses the fixed-time slots, and moving
# in_field_hours out took the helper with it. A NameError in a due-check
# reads as "no destination is ever due", which is silence.
_hm = O._hm


def is_due(dest: Dict, last_posted: Optional[dt.datetime],
           now: dt.datetime, office=None) -> bool:
    """Is THIS room due for a board?

    Never posted = due. That is what makes an approval take effect on the next
    tick rather than an hour later.
    """
    if final_due(dest, last_posted, now, office):
        return True
    if "times" in dest:
        return _slot_due(last_posted, now, dest["times"])
    cadence = int(dest.get("cadence_min") or 0)
    if cadence == 0:
        return _slot_due(last_posted, now)
    if last_posted is None:
        return True
    return (now - last_posted) >= dt.timedelta(minutes=cadence)


def _gaps_marker(channel_id: str) -> str:
    """The Posted-cell key for "when this room last got the typed gap list".

    It lives in the same cell as the board's own marker, prefixed so the two
    cannot collide: `posted_at` is only ever read by exact channel id, so an
    extra key is invisible to the board's due-check.
    """
    return "gaps|%s" % channel_id


def wants_gaps(dest: Dict) -> bool:
    """Has this room been given the typed gap list at all?

    ASKED SEPARATELY from whether it is due, and that separation is the whole
    guard: `--force` exists to ignore a clock, `--force --send` is a real
    thing somebody does by hand to re-post a board, and a force that also
    skipped this check would put a gap list into nine rooms that never asked
    for one. A clock is the kind of thing to override. An opt-in is not.
    """
    return int(dest.get(GAPS_IN_SLACK_KEY) or 0) > 0


def _board_marker(channel_id: str) -> str:
    """The Posted-cell key for "when this TEXT group last got the picture"
    (as opposed to the list alone). Same trick as _gaps_marker."""
    return "board|%s" % channel_id


def board_rides(dest: Dict, last_board: Optional[dt.datetime],
                now: dt.datetime) -> bool:
    """Does the picture go with this text, or just the gap list?

    A group approved with `board_min` (Maxamad, 2026-09-28: list every 15,
    board every 30) gets the board only once that many minutes have passed
    since the last one it got; the ticks in between carry the list alone.
    No `board_min` = the board every time, which is what every other group
    has always had."""
    every = int(dest.get("board_min") or 0)
    if every <= 0 or last_board is None:
        return True
    return (now - last_board) >= dt.timedelta(minutes=every)


def boards_for_texts(texts) -> List[Dict]:
    """The text groups that get the KNOCK BOARD from here. A group approved
    `standings_only` (Drew Tepper, 2026-09-28 via Megan: scoreboard texts,
    no knock board, no gap list) is skipped: its standings come from post.py
    on every sale and nothing here is sent to it."""
    return [t for t in (texts or [])
            if not t.get("standings_only") and not t.get("sara_standings")]


def gaps_due(dest: Dict, last_gaps: Optional[dt.datetime],
             board_posted: Optional[dt.datetime], now: dt.datetime) -> bool:
    """Does the board about to go to THIS room carry the typed gap list?

    NOT THE DAY'S FIRST BOARD (Raf 2026-09-24: start on the second board of
    the day, then every other). `board_posted` is when this room last got a
    board TODAY -- the Posted cell is per office per day -- so None means the
    board about to go out is the day's first one and the list waits for the
    next.

    Then once per `gaps_min`, measured from when the list actually went out
    rather than from a fixed minute, which is what keeps it self-correcting. A
    room's boards are never closer together than that room's own cadence, so
    at 30-minute boards and a 60-minute list it lands on the second, fourth
    and sixth board; and when a board is skipped -- a stale relay, a machine
    that stopped -- the list simply rides the next board an hour or more out.
    It can never arrive twice inside the hour.
    """
    if not wants_gaps(dest):
        return False
    if last_gaps is None:
        return board_posted is not None
    minutes = int(dest.get(GAPS_IN_SLACK_KEY) or 0)
    return (now - last_gaps) >= dt.timedelta(minutes=minutes)


def caption_for(comment: str, gap_list: str) -> str:
    """The board's Slack caption: the header line, and the gap list under it.

    ONE DEFINITION so the dry-run preview prints exactly what the room gets --
    a preview that assembles the message its own way is a preview of nothing.

    An empty list adds nothing at all, not a heading with a blank under it:
    a quiet stretch posts the board on its own (never post blank).
    """
    return (comment + "\n\n" + gap_list) if gap_list else comment


def _after_hours_slot(office, now: dt.datetime) -> bool:
    """Are we inside a fixed slot's grace window that falls after this
    office's field hours today, within RECAP_AFTER_MIN of their end?"""
    end = O.field_end(office, now)          # a holiday's own hours, or a day off, included
    if end is None:
        return False
    if _past_saturday_cap(now):
        # The 6pm Saturday cap is a stop, not a bell: no recap rides past it.
        return False
    eh, em = _hm(end)
    end_at = now.replace(hour=eh, minute=em, second=0, microsecond=0)
    if not (end_at < now <= end_at + dt.timedelta(minutes=RECAP_AFTER_MIN)):
        return False
    for text in _slots():
        h, m = _hm(text)
        slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if slot >= end_at and slot <= now <= slot + dt.timedelta(minutes=SLOT_GRACE_MIN):
            return True
    return False


# How long after the bell a set-time recap may still post. 9:00 after an 8:30
# end is the common case; an office ending at 7:00 does not get a 9:00 board
# two hours later.
RECAP_AFTER_MIN = 60


def _slot_due(last_posted: Optional[dt.datetime], now: dt.datetime,
              slots: Optional[List[str]] = None) -> bool:
    """Fixed times: due if we are just past a slot and have not posted since it."""
    for text in (_slots() if slots is None else slots):
        h, m = _hm(text)
        slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if slot <= now <= slot + dt.timedelta(minutes=SLOT_GRACE_MIN):
            return last_posted is None or last_posted < slot
    return False


# THE FINAL BOARD OF THE NIGHT, per destination (Roshan/Amin 2026-09-29: "a
# final disposition report at like 7pm every night, so we can have a full day
# to breakdown with the reps"). The approved JSON carries `final_at` ("19:00",
# the office's clock) beside `cadence_min`: the room keeps its interval boards
# during field hours AND gets one more at that time, even after the bell.
#
# Mon-Fri only. Saturday keeps Megan's 6pm stop (SAT_BOARD_STOP_HHMM) -- a
# final is still a board past it -- and Sunday is not a selling day. The
# relay is fresh until the agent's 21:30 window closes, so a final up to then
# draws the live day, not a leftover reading.
FINAL_KEY = "final_at"


def _final_slot(dest: Dict, now: dt.datetime, office=None) -> Optional[dt.datetime]:
    """Today's final-board moment for this room, or None if it has none.

    A room with its own `final_at` keeps it. A room WITHOUT one takes the
    office's day end (Megan 2026-10-08: "tie last call to each office's day
    end") -- weekdays from day_end, Saturday from sat_end when the office
    works Saturdays, never on Sunday -- so every room gets one final board
    with the last-call line, not just the handful with a set final time."""
    text = (dest.get(FINAL_KEY) or "").strip()
    if text:
        if now.weekday() >= 5:
            return None
        try:
            h, m = _hm(text)
        except Exception:  # noqa: BLE001 — a typo in the tab is no final, not a crash
            return None
        return now.replace(hour=h, minute=m, second=0, microsecond=0)
    once = O.extra_field_day(office, now) if office is not None else None
    if once:
        # A one-off field day (offices.EXTRA_FIELD_DAYS) ends when it says.
        text = once[1]
    elif office is None or now.weekday() == 6:
        return None
    elif now.weekday() == 5:
        if not getattr(office, "saturday", True):
            return None
        text = getattr(office, "sat_end", "") or ""
    else:
        text = getattr(office, "day_end", "") or ""
    try:
        h, m = _hm(text)
    except Exception:  # noqa: BLE001
        return None
    return now.replace(hour=h, minute=m, second=0, microsecond=0)


def final_due(dest: Dict, last_posted: Optional[dt.datetime],
              now: dt.datetime, office=None) -> bool:
    """Just past this room's final time, and nothing posted there since it."""
    slot = _final_slot(dest, now, office)
    if slot is None:
        return False
    if not (slot <= now <= slot + dt.timedelta(minutes=SLOT_GRACE_MIN)):
        return False
    return last_posted is None or last_posted < slot


def _parse_when(text: str) -> Optional[dt.datetime]:
    text = (text or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _received_at(text: str) -> Optional[dt.datetime]:
    """When the relay took this row in. None when it cannot be read.

    TWO FORMATS, BECAUSE THE SHEET WRITES ONE AND THE MACHINE WRITES THE
    OTHER. 'Received At' comes back from Sheets as 9/16/2026 16:58:01 and the
    machine's own clock column is ISO. Reading only ISO -- which is what the
    first version of this did -- makes every row unparseable, and with the
    staleness check below that silences EVERY office's board at once. Caught
    before it shipped, on 2026-09-16, by asking what the column actually
    contains rather than assuming.
    """
    text = (text or "").strip()
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _read_moment(now: dt.datetime, received: str,
                 clock: Optional[dt.datetime] = None) -> dt.datetime:
    """`now`, wound back to when these knocks were actually READ.

    A GAP IS MEASURED TO THE MOMENT WE LOOKED, NOT THE MOMENT WE SPEAK. The
    gap list used to be `now - last knock`, with `now` the instant the text
    went out. But the rows are a relay, and a relay has an age: Raf's 3:08 PM
    text on 2026-11-12 was built from knocks his machine read at 2:46 (SaraPlus
    was slow all day and each run on his Mac was taking over twenty minutes).
    So a rep who had knocked ONE minute before the read was texted to fifty
    people as "23 min", and 41 of his 53 reps landed between 22 and 28 --
    exactly the age of the data, not of anybody's break. Raf: "This is off.
    Not that many people on break when we look at telemapper."

    Up to STALE_MINUTES of age is allowed before a board is withheld, so up to
    that much was being added to every rep. Winding `now` back by the relay's
    age takes it off again: what is listed is who was idle WHEN WE LOOKED,
    which is the only thing the data can say.

    `received` is the row's 'Received At' -- the relay's clock, the same one
    _too_old reads against this machine's. Unreadable, in the future, or
    absurdly old means we do not know the age, and the old behaviour (measure
    to `now`) stands rather than guessing.
    """
    when = _received_at(received)
    if when is None:
        return now
    age = (clock or dt.datetime.now()) - when
    if age < dt.timedelta(0) or age > dt.timedelta(hours=6):
        return now
    return now - age


def _too_old(text: str) -> bool:
    """Is this reading too old to draw a board from?

    UNREADABLE MEANS CARRY ON, not stop. A format we cannot parse is our
    problem, and the cost of guessing wrong in each direction is not
    symmetric: posting a board that might be slightly old is recoverable, and
    silencing every office at once because of a date format is not. The
    quiet-machine nudge still reports a machine that has actually stopped.
    """
    when = _received_at(text)
    if when is None:
        return False
    return P.is_stale(when, minutes=STALE_MINUTES)


def _posted_map(cell: str) -> Dict[str, dt.datetime]:
    try:
        raw = json.loads(cell or "{}")
    except ValueError:
        return {}
    return {k: w for k, v in raw.items() if (w := _parse_when(v))}


def run(day: Optional[dt.date] = None, *, send: bool = False,
        only: Optional[str] = None, force: bool = False, log=print) -> Dict:
    from automations.recruiting_report.fill import open_by_key
    book = open_by_key(P.RELAY_SPREADSHEET_ID)
    try:
        tab = book.worksheet(KNOCKS_TAB)
    except Exception:  # noqa: BLE001
        log("no '%s' tab yet -- no office has relayed knocks" % KNOCKS_TAB)
        return {"posted": 0}

    approved = P.approved_knocks(book)
    # THE SAME BOARD, ALSO AS A TEXT (Megan 2026-09-15: "not instead- this is
    # in addition to"). Merged into the same destination list so cadence, the
    # due check, the per-destination markers and the one-room-failure-must-
    # not-cost-the-rest handling are the code that already exists.
    texts = P.approved_texts(book)
    can_text = _can_text()
    if texts and not can_text:
        # OUT LOUD. A machine that cannot text silently dropping every text
        # destination is a board somebody is waiting for that never arrives
        # and never errors.
        log("this machine cannot send iMessage, so %d office(s) with a text "
            "destination will get Slack only -- see gap_alerts.config."
            "TEXTING_MACHINES" % len(texts))
    day = day or dt.date.today()
    values = tab.get_all_values()
    posted_total = 0
    # Today's SaraPlus credit checks per office, read ONCE per run and only if
    # some board actually gets drawn (Raf 2026-11-06).
    credit_rows = None

    for i, row in enumerate(values[1:], start=2):
        row = list(row) + [""] * (KN_POSTED + 1 - len(row))
        key = (row[KN_OFFICE] or "").strip().lower()
        if only and key != only.strip().lower():
            continue
        if P._day_key(row[KN_DAY]) != day.isoformat():
            continue
        office = O.get(key)
        if not office or not O.is_enrolled(key):
            log("%-10s relayed knocks but is not enrolled -- ignored" % key)
            continue
        if key in BOARDS_OFF:
            log("%-10s board switched off (knocks_post.BOARDS_OFF) -- not posted"
                % key)
            continue

        # A BOARD BUILT ON FROZEN NUMBERS IS WORSE THAN NO BOARD.
        #
        # The row is the last thing that machine relayed, and nothing here
        # ever asked how old it was -- so an office whose agent had stopped
        # kept getting its last good reading re-rendered and re-sent, with a
        # fresh timestamp in the title every time. Confidently wrong, on a
        # cadence.
        #
        # Khalil Mansour, 2026-09-16: his agent died at 16:58 and his 5:12
        # board and 5:20 text both went out carrying 16:58's knocks. Nobody
        # reading them could have known.
        #
        # THE QUIET-MACHINE NUDGE ALREADY COVERS THE GAP, so stopping here
        # loses nobody any visibility -- it only stops us asserting a number
        # we cannot stand behind. The agent relays every couple of minutes,
        # so anything this old means it is not running at all.
        if _too_old(row[KN_RECEIVED]) and not _after_hours_slot(office, _office_now(office)):
            # A recap after the bell draws from the last relay of the day:
            # the office's machine stops sweeping at their end time, so at
            # 9:00 a 30-minute-old reading is the whole day, not a stale one.
            log("%-10s last relayed at %s -- too old to post a board from"
                % (key, row[KN_RECEIVED] or "?"))
            continue

        dests = list(approved.get(key) or [])
        if can_text:
            # A TEXT FOLLOWS THE BOARD IT IS A COPY OF. The form never asks a
            # cadence for a group chat -- it is the same board, "as well as"
            # Slack, not a separate schedule -- so these arrive with none.
            # Zero is NOT "no cadence" here: it means the fixed 2:00/5:15/9:00
            # slots, so Carlos's group got one text at 14:05 because that
            # happened to be just past a slot, and his second campaign,
            # approved at 14:50, would have sent nothing until 17:15
            # (2026-09-15).
            beat = next((int(d.get("cadence_min") or 0) for d in dests
                         if int(d.get("cadence_min") or 0) > 0), 0)
            for t in boards_for_texts(texts.get(key)):
                t = dict(t)
                if int(t.get("cadence_min") or 0) <= 0 and beat:
                    t["cadence_min"] = beat
                dests.append(t)
        dests = _apply_set_times(key, dests, _office_now(office))
        if not dests:
            log("%-10s %s rep row(s) relayed, but no knocks destination is "
                "approved yet" % (key, row[KN_COUNT] or "?"))
            continue

        now = _office_now(office)
        if O.closed_day(office, now) and not force:
            # The owner told Lucy they are off today (Holiday Hours). No
            # board, no set-time board, no final -- even if somebody knocks.
            log("%-10s off today (the owner's holiday answer) -- nothing posts" % key)
            continue
        # When these knocks were read, on the office's clock. Every gap list
        # below is measured to THIS, never to `now` (see _read_moment).
        gap_now = _read_moment(now, row[KN_RECEIVED])
        # THE END-OF-DAY RECAP. An office on set times (2:00 / 5:15 / 9:00)
        # picked 9:00 as the day's last look, and for most of them it falls
        # AFTER their field hours -- Colten ends at 8:30 and his 9:00 board
        # never posted (2026-09-22: "outside field hours (Tue 21:12 their
        # time)"). A slot the office chose is not a board nobody asked for,
        # so a fixed-time destination may post within the slot's grace
        # after hours; a cadence destination still stops at the bell.
        recap = ((any(int(d.get("cadence_min") or 0) == 0 and "times" not in d
                      for d in dests)
                  and _after_hours_slot(office, now))
                 or (_set_time_now(dests, now) and not _past_saturday_cap(now)))
        # A room's own final board may post after the bell too -- but ONLY
        # that room: the rest of the office's rooms still stop at the bell.
        last = _posted_map(row[KN_POSTED])
        finals = [d for d in dests
                  if final_due(d, last.get(d["channel_id"]), now, office)]
        after_bell = not in_field_hours(office, now)
        if after_bell and finals and not recap and not force:
            dests = finals
        if not force and after_bell and not recap and not finals:
            log("%-10s outside field hours (%s their time)"
                % (key, now.strftime("%a %H:%M")))
            continue

        try:
            raw = json.loads(row[KN_ROWS] or "[]")
        except ValueError:
            log("%-10s knocks could not be read -- skipping" % key)
            continue

        try:
            tracker = json.loads(row[KN_TRACKER] or "[]")
        except ValueError:
            tracker = []
        raw, tracker = shift_ov_clock(office, raw, tracker, now)
        rows_for_board = M.to_rows(raw, tracker)
        if not rows_for_board:
            log("%-10s relayed nothing to draw yet today" % key)
            continue
        posted_at = _posted_map(row[KN_POSTED])

        due = [d for d in dests
               if force or is_due(d, posted_at.get(d["channel_id"]), now, office)]
        if not due:
            log("%-10s %d rep(s) -- nothing due" % (key, len(rows_for_board)))
            continue

        # THE ROWS MUST BE THE CAMPAIGN THIS OFFICE IS ENROLLED AS. A pin can
        # fail to take and still serve a grid -- Calvin's board came back
        # Box-shaped under an ENERGYWELL heading and published, and nobody
        # reading it could have told (2026-09-02).
        # THE RELAYED GRID, NOT THE MAPPED ROWS. to_rows() normalises a
        # campaign's own columns into the shared board vocabulary -- B2B
        # AT&T's "corp/franchise - no opp" becomes "Sale" and
        # "Talked To - Not Interested" -- so by then the very thing that
        # identifies a campaign is gone. Checking the mapped rows refused
        # Carlos's B2B AT&T board on 2026-09-15 with "none of the campaign
        # signatures we know", while the grid his machine actually sent
        # carried the signature perfectly. It passed for Box only by luck.
        why = campaign_guard.check(getattr(office, "campaign", "") or "", raw)
        if why:
            log("%-10s NOT DRAWN — %s" % (key, why))
            if not _said_already("withheld", key, day, why):
                try:
                    from automations.icd_alerts import post as _P
                    # THE OFFICE KEY, not just the label. Two campaigns on one
                    # machine share a label -- "carlos's Local Office" was
                    # posted for both, and nobody reading it could tell which
                    # one was withheld.
                    _P._slack(O.OPS_CHANNEL,
                              ":rotating_light: *%s* (`%s`) — knocks board "
                              "withheld.\n> %s" % (office.label, key, why))
                except Exception:  # noqa: BLE001
                    pass
            continue

        if credit_rows is None:
            credit_rows = _relay_rows(book, day, log)
        credit = credit_checks_for(office, credit_rows.get(key),
                                   rows_for_board, credit_rows.get("", {}))
        # SPECTRUM ON THE SAME BOARD, and on the gap list (Raf 2027-01-01:
        # "yes, lets add spectrum reps on the 15minute gap list").
        drawn, title, credit = _with_spectrum(office, rows_for_board, day, credit,
                                              log, now=now)
        boards, shape = _render(office, drawn, day, now,
                                credit_checks=credit, title=title)
        log("%-10s %d rep(s), %s board -> %s"
            % (key, len(drawn), shape,
               ", ".join(d.get("channel_name") or d["channel_id"] for d in due)))

        # THE CAPTIONS, BEFORE ANYTHING IS SENT, so a dry run can print the
        # exact message each room would get. `remember=send` is the reason
        # this is safe to do twice: a preview must not consume the ⏰ state
        # and leave the next real list with nothing marked as newly over.
        #
        # KNOWN AND SMALL: on a real send the names are recorded here, before
        # the upload is known to have worked, so a room whose post then fails
        # gets its retry list an hour later with those names no longer marked
        # as newly over. The iMessage leg has always had the same shape. The
        # HOUR is not lost that way -- that marker is stamped only after a
        # post succeeds, below -- so the retry still happens.
        comment = _comment(office, rows_for_board, now)
        captions, listed_gaps = {}, {}
        for d in due:
            cid = d["channel_id"]
            if P.is_text_dest(cid):
                continue
            # `force` overrides the CLOCK only, never the opt-in -- see
            # wants_gaps. A preview has to show the room its own message.
            if wants_gaps(d) and (
                    force or gaps_due(d, posted_at.get(_gaps_marker(cid)),
                                      posted_at.get(cid), now)):
                listed_gaps[cid] = _gaps_text(office, drawn, gap_now,
                                              dest=cid, slack=True,
                                              remember=send)
            if final_due(d, posted_at.get(cid), now, office):
                head = _final_comment(now)
                last_call = _last_call(office, drawn, now)
                if last_call:
                    head = head + "\n" + last_call
            else:
                head = comment
            captions[cid] = caption_for(head, listed_gaps.get(cid, ""))

        if not send:
            for d in due:
                cid = d["channel_id"]
                if P.is_text_dest(cid):
                    if not board_rides(d, posted_at.get(_board_marker(cid)), now):
                        g = _gaps_text(office, drawn, gap_now, dest=cid,
                                       remember=False)
                        log("%-10s %s would get the gap list alone (board every %s min):\n%s\n"
                            % (key, d.get("channel_name") or cid, d.get("board_min"),
                               g or "(nobody over the line -- nothing sent)"))
                    continue
                log("%-10s %s would read:\n%s\n"
                    % (key, d.get("channel_name") or cid, captions[cid]))
            continue

        for d in due:
            try:
                if P.is_text_dest(d["channel_id"]):
                    cid = d["channel_id"]
                    if not board_rides(d, posted_at.get(_board_marker(cid)), now):
                        # THE LIST ALONE, no picture, on this tick. A quiet
                        # stretch sends nothing and still spends the tick.
                        g = _gaps_text(office, drawn, gap_now, dest=cid)
                        if g:
                            from automations.b2b_dispositions import text_post as tp
                            tp.send_text_to_group(
                                d.get("group") or d.get("channel_name") or "",
                                g, dry_run=False, dest=d)
                            _text_worked(key, d.get("channel_name") or cid)
                            posted_total += 1
                        else:
                            log("%-10s %s: nobody over the line -- no text this tick"
                                % (key, d.get("channel_name") or cid))
                        posted_at[cid] = now
                        continue
                    # THE DEST, not just its name: a participant-pinned group
                    # cannot be found by name at all (its members rename it
                    # hourly), and `dest=` keys the ⏰ state on the stable
                    # address rather than a name that churns.
                    # NO LAST-CALL LINE IN A TEXT (Megan 2026-10-08, seeing
                    # Valeria's 6:30 text: "should only be going in slack -
                    # not in texts"). The texts stay the board and the gap
                    # list; the last call rides the Slack caption only.
                    body = ("" if key in NO_GAP_LIST_IN_TEXTS else
                            _gaps_text(office, drawn, gap_now,
                                       dest=d["channel_id"]))
                    _text(d, boards, body)
                    _text_worked(key, d.get("channel_name") or cid)
                    # When the picture last went to this group. Read only by
                    # board_rides() for a group with board_min; harmless
                    # bookkeeping for the rest.
                    posted_at[_board_marker(cid)] = now
                else:
                    _upload(d["channel_id"], boards,
                            captions[d["channel_id"]], office=key)
                posted_at[d["channel_id"]] = now
                # THE HOUR IS SPENT ONLY ON A LIST THAT ACTUALLY WENT OUT. A
                # room that failed, or one where nobody was over the line,
                # gets its list on the next board rather than waiting another
                # hour for a message that was never sent.
                if listed_gaps.get(d["channel_id"]):
                    posted_at[_gaps_marker(d["channel_id"])] = now
                posted_total += 1
            except Exception as e:  # noqa: BLE001 — one room must not cost the rest
                where = d.get("channel_name") or d["channel_id"]
                log("%-10s FAILED to post to %s: %s: %s"
                    % (key, where, type(e).__name__, str(e)[:120]))
                again = (_text_alert_due(key, where)
                         if P.is_text_dest(d["channel_id"]) else None)
                if again:
                    # A GROUP NAME IS THE ONE THING NOBODY CAN CHECK FOR THEM.
                    # It is typed on a form, it cannot be verified from the
                    # machine that approves it, and a near-miss delivers
                    # nothing. So this goes where a person will see it rather
                    # than into a log.
                    msg = _text_failed_msg(office.label, where, d, e,
                                           still=(again == "still"))
                    try:
                        P._slack(O.OPS_CHANNEL, msg)
                    except Exception:  # noqa: BLE001
                        pass
                    # AND TO THE PEOPLE WHO CAN FIX IT (Megan 2026-10-10, on
                    # Jenny's FIGSPIRE A-TEAM going dark: "should also be
                    # being sent in a DM with Jenny/Eve/Megan not just into
                    # the corrections channel"). Only the owner knows whether
                    # people left the group on purpose, and the channel is
                    # not a place they read.
                    P.dm_office_people(key, msg, log=log)
        tab.update_cell(i, KN_POSTED + 1, json.dumps(
            {k: v.isoformat(timespec="seconds") for k, v in posted_at.items()}))

    if not send:
        log("\nDRY RUN -- nothing posted and nothing recorded.")
    return {"posted": posted_total}


def _text_failed_msg(label: str, where: str, dest: Dict, err: Exception,
                     still: bool = False) -> str:
    """What the channel and the owner's DM say when a group text fails.

    THE WHOLE REASON, NOT ITS FIRST 200 CHARACTERS. Jenny's 2026-10-10 alert
    was cut off at "The display name is de" -- mid-word, in the one sentence
    that said what was NOT the cause.

    THE FIX DEPENDS ON HOW THE GROUP IS FOUND. A group pinned to its people
    never reads its name, so "check the group name" sends somebody hunting a
    typo that cannot matter. For those the cause is membership: somebody
    removed Lucy or the pinned numbers, and either they go back in, or we
    re-pin to who is in it now (`P.set_text_handles`).
    """
    if dest.get("require_handles"):
        fix = ("If those people were taken out on purpose, tell us who "
               "should get the board now and we'll re-point it. Otherwise, "
               "add them (and Lucy) back to the group.")
    else:
        fix = "Check the group name is exactly right and that Lucy is in the chat."
    # THE REPEAT SAYS IT IS A REPEAT. "Could not text" a second time reads as
    # a second problem; "still" says it is the first one, not fixed.
    opened = ("*Still* could not text their board to" if still
              else "could not text their board to")
    return (":speech_balloon: *%s* — %s "
            "\u201c%s\u201d.\n> %s\n> Their Slack channels are unaffected. %s"
            % (label, opened, where, str(err)[:600], fix))


# A GROUP TEXT THAT STAYS BROKEN IS SAID AGAIN, on the quiet-computer clock.
#
# This alert used to be once a day per group (_said_already). Megan,
# 2026-11-11, after Natalia's false alarm: "this should alert just like their
# 'down' relay machine" -- because once-a-day meant one blip at 5:59 PM spent
# the day's only alert, and texts really stopping at 7 would have said nothing.
# So it follows warn_quiet's rule: said when it breaks, then again every
# NUDGE_STILL_QUIET_MIN while it is STILL broken -- about three times across a
# selling day, not once and not every two minutes.
TEXT_ALERTS_FILE = ".text_alerts.json"


def _text_alerts() -> Dict:
    try:
        return json.loads((OUT_DIR / TEXT_ALERTS_FILE).read_text())
    except (OSError, ValueError):
        return {}


def _text_alerts_save(data: Dict) -> None:
    try:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / TEXT_ALERTS_FILE).write_text(json.dumps(data))
    except OSError:
        pass


def _text_alert_due(key: str, where: str,
                    now: Optional[dt.datetime] = None) -> Optional[str]:
    """A text to this group just failed. Say so? 'first', 'still', or None.

    'first'  nothing has been said about this group since it last worked.
    'still'  it was said, it has not worked since, and NUDGE_STILL_QUIET_MIN
             has gone by -- the same wait the quiet-computer nudge uses.
    None     it was said recently enough; the poster runs every two minutes
             and an alert with no memory is a flood.

    Best effort, like _said_already: failing to remember must never stop the
    boards, so anything going wrong here answers 'first' (say it) rather than
    swallowing a real failure.
    """
    now = now or dt.datetime.now()
    try:
        data = _text_alerts()
        slot = "%s|%s" % (key, where)
        was = data.get(slot) or {}
        last = None
        try:
            last = dt.datetime.fromisoformat(was.get("alerted") or "")
        except ValueError:
            last = None
        since = (now - last) if last else None
        if last is None:
            verdict = "first"
        elif was.get("ok"):
            # It worked in between, so this is a NEW break and gets said --
            # but not inside half an hour of the last one: a group that
            # flickers on and off every tick must not page its owner every
            # tick. NUDGE_REPEAT_MIN is the floor warn_quiet already uses.
            if since < dt.timedelta(minutes=P.NUDGE_REPEAT_MIN):
                return None
            verdict = "first"
        elif since >= dt.timedelta(minutes=P.NUDGE_STILL_QUIET_MIN):
            verdict = "still"
        else:
            return None
        # Entries older than two days are not worth carrying.
        keep = {}
        for k, v in data.items():
            try:
                if (now - dt.datetime.fromisoformat(v.get("alerted") or "")
                        ) < dt.timedelta(days=2):
                    keep[k] = v
            except (ValueError, AttributeError):
                continue
        keep[slot] = {"alerted": now.isoformat(timespec="seconds")}
        _text_alerts_save(keep)
        return verdict
    except Exception:  # noqa: BLE001
        return "first"


def _text_worked(key: str, where: str) -> None:
    """A text to this group went out: whatever was wrong is over.

    Marked, not forgotten: "it worked since" is what makes the NEXT failure a
    fresh 'first' and not a 'still' four hours after a blip nobody remembers,
    and the time of the last alert is what stops a flickering group paging
    its owner every tick.
    """
    try:
        data = _text_alerts()
        was = data.get("%s|%s" % (key, where))
        if was and not was.get("ok"):
            was["ok"] = True
            _text_alerts_save(data)
    except Exception:  # noqa: BLE001
        pass


def _said_already(kind: str, key: str, day: dt.date, detail: str) -> bool:
    """Has this exact complaint already gone to the channel today?

    THE POSTER RUNS EVERY TWO MINUTES. An alert with no memory is not an
    alert, it is a flood: one withheld board put the same paragraph into
    #claudecorrections dozens of times on 2026-09-15 and buried everything
    else in the channel. Keyed on the DETAIL as well as the office, so a
    second, different problem still gets through.

    Best effort -- failing to remember must never stop the work.
    """
    import hashlib
    try:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / ".said.json"
        try:
            seen = json.loads(path.read_text())
        except (OSError, ValueError):
            seen = {}
        stamp = "%s|%s|%s|%s" % (
            kind, key, day.isoformat(),
            hashlib.sha1(detail.encode("utf-8", "replace")).hexdigest()[:12])
        if seen.get(stamp):
            return True
        # Yesterday's entries are not worth carrying.
        seen = {k: v for k, v in seen.items() if day.isoformat() in k}
        seen[stamp] = True
        path.write_text(json.dumps(seen))
        return False
    except Exception:  # noqa: BLE001
        return False


# WHAT A CAMPAIGN IS CALLED ON A BOARD. Named here rather than derived from
# the sign-up form's wording: splitting "AT&T Fiber — Internet & Phones" on
# the dash gives "Internet & Phones", which tells a reader nothing and is not
# what anybody calls it. The form's labels are written for an owner choosing
# from a list; a header beside a date needs the name people say out loud.
BOARD_CAMPAIGN_NAME = {
    "att": "AT&T Fiber",
    "nds": "NDS",
    "energy": "Energy Wells",
    "b2b_att": "B2B AT&T",
    "b2b_box": "B2B Box",
    "verizon": "Verizon Wireless",
}


def _board_title(office) -> str:
    """The office, and WHICH CAMPAIGN this board is (Megan 2026-09-15: "we
    also need the campaign listed in the header box in case an ICD is getting
    multiples").

    Carlos runs two campaigns off one Mac mini and both boards land in
    #a-players-b2b. Titled by office alone they are two pictures with the same
    heading and different numbers, and the only way to tell them apart is to
    know his rep lists by heart.

    ALWAYS, not only when an office has two. A board that names its campaign
    only sometimes is one you have to check the absence of -- and the office
    that gains a second campaign tomorrow is the one whose old boards are
    already in the scrollback, unlabelled.
    """
    label = getattr(office, "label", "") or getattr(office, "key", "")
    campaign = (getattr(office, "campaign", "") or "").strip().lower()
    short = BOARD_CAMPAIGN_NAME.get(campaign, "")
    # Not the campaign the office is enrolled as (Aya, 2026-12-28:
    # twelve T-Mobile reps under "AT&T FIBER").
    from automations.icd_alerts import config as CFG
    if CFG.also_knocks({"office_key": getattr(office, "key", "")}):
        short = "T-Mobile"          # the name Eve wants on it (12/28)
    # NOT TWICE (Megan 2026-11-15): an office whose own label already names
    # the campaign ("Jamis's Local Office (B2B — AT&T)") was drawn as
    # "... (B2B — AT&T) (B2B AT&T)". Every word of the tag already in the
    # label = the label already says it.
    if short:
        import re as _re
        _words = lambda t: set(_re.findall(r"[a-z0-9&]+", t.lower()))
        if _words(short) <= _words(label):
            return label
    return "%s (%s)" % (label, short) if short else label


def _relay_rows(book, day: dt.date, log=print) -> Dict:
    """{office key: today's 'ICD Relay' row} plus {"": name fixes}. {} on a
    failed read -- the board then draws without the column, never fails."""
    try:
        tab = book.worksheet(P.RELAY_TAB)
        out = {(r[P.COL_OFFICE] or "").strip().lower(): r
               for _, r in P._rows_for(day, tab)}
        out[""] = P.RN.load(book)
        return out
    except Exception as e:  # noqa: BLE001 -- a column never costs the board
        log("credit checks not read (%s: %s) -- boards draw without them"
            % (type(e).__name__, str(e)[:120]))
        return {}


def credit_checks_for(office, relay_row, knock_rows: List[Dict],
                      name_fixes=None) -> Optional[Dict[str, int]]:
    """{rep name as the BOARD spells it: credit checks today}, or None when
    this office has no SaraPlus read to show (Box / Energy campaigns, or no
    relay row today) -- None leaves the column off the board entirely.

    Raf 2026-11-06: "can we add total amount of credit checks on this
    report? ... obviously only people with LUCYECO". The count is the same
    one the :mag: ping posts: the Records cell, or -- for an office on the
    three-tier alerts, where Records means "on the tablet" -- each rep's
    'Credit Checked'. SaraPlus spells reps its own way, so each is matched to
    a knocks row the way the headcount block matches them (post._same_rep,
    after the office's Rep Name Fixes); a rep with no match keeps their
    SaraPlus name, which still counts in the office TOTAL."""
    from automations.icd_alerts import config as CFG, rep_names as RN
    from automations.total_knocks import pull as TP
    key = getattr(office, "key", "") or ""
    campaign = (getattr(office, "campaign", "") or "att").strip().lower()
    if campaign in CFG.NO_SARAPLUS or not relay_row:
        return None
    row = list(relay_row) + [""] * (P.COL_SALES + 1 - len(relay_row))
    if CFG.credit_tiers_wanted(key):
        sales = P._loads(row[P.COL_SALES]) or {}
        counts = {r: int((m or {}).get("Credit Checked", 0) or 0)
                  for r, m in sales.items() if isinstance(m, dict)}
    else:
        counts = {r: int(n or 0)
                  for r, n in (P._loads(row[P.COL_RECORDS]) or {}).items()}
    # NOT ONE CHECK YET = NO COLUMN, never a column of zeros. An office whose
    # SaraPlus read is failing relays an empty cell too, and a board of 0s
    # would state a zero we never proved [[feedback_empty_means_proven_zero]].
    # The column appears with the day's first credit check.
    if not any(counts.values()):
        return None
    show = RN.resolver(name_fixes or {}, key) or (lambda n: n)
    board = {}
    for r in knock_rows or []:
        name = str(r.get(TP.COL_REP, "") or "").strip()
        if P._rep_key(name):
            board.setdefault(P._rep_key(name), name)
    out: Dict[str, int] = {}
    for rep, n in counts.items():
        if not n:
            continue
        hit = ""
        for k in sorted({P._rep_key(rep), P._rep_key(show(rep))} - {""}):
            hit = P._same_rep(k, board)
            if hit:
                break
        name = board[hit] if hit else show(rep)
        out[name] = out.get(name, 0) + n
    return out


def _with_spectrum(office, rows: List[Dict], day: dt.date, credit, log=print,
                   now: Optional[dt.datetime] = None):
    """(rows to draw, board title, credit checks) with the office's Spectrum
    reps added. Any other office, or Spectrum unreadable: exactly what came
    in, under the usual title -- so the title always says what is counted."""
    from automations.spectrum_knocks import combine as SC
    title = _board_title(office)
    if not SC.wanted(getattr(office, "key", "")):
        return rows, title, credit
    spectrum = SC.load(day, log)
    if spectrum is None:
        return rows, title, credit
    for r in spectrum:
        # When Spectrum was READ, on the office's clock: its gaps are measured
        # to that, not to the AT&T relay's moment (see _read_moment).
        read_at = r.pop("_read_at", None)
        if read_at and now:
            r["_as_of"] = now - max(dt.datetime.now() - read_at, dt.timedelta(0))
    rows, only = SC.combine(rows, spectrum, _teams_for(office, day))
    if credit is not None:
        # SaraPlus is AT&T's: a Spectrum rep's cell is blank, not a 0.
        credit = {**{n: None for n in only}, **credit}
    return rows, "%s (%s)" % (getattr(office, "label", "") or office.key, SC.TITLE), credit


def _render(office, rows: List[Dict], day: dt.date, now: dt.datetime,
            credit_checks: Optional[Dict[str, int]] = None, title: str = ""):
    """The office's board(s), through the SAME renderer every other office
    uses -- ([paths], shape).

    render_knocks_boards picks the board off the row SHAPE: fiber gets the
    Talk-To split and the rate columns, wireless gets its own flatter one plus
    a Time Gaps twin, Energy Wells gets VL and Presentation. Drawing our own
    card here instead would mean an ICD's board quietly diverging from
    everyone else's the first time a column was added -- and a column IS added
    every few weeks.
    """
    from automations.total_knocks import render as knocks_render
    from automations.icd_alerts import chan
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_dir = OUT_DIR / office.key
    # Chan's LAST week, so a rep is always reading their day against a pace.
    # His same-day line is impossible here -- the numbers come off the office's
    # own laptop, which cannot see his office -- and no comparison is not a
    # failed board, so this is allowed to come back empty.
    compare = chan.comparison_for(day, log=lambda *_: None)
    return knocks_render.render_knocks_boards(
        day, rows=rows, out_dir=out_dir,
        title_suffix=title or _board_title(office),
        extra_totals=[compare] if compare else None,
        # First knock goes green against THIS office's start time on THIS day.
        # The flat 1:30 PM target greened every Saturday first-knock on every
        # board, because no office starts at 1:30 on a Saturday.
        first_knock_green_at=knocks_render.first_knock_target(office, day),
        # Broken up by team, like his gap_alerts / knocks_intraday boards
        # (Raf 2026-11-05: "Team knocks not displaying ... can we get the
        # team version please?"). This path never passed teams, so the board
        # off his own Lucy came out flat. for_office is keyed by OWNER name
        # and returns None for every office without a sales board -> those
        # boards are untouched. Fail-soft: no board read = ungrouped board.
        teams=_teams_for(office, day),
        credit_checks=credit_checks,
        date_text="%s · %s" % (day.strftime("%a %m/%d"), _clock(now)))


def _teams_for(office, day: dt.date):
    """The office's rep -> team book, or None (never raises)."""
    try:
        from automations.weekly_knock_dispositions import teams as TEAMS
        return TEAMS.for_office(getattr(office, "owner", "") or "", day)
    except Exception:  # noqa: BLE001 -- a team split never costs the board
        return None


def _clock(now: dt.datetime) -> str:
    """'8:05 PM'. Built by hand, NOT with %-I: that is a GNU extension which
    does not exist on Windows, and this repo's rule is that every report runs
    on both."""
    hour = now.hour % 12 or 12
    return "%d:%02d %s" % (hour, now.minute, "AM" if now.hour < 12 else "PM")


def _card_title() -> str:
    """"Knocks & Dispositions" -- taken from gap_alerts rather than retyped, so
    Raf's board and an ICD's cannot end up with two different names for the
    same report."""
    try:
        from automations.gap_alerts.config import CARD_TITLE
    except Exception:  # noqa: BLE001
        CARD_TITLE = "KNOCKS & DISPOSITIONS"
    return CARD_TITLE.title()


# THE BOARDS GO IN THE ROOM, ONE POST EACH (Megan 2026-09-24: "people don't
# like this where the knock boards are in the thread ... make it post each one
# as a new post like it was").
#
# They were threaded for a day -- one dated header per office, each board a
# reply under it -- to stop a 30-minute cadence burying an office's own
# conversation (2026-09-23). The rooms did not want it: a board inside a thread
# is a board people have to go looking for, and these are glanced at, not read.
#
# RAF'S IS DIFFERENT AND STAYS THREADED. gap_alerts keeps its parent and its
# per-board replies in #alphalete-lvl1-chat -- that room asked for it, it
# predates this, and nothing here touches it.


def _comment(office, rows: List[Dict], now: dt.datetime) -> str:
    """THE SAME HEADER RAF'S BOARD CARRIES (Megan 2026-09-12).

    Taken from gap_alerts rather than retyped, so the two cannot drift: one
    board in two rooms with two different headers is the kind of difference
    somebody has to explain.

    No office name, and no rep/knock summary. Raf's has neither -- the channel
    IS the office, so naming it in the header is telling a room whose room it
    is, and the counts are in the image directly beneath.
    """
    key = getattr(office, "key", "") or ""
    if key in BOARD_TITLE:
        return "*%s — %s*" % (BOARD_TITLE[key], _clock(now))
    prefix = TITLE_PREFIX.get(key, "")
    return "*%s%s — %s*  ·  ranked by total knocks" % (
        (prefix + " ") if prefix else "", _card_title(), _clock(now))


def _final_comment(now: dt.datetime) -> str:
    """The same header, said to be the day's last one -- so the room knows
    this is the board to break the day down from, not another hourly."""
    return "*Final %s — %s*  ·  ranked by total knocks" % (_card_title(),
                                                           _clock(now))


# LAST CALL (Megan 2026-10-07, "do 7"): the day's final board carries one
# more sentence -- whoever is still off the doors, told to finish strong.
LAST_CALL_LINES = (
    "Last call 🔔 {names} still off the doors — finish strong, ¡dale! 🚪💰",
    "Final stretch 🏁 {names} — no doors in a bit. Close it out, ¡vamos! 🚪",
    "Last call 🔔 {names}: the day's not over till the board says so 📋 Finish strong 💪",
    "Last call 🔔 {names} — mood says stop, plan says finish 🚪💰 #FYMFTP",
    "Last call 🔔 {names} — finish strong. The work works 💪🚪",
    "Last call 🔔 {names} — obsessed finishes strong 💪🚪 #BOBA",
    "Last call 🔔 {names} — one more door. Then one more 🚪💪",
    "Last call 🔔 {names} — success is your duty. Finish it 💪🚪",
    "Last call 🔔 {names} — massive action till the bell, ¡dale! 🚪💰",
    "Last call 🔔 {names} — win the day, then do it again tomorrow 💪🚪",
    "Last call 🔔 {names} — nobody's forcing you to stop. Persistence 🚪💪",
    "Last call 🔔 {names} — go take some souls before the bell 🚪🔥",
    "Last call 🔔 {names} — we reap if we don't give up 🚪💰",
    "Last call 🔔 {names} — lose small or win big? 🚪💰",
    "Last call 🔔 {names} — prioritize future success. One more door 🚪💰",
)
LAST_CALL_ALL = (
    "Last call 🔔 Everybody's knocking — finish strong, ¡dale! 🚪💰",
    "Final stretch 🏁 Nobody off the doors — close it out, ¡vamos! 🔥",
    "Last call 🔔 Everybody still out there 💪 That's the plan. #FYMFTP",
    "Last call 🔔 Everybody's still knocking. The work works 💪",
    "Last call 🔔 Everybody still knocking. Obsessed, not average 🔥 #BOBA",
    "Last call 🔔 One more door. Then one more 🚪💪",
    "Last call 🔔 Win the day, then do it again tomorrow 💪🔥",
    "Last call 🔔 Nobody's forcing you to stop. Persistence 💪🔥",
    "Last call 🔔 Everybody's out there taking souls 🔥 Finish it",
    "Last call 🔔 We reap if we don't give up 💰🔥",
    "Last call 🔔 Lose small or win big? 💰🔥",
    "Last call 🔔 Everybody's honoring the partnership 🤝 Finish strong 💪",
)
# The same for a business office: storefronts and owners, not doors.
LAST_CALL_B2B_LINES = (
    "Last call 🔔 {names} — time for one more business before the day's out. Finish strong, ¡dale! 🏢💰",
    "Final stretch 🏁 {names} — one more owner before the day's out. Close it out, ¡vamos! 💼",
    "Last call 🔔 {names} — mood says stop, plan says one more 🏢💰 #FYMFTP",
    "Last call 🔔 {names} — one more walk-in. The work works 💪🏢",
    "Last call 🔔 {names} — obsessed finishes strong 💪🏢 #BOBA",
    "Last call 🔔 {names} — one more business. Then one more 🏢💪",
    "Last call 🔔 {names} — success is your duty. Finish it 💪🏢",
    "Last call 🔔 {names} — massive action till the bell, ¡dale! 🏢💰",
    "Last call 🔔 {names} — nobody's forcing you to stop. Persistence 🏢💪",
    "Last call 🔔 {names} — go take some souls before the bell 🏢🔥",
    "Last call 🔔 {names} — we reap if we don't give up 🏢💰",
    "Last call 🔔 {names} — lose small or win big? 🏢💰",
    "Last call 🔔 {names} — prioritize future success. One more business 🏢💰",
)
LAST_CALL_B2B_ALL = (
    "Last call 🔔 Everybody's still walking in — finish strong, ¡dale! 🏢💰",
    "Final stretch 🏁 Nobody's parked — close it out, ¡vamos! 🔥",
    "Last call 🔔 One more business. Then one more 🏢💪",
)


def _last_call(office, rows: List[Dict], now: dt.datetime) -> str:
    """One sentence for the final board: the reps over the gap line right now,
    or a clean 'everybody's knocking' when nobody is."""
    try:
        from automations.gap_alerts import config as gc
        from automations.shared.sale_hype import _first
    except Exception:  # noqa: BLE001
        return ""
    names = []
    from automations.shared import gap_clock
    sales = gap_clock.sale_minutes([getattr(office, "key", "") or "?"])
    for r in rows or []:
        name = str(r.get("Rep") or "").strip()
        last = str(r.get("Last Knock") or "").strip()
        if not name or not last:
            continue
        mins = _minutes_since(last, now)
        if mins is not None:
            mins = gap_clock.restarted(name, mins, sales)
        if mins is not None and mins >= gc.GAP_THRESHOLD_MIN:
            names.append((mins, _first(name) or name))
    seed = "lastcall|%s|%s" % (getattr(office, "key", "") or "-", now.date().isoformat())
    import zlib
    try:
        from automations.icd_alerts import gap_callouts as G
        b2b = G.is_b2b(getattr(office, "campaign", None))
    except Exception:  # noqa: BLE001
        b2b = False
    pool_all = LAST_CALL_B2B_ALL if b2b else LAST_CALL_ALL
    pool = LAST_CALL_B2B_LINES if b2b else LAST_CALL_LINES
    # IN SEASON the last call says so (door rooms): always on the holiday
    # itself, some days around it. Dates and lines: shared.sale_hype.
    if not b2b:
        try:
            from automations.shared import sale_hype as _H
            pool_all = _H.season_once_a_day("last_call_all", now.date(), seed) or pool_all
            pool = _H.season_once_a_day("last_call", now.date(), seed) or pool
        except Exception:  # noqa: BLE001 -- the season never costs a last call
            pass
    if not names:
        return pool_all[zlib.crc32(seed.encode("utf-8")) % len(pool_all)]
    names.sort(key=lambda x: -x[0])
    firsts = []
    for _, f in names:
        if f not in firsts:
            firsts.append(f)
    joined = firsts[0] if len(firsts) == 1 else ", ".join(firsts[:-1]) + " and " + firsts[-1]
    return pool[zlib.crc32(seed.encode("utf-8")) % len(pool)].format(names=joined)


def _gaps_text(office, rows: List[Dict], now: dt.datetime, *,
               dest: str = "", slack: bool = False,
               remember: bool = True) -> str:
    """The gap list Raf's texts carry, for an ICD's own reps.

    Megan 2026-09-15, looking at Carlos's first text beside Raf's: "we're
    missing this part on these texts though". A board photo on a phone is a
    wall of small numbers; the list above it is the part somebody acts on, and
    it is the whole reason these go out as texts rather than sitting in Slack.

    BUILT FROM THE BOARD'S OWN ROWS, not a second read. Every rep's last knock
    is already on the row being drawn, so the minutes are arithmetic we
    already have -- and a separate pull could disagree with the picture
    directly beneath it.

    Formatted by gap_alerts.gap_text so an ICD's text and Raf's are the same
    message: longest gap first, "min" not "minutes", the clock on whoever is
    newly over. `slack` bolds the heading -- in a channel it is a heading
    above a picture and reads as one; in a text there is no markup to speak.

    `dest` is the room this list is for, and it keys the ⏰ state (see
    _previous_gaps). `remember=False` builds the list without recording it,
    which is what a preview needs.
    """
    try:
        from automations.gap_alerts import config as gc
        from automations.gap_alerts.run import gap_text
    except Exception:  # noqa: BLE001 — a missing list must not cost the board
        return ""

    gaps = []
    key = getattr(office, "key", "") or "?"
    from automations.shared import gap_clock
    sales = gap_clock.sale_minutes([key])       # a sale restarts the clock
    for r in rows:
        name = str(r.get("Rep") or "").strip()
        last = str(r.get("Last Knock") or "").strip()
        if not name or not last:
            continue
        mins = _minutes_since(last, r.get("_as_of") or now)
        if mins is not None:
            mins = gap_clock.restarted(name, mins, sales)
        if mins is not None and mins >= gc.GAP_THRESHOLD_MIN:
            gaps.append({"name": name, "minutesSinceLastKnock": mins})
    if not gaps:
        # Nobody over the line is not an empty message -- it is no message.
        return ""
    # WHO IS NEWLY OVER, marked with the clock. This passed previous=set() and
    # first_of_day=True, which makes gap_text's `new = not first_of_day and
    # ...` false for everybody -- so the ICD texts never carried the marker at
    # all while Raf's did (Megan 2026-09-15). The clock is the difference
    # between "here are twelve names" and "these two just went quiet": without
    # it the list is undifferentiated and reads the same at 2pm and 6pm.
    before = _previous_gaps(key, now.date(), dest=dest)
    text, names = gap_text(gaps, previous=before,
                           first_of_day=before is None,
                           header=("*%s*" % gc.GAP_TEXT_HEADER) if slack else "")
    if remember:
        _remember_gaps(key, now.date(), names, dest=dest)
    return text


def _gaps_path():
    return OUT_DIR / ".gaps_seen.json"


def _gaps_state_key(key: str, day: dt.date, dest: str = "") -> str:
    """PER DESTINATION, not just per office.

    The ⏰ means "this rep was not on the list you last read", so it can only
    be answered against the last list THAT ROOM got. Keyed per office alone,
    a channel on an hourly list and a group chat on the board's own 30 minutes
    would share one memory: the channel's list would mark as newly-over
    whoever had appeared since the chat's last text half an hour earlier, and
    the chat would mark almost nobody. Two rooms, one clock, both wrong.

    Nothing today has both -- Kash's #palace-sales is Slack only -- which is
    exactly when to fix it, rather than after somebody has read it.
    """
    return "%s|%s|%s" % (day.isoformat(), key, dest)


def _previous_gaps(key: str, day: dt.date, dest: str = ""):
    """Who was on this room's last list today, or None if there wasn't one.

    None and empty-set are different: None means no list has gone out today,
    so EVERY name is simply the first list rather than twelve people who all
    just went quiet. gap_text takes that as first_of_day.
    """
    try:
        seen = json.loads(_gaps_path().read_text())
    except (OSError, ValueError):
        return None
    got = seen.get(_gaps_state_key(key, day, dest))
    return set(got) if got is not None else None


def _remember_gaps(key: str, day: dt.date, names, dest: str = "") -> None:
    """Best effort -- failing to remember must never cost the text."""
    try:
        try:
            seen = json.loads(_gaps_path().read_text())
        except (OSError, ValueError):
            seen = {}
        seen = {k: v for k, v in seen.items() if k.startswith(day.isoformat())}
        seen[_gaps_state_key(key, day, dest)] = sorted(names or [])
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        _gaps_path().write_text(json.dumps(seen, indent=2, sort_keys=True))
    except Exception:  # noqa: BLE001
        pass


def _shift_clock_text(text: str, minutes: int) -> str:
    """'2:22 PM' + 60 -> '3:22 PM'. Unknown shapes come back untouched."""
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M"):
        try:
            t = dt.datetime.strptime(str(text).strip().upper(), fmt)
        except ValueError:
            continue
        t = t + dt.timedelta(minutes=minutes)
        return t.strftime("%I:%M %p").lstrip("0")
    return text


def _shift_iso(text: str, minutes: int) -> str:
    try:
        t = dt.datetime.fromisoformat(str(text))
    except ValueError:
        return text
    return (t + dt.timedelta(minutes=minutes)).isoformat()


def shift_ov_clock(office, raw: list, tracker: list, now=None):
    """Read OwnerVille's times on the OFFICE's clock (offices.OV_CLOCK).

    OwnerVille stamps every knock in the LOGIN's profile timezone; Omar's is
    Central and his office is Eastern, so his 3:25 PM board showed last knocks
    at 2:22 PM and the gap list called everyone an hour idle (2026-10-30).
    Durations and counts are untouched -- only wall-clock fields move."""
    minutes = O.ov_clock_shift_minutes(office, now)
    if not minutes:
        return raw, tracker
    for r in raw or []:
        for f in ("first knock", "last knock"):
            if r.get(f):
                r[f] = _shift_clock_text(r[f], minutes)
    for t in tracker or []:
        for f in ("firstKnockDate", "lastKnockDate"):
            if t.get(f):
                t[f] = _shift_clock_text(t[f], minutes)
        for f in ("firstKnockTimestamp", "lastKnockTimestamp"):
            if t.get(f):
                t[f] = _shift_iso(t[f], minutes)
    return raw, tracker


def _minutes_since(last_knock: str, now: dt.datetime):
    """Minutes between a board's "Last Knock" cell and now, or None.

    The cell is a wall clock in the OFFICE's own day ("2:47 PM"), so it is
    read against the same `now` the board was drawn with -- which knocks_post
    has already converted to that office's timezone.
    """
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M"):
        try:
            t = dt.datetime.strptime(last_knock.strip().upper(), fmt)
        except ValueError:
            continue
        when = now.replace(hour=t.hour, minute=t.minute, second=0,
                           microsecond=0)
        if when > now:            # a clock that reads ahead is bad data
            return None
        return int((now - when).total_seconds() // 60)
    return None


def _can_text() -> bool:
    """Is THIS machine allowed to send iMessage?

    Asked of gap_alerts.config, which is the one list, because an unconsented
    send does not fail -- it blocks on a permission dialog nobody is there to
    click, for about five minutes, every tick. A machine goes on that list
    only after a text has been SEEN arriving from the identity that sends.
    """
    try:
        from automations.gap_alerts import config as gc
        return bool(gc.can_text())
    except Exception:  # noqa: BLE001
        return False


def _text(dest, boards, caption: str = "") -> None:
    """The board to an iMessage group, through the sender production uses.

    TAKES THE DESTINATION, not a name. A name-keyed group still resolves by
    name inside text_post exactly as before; a participant-pinned one is
    found by its handles, because its display name is not usable (see
    text_post.resolve_dest). A plain string is still accepted so nothing that
    hands this a name has to change.

    NOT our own AppleScript. text_post knows two things this would otherwise
    have to rediscover: resolve the group by NAME every time (a stored chat id
    goes stale the moment somebody is added, and sends into a thread nobody
    can see), and leave IMAGE_SEND_DELAY_S between sends because Messages
    uploads asynchronously and crowding it DROPS IMAGES SILENTLY.

    It raises on a name that matches nothing or more than one thing, which is
    what we want: texting an office's numbers into the wrong leaders' group is
    worse than not texting at all.

    NOT THE SLACK HEADING (Megan 2026-09-15: "we dont need that intro text on
    any texts - just the chart photo is fine"). In Slack that line earns its
    place: it is what the channel preview shows and what dates the post. In a
    group text the picture arrives whole, with the time already printed across
    the top of the board, so the sentence above it is only something to scroll
    past.

    The caption it DOES carry is the gap list -- the part somebody acts on,
    and the reason these go out as texts at all. send_to_group skips the text
    message entirely when there is none, so a quiet stretch sends the board
    alone rather than a header with nothing under it.
    """
    from automations.b2b_dispositions import text_post as tp
    if isinstance(dest, dict):
        tp.send_to_group(dest.get("group") or dest.get("channel_name") or "",
                         caption or "", list(boards), dry_run=False,
                         dest=dest)
    else:
        tp.send_to_group(str(dest), caption or "", list(boards),
                         dry_run=False)


# ROOMS THAT GET ONE THREAD A DAY instead of a loose post every tick. Carlos
# 2026-09-24, in #a-players-b2b: "these screenshots on the Aplayers chat can
# they just go into one thread please!" -- a board every half hour was burying
# the room. Add a channel id here to thread another room the same way.
# "and", NOT "&": Slack stores an ampersand as "&amp;", so a header with one
# never matches find_named_thread_ts and every tick would open a new thread.
THREAD_TITLE = "Knocks and Dispositions"
# channel -> the title of its one-thread-a-day. #alphalete-gp-sales joined
# 2026-10-03 (Carlos: "make a thread called 'Box knocks Board - Todays date'
# and every 2 hours post in there"); b2b_dispositions --morning opens that
# thread at 7:30 with yesterday's final board, and pins it.
THREAD_TITLES = {"C0AJQA8P716": THREAD_TITLE,          # #a-players-b2b
                 "C07J46MQNUX": "Box Knocks Board",    # #alphalete-gp-sales
                 # #alphalete-lvl1-chat: Raf's boards from the Lucys already
                 # collapse into one thread a day (gap_alerts thread_daily,
                 # Megan 2026-09-20 "versus the chat being filled up"). His
                 # own machine's boards have to look the same when they take
                 # over (Megan 2026-11-03: "CHANGE NOTHING").
                 "C09JG28CD27": THREAD_TITLE}
THREADED_CHANNELS = set(THREAD_TITLES)
# Rooms whose day-thread is the metrics job's morning parent, not ours.
METRICS_THREAD_CHANNELS = {"C07J46MQNUX"}


def _day_thread_ts(smp, channel_id: str, office: Optional[str] = None) -> Optional[str]:
    """Today's parent in a threaded room, posted by the first board of the day.
    None = post loose: a board in the wrong place beats a board not posted."""
    if channel_id not in THREADED_CHANNELS:
        return None
    try:
        if channel_id in METRICS_THREAD_CHANNELS:
            # THE MORNING "Box Metrics — <Month D, YYYY>" THREAD (Carlos
            # 2026-10-19: "lets just post them in the metrics thread"). Its
            # own "Box Knocks Board" parent is the fallback when the metrics
            # job has not posted yet.
            from automations.b2b_dispositions import slack_post as _bsp
            from automations.icd_alerts import office_slack as _OS
            ts = _bsp.box_metrics_parent_ts(_OS.client_for(office), channel_id, dt.date.today())
            if ts:
                return ts
        return smp.ensure_named_thread(THREAD_TITLES[channel_id], dt.date.today(),
                                       channel_id=channel_id).get("thread_ts")
    except Exception as e:  # noqa: BLE001
        print("  day thread for %s unavailable (%s: %s) -- posting loose"
            % (channel_id, type(e).__name__, str(e)[:120]))
        return None


def _upload(channel_id: str, boards, comment: str, office: Optional[str] = None) -> None:
    """Every board this shape produced, in post order, AT CHANNEL LEVEL. A
    wireless office gets a pair (the board and its Time Gaps twin) and both
    belong in the room.

    The caption is the first board's alone -- a pair is one post as far as the
    room is concerned, and repeating the gap list under the twin would read as
    a second list.

    NO THREAD, EXCEPT THE ONE ROOM THAT ASKED. This said "no thread_ts,
    deliberately" while the line below it had already started passing one:
    #a-players-b2b was threaded the same day the others were un-threaded, and
    the docstring kept the morning's answer (see THREADED_CHANNELS). Every
    other room is a channel post, because a board people have to open a thread
    to see is a board they stop looking at.
    """
    # A-PLAYERS STOPPED (Carlos 2026-10-28: "on the a players slack lets stop all of these")
    if channel_id == "C0AJQA8P716":
        print("  skipping #a-players-b2b (stopped 2026-10-28)")
        return
    from automations.shared import slack_metrics_post as smp
    from automations.icd_alerts import office_slack as _OS
    client = _OS.client_for(office) if _OS.is_cross_workspace(office) else smp._client()
    thread_ts = _day_thread_ts(smp, channel_id, office=office)
    for i, board in enumerate(boards):
        kw = {"thread_ts": thread_ts} if thread_ts else {}
        client.files_upload_v2(
            channel=channel_id, file=str(board), filename=Path(board).name,
            initial_comment=comment if i == 0 else None, **kw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Post relayed ICD knocks boards")
    ap.add_argument("--send", action="store_true",
                    help="actually post (default is a dry run)")
    ap.add_argument("--office", help="limit to one office key")
    ap.add_argument("--day", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--force", action="store_true",
                    help="ignore cadence and field hours (for a preview)")
    args = ap.parse_args(argv)
    day = dt.date.fromisoformat(args.day) if args.day else dt.date.today()
    if args.send:
        P.assert_posting_as_lucy()
    run(day, send=args.send, only=args.office, force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
