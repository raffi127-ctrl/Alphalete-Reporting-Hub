"""Push this office's resumes from its own computer, in the background.

WHY IT MOVED HERE (Carlos, #l10-alphalete 2026-10-05): on Lucy 2 the push
"takes up the screen while pushing", sometimes needs someone to log in, and
one machine is slow across that many offices. On the office's own relay
machine each office pushes only itself, and "they can always have an eye on
it".

ONE APPLICANT AT A TIME, NOT THE BATCH ROBOT (2026-10-20). This used to run
AppStream's "Process in Batches" page, where the Resume Helper extension pulls
every resume off Indeed in one burst. Indeed spots that burst and blocks it,
so the batch robot is gone. The push now works the office's "One App at a
time" queue the way a person does, and the way Lucy 2 and Lucy 4 already do:
open the applicant, read the number from AppStream's attachment (or the Indeed
resume, one page view), fill it in, Send to AI. It is the SAME walk the Lucys
run (automations/oat_processing/run.py, run_walk), shipped here, not a copy:
a fix to the walk reaches every office machine on the next self-update.

IN THE BACKGROUND, NOT HEADLESS. A real Google Chrome on Lucy's OWN profile
(never theirs), kept out of the way. Real, because Indeed's "Verify you are
human" box needs a browser a person at that desk can click when it shows.

MEASURED ON A MAC, 2026-10-05: Chrome brings ITSELF to the front whenever it
starts or opens a window -- `open -g`, `open -j`, a minimized window and a
background tab do not stop it, and the walk opens a tab of its own for
every Indeed resume it reads. Left alone, that is the "takes up the screen" Carlos means. So:
  * Mac: Lucy's Chrome starts hidden, and for a few seconds after Lucy opens
    a window, _FocusGuard HIDES her Chrome (as Cmd-H would) the moment it
    takes the front -- which hands focus straight back to whatever the person
    was using. Needs no permission (lsappinfo + NSRunningApplication.hide;
    `lsappinfo setfront` is refused with permErr).
  * Windows: started minimized without activation; windows are minimized.
Hidden, Chrome still runs timers at full speed and takes clicks (measured: 30
of 30 ticks, click registered), because background throttling is switched off.

IT STAYS HIDDEN FOR THE WHOLE WALK (Megan 2026-10-21: "we want it running in
the background"). Every resume read brings a tab to the front, so the guard
hides Lucy's Chrome all walk long, not only after she opens a tab -- which
also means it cannot be watched mid-walk. The one exception: when Indeed's
"Verify you are human" box walls the walk, the guard stands down so a person
can click Lucy's Chrome in the Dock / taskbar and tick it.

THE OFFICE'S OWN LUCY RESUME LOGIN (Megan, 2026-10-20), signed in by us with
the 30s waits that clear the security box (resources/lucy-login-standard.md
rule 1). One per office, scoped to that office only, so the push can only
reach that office -- and the walk still refuses unless the page shows the
Office ID stated in PUSH_OFFICES.

ONE OFFICE, ONE MACHINE. When an office starts pushing from here, take it out
of ROTATION_BY_MACHINE in automations/applicant_push/offices.py, or Lucy 2/4
and this machine both push it.

    python -m automations.icd_alerts.resume_push            # dry run, visible
    python -m automations.icd_alerts.resume_push --live     # really sends

SEND TO AI CANNOT BE UNDONE. The command line is a dry run unless --live,
and --live only sends for an office listed "live" in PUSH_OFFICES. An office
not listed there does nothing -- see PUSH_OFFICES for why.

NEVER REMOVES FOR MISSING CONTACT INFO, NEVER TEXTS (Carlos, 9/13 + 8/29):
pinned below in _point_walk_here, per PUSHING-OPERATIONS-README.md section 4.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional

from automations.icd_alerts import config as C

IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"

AS_HOME = "https://applicantstream.com/"
AS_BASE = "https://applicantstream.com/index.cfm"
CONSOLE = "#searchMC"

PROFILE_DIR = C.AS_PROFILE_DIR
# Not 9245/9334 -- those are the Lucy pushers' ports, and a Lucy that is also
# somebody's desk must never attach to the other one's Chrome.
PORT = 9247
STATE_PATH = C.APP_DIR / "resume-push.json"
LOG_PATH = C.APP_DIR / "resume-push.log"
LOCK_PATH = C.APP_DIR / "resume-push.lock"

# Lucy 2's cadence and hours: every 10 minutes, 7am-10pm, every day.
# 15 since 2026-10-28 (Carlos): each pass now first retunes the Await text's
# interview times to the clock (oat_processing/await_template), so passes are
# a touch longer and 15 keeps them from stacking.
EVERY_MINUTES = 15
# 5:30 since 2026-10-28 (Carlos: "start pushing resumes at 5:30am tomorrow").
DAY_START = (5, 30)
DAY_END = (22, 0)
# A push that has held the lock this long has died without cleaning up.
LOCK_STALE_MINUTES = 60
# The walk stops itself this long after it starts, well inside the lock, so it
# always writes its files and its result before the next tick could start.
WALK_MINUTES = 15
# A COMPUTER WITH SEVERAL OFFICES WALKS LONGER (Megan 2026-11-29: "we need to
# fix raf now"). Raf's MacBook takes turns through three queues; 15-minute
# walks left 32 / 23 applicants a run "out of time" and spent a few minutes
# of every turn on sign-in, office switch and the AI text. Still well inside
# the 60-minute stale-lock line.
WALK_MINUTES_MULTI = 25


def walk_minutes(record: Optional[dict] = None) -> int:
    return WALK_MINUTES_MULTI if len(office_ids(record)) > 1 else WALK_MINUTES

# WHICH OFFICE MACHINES PUSH, AND HOW. office_key -> (AppStream office ID,
# "dry" or "live"). An office not listed here does nothing at all.
#
# Every machine that said "yes, push my resumes" already ticks --live every
# 10 minutes. Until 2026-10-20 that was harmless: the batch robot was missing
# on all of them, so each tick stopped before touching anyone. The walk needs
# nothing installed, so without this list the update would have started
# sending for real on all of them at once -- including offices Lucy 2 and
# Lucy 4 already push (two pushers on one queue) -- and even a dry run opens
# Indeed resumes, which is the traffic Indeed blocks. So each office is
# switched on here, in code, one at a time:
#   "dry"  -- walks and reads, sends nothing. The supervised first step.
#   "live" -- really Sends to AI. Same commit must take the office out of
#             ROTATION_BY_MACHINE in automations/applicant_push/offices.py:
#             one office, one pusher.
# The AppStream office ID is stated, never learned: some offices' computers
# hold a login that sees many offices, and the walk refuses unless the page's
# "Office ID:" banner is exactly this one.
PUSH_OFFICES = {
    # Carlos, LIVE (Megan 2026-10-20: "just take it live"). Both of his
    # campaigns' enrollments live on one machine; either may carry the
    # push_resumes answer. 11580 left Lucy 2 in the same change
    # (ROTATION_BY_MACHINE "Carlos's office computer (relay)").
    "carlos": ("11580", "live"),
    "carlos-b2batt": ("11580", "live"),
    # TEST RUN, the next nine (Megan 2026-10-25: "who else is ready to roll
    # out that we can test?"). Each said yes to pushing at setup, has a login
    # saved and reports health; none is pushed by a Lucy. Office numbers from
    # automations/recruiting_report/office-mapping*.json / all-offices.json.
    # "dry" = walks and reports numbers, sends nobody. A wrong number is
    # refused at the Office ID check and filed, never pushed.
    # DREW, 22583: OFF (Megan 2026-12-31: "take Drew off the test list so the
    # hiccups stop"). Test run since 10/25, never live; the login there kept opening
    # without the office. Not listed = that computer does nothing. Put
    # "drew": ("22583", "dry") back only when Megan says so.
    "hasani": ("23701", "dry"),      # Hasani Lynch, Covenant United
    "jamis10": ("19592", "dry"),     # Jamis Garay, MIDSPIRE INC
    "jennifer-att": ("23132", "dry"),  # Jennifer Figueroa, Figspire
    "rashad": ("23411", "dry"),      # Rashad Reed, Elevate Specialized Acq.
    "steve": ("23160", "dry"),       # Steve McElwee, Luxe Global Consulting
    "trang": ("6564", "dry"),        # Trang Canavan, Fresh Success Marketing
    "tre": ("21182", "dry"),         # Lamar "Tre" Mitchell III, Mission III
    "valeria": ("22850", "dry"),     # Valeria Tristan, Altura Marketing
    # ATEF, LIVE (Megan 2026-10-29: "yes take atef live on his computer").
    # Dry run 10/29 walked his queue clean; Lucy 2 could not read a single
    # resume (Indeed walled it 17 times that day), his own computer can. He
    # left Lucy 2 in the same change (ROTATION_BY_MACHINE).
    "atef": ("23467", "live"),       # Atef Choudhury, Domin8 Acquisitions
    # KHALIL, LIVE (Megan 2026-10-29: "it needs to run from HIS relay
    # machine"). Francia ran finish_setup on it 10/29 (login saved 11:45);
    # 11901 left Lucy 2 in the same change (ROTATION_BY_MACHINE).
    "khalil-nds": ("11901", "live"),  # Khalil Mansour, Alphalete Management Group
    # COLTEN, 14733: OFF (Megan 2026-12-24: "leave it off for Colten"). Listed
    # live since 11/2 with nobody having said yes at his computer; that yes
    # landed ~12/22 and it sent 73 people before anyone meant it to. Not
    # listed = his computer does nothing, whatever setup answered. Put
    # "colten": ("14733", "live") back only when Megan says so.
    # RAF, THREE OFFICES ON ONE COMPUTER (Megan 2026-11-03: "I keep having to
    # clear it for Raf on lucy 4 - we need to make it so it holds the clear
    # for days"). Lucy 4 lost Indeed's pass within ~30 min every time (23965
    # cleared 9:54, walled again 10:28 in the same Chrome), while the office
    # computers held it all day (Carlos 31 sent, Khalil 33, no wall). His
    # computer takes turns through all three in ONE Chrome, so one tick of
    # Indeed's box covers every office. Dry until his computer has checked in
    # and the three have left Lucy 4 (ROTATION_BY_MACHINE) -- never both.
    # LIVE (Megan 2026-11-03 17:55 CT: "yes take raf's push live on his
    # machine"). His MacBook's dry walk at 17:44 ran clean with the login
    # saved; the three left Lucy 4 in the same change (ROTATION_BY_MACHINE).
    "raf": (("11280", "23965", "24065"), "live"),  # Rafael Hidalgo
}
LOGIN_POLL_SECONDS = 90

# Chrome slows timers and rendering in a minimized window. These keep a
# minimized push running at full speed.
_BACKGROUND_FLAGS = [
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
]


def _log(msg: str) -> None:
    print("%s  %s" % (dt.datetime.now().strftime("%H:%M:%S"), msg), flush=True)



# --- who pushes ----------------------------------------------------------------
def push_record() -> dict:
    """The enrollment on this machine that asked for resume pushing, or {}."""
    for r in C.enrollments():
        if isinstance(r, dict) and r.get("push_resumes"):
            return r
    return {}


# The office THIS push is working, when the machine carries several (Raf's
# three). Set by push() before anything reads _listed(); None = the first.
_CURRENT_OFFICE: Optional[str] = None


def office_ids(record: Optional[dict] = None) -> "tuple[str, ...]":
    """Every AppStream office this machine pushes, in turn order."""
    rec = push_record() if record is None else record
    got = PUSH_OFFICES.get(str(rec.get("office_key") or ""))
    if not got:
        return ()
    ids = got[0]
    return tuple(str(i) for i in ids) if isinstance(ids, (tuple, list)) \
        else (str(ids),)


def _listed(record: Optional[dict] = None):
    """(AppStream office ID, mode) for the office being pushed, or None.
    On a machine with several offices, the one push() picked this run."""
    rec = push_record() if record is None else record
    got = PUSH_OFFICES.get(str(rec.get("office_key") or ""))
    if not got:
        return None
    ids = office_ids(rec)
    oid = _CURRENT_OFFICE if _CURRENT_OFFICE in ids else ids[0]
    return (oid, got[1])


def enabled() -> bool:
    return (bool(push_record()) and bool(C.appstream_creds())
            and _listed() is not None)


def armed(record: Optional[dict] = None) -> bool:
    """May this machine really Send to AI? Only for an office listed "live"
    in PUSH_OFFICES. Fails closed: no record, no key, no send."""
    got = _listed(record)
    return bool(got) and got[1] == "live"


# Offices whose SUNDAY start is later than the fleet's 1pm. Carlos, 10/31:
# "for me lets move it to 3pm" — his office waits until Sunday 3:00 PM.
SUNDAY_START_HOUR_BY_OFFICE = {"11580": 15}

# DAYS OFF FOR ONE OFFICE (Carlos 2026-12-22: "This week, because of the
# holidays, we're not going to push resumes on Thursday or Friday because we
# won't be doing first-round interviews those days"). Machine-local dates, the
# whole day. Nobody is sent; an office in PREFILL_OFFICES still reads numbers
# off resumes for the next push, as on a weekend. Days off for EVERY office
# live in applicant_push/window.HOLIDAYS instead.
# Khalil (Megan 2026-12-24): nothing more pushed "until Sunday afternoon".
# Today is his own day off; 12/25 is everyone's, then the weekend pause runs
# to Sunday 12/27 1pm.
# Carlos 2026-12-30: "friday were not interviewing so don't push anything
# until sunday" -- 1/1 off; the weekend pause + his 3pm Sunday start do the rest.
HOLIDAYS_BY_OFFICE = {"11580": {"2026-12-24", "2026-12-25", "2027-01-01"},
                      "11901": {"2026-12-24", "2026-12-25"}}


def holiday_now(now: Optional[dt.datetime] = None, office=None) -> bool:
    """Is today one of this office's own days off? office=None = this
    computer's listed office."""
    now = now or dt.datetime.now()
    if office is None:
        got = _listed()
        office = got[0] if got else ""
    return now.date().isoformat() in HOLIDAYS_BY_OFFICE.get(str(office or ""), ())


# WEEKEND PREFILL (Carlos 2026-12-13): while the quiet window is on, these
# offices still walk the queue, but SEND, REMOVE AND TEXT NOBODY -- they read
# the numbers of applicants with none on file and save them for Sunday's push.
PREFILL_OFFICES = {"11580"}
# Offices whose owner asked for these (Carlos 2026-12-13, his own office only):
# remove-for-no-contact when the resume and Indeed both have no number (one a
# week), and Google/Indeed no-reply notices removed as Spam after each walk.
NO_CONTACT_OFFICES = {"11580"}
SPAM_SWEEP_OFFICES = {"11580"}
# Carlos 2026-12-14: overwrite whenever AppStream offers it, unless the old
# record is "Open" and was sent to AI today (oat_processing/config.py).
OVERRIDE_OFFICES = {"11580"}
PREFILL = False

# NIGHT PREFILL (Carlos 2026-12-16: "starting at 1 a.m., what you do is every
# hour you go through and you see all of the names ... ready to be sent to the
# call list ... and then you grab all the phone numbers and the emails. That
# way, once the time for you to start sending ... hits, you have all the phone
# numbers and the emails ready to go. Kind of how we planned out for Friday").
# The weekend prefill, once an hour from 1 AM to the first push. Each pass also
# leaves the list of who still has no number; the Octo lookup that follows it at
# :20 (oat_processing/octo_lookup.NIGHT_SLOTS) reads those off Indeed.
NIGHT_PREFILL_OFFICES = {"11580"}
NIGHT_START = (1, 0)
NIGHT_LAST_START = (5, 5)        # a later pass would still be walking at the first push


def night_now(now: Optional[dt.datetime] = None, office=None) -> bool:
    """Is it the prefill part of the night for this office (1 AM to DAY_START)?"""
    now = now or dt.datetime.now()
    return (str(office or "") in NIGHT_PREFILL_OFFICES
            and NIGHT_START <= (now.hour, now.minute) < DAY_START)


def weekend_mode(live: bool, office, now: Optional[dt.datetime] = None):
    """(live, prefill, log line). In the quiet window an office in
    PREFILL_OFFICES walks with live=False and prefill=True (reads, sends
    nobody); any other office gets prefill=None = skip the run, as before."""
    if live and night_now(now, office):
        return (False, True, "night: nobody is sent before %d:%02d -- reading numbers "
                "and emails off resumes for the morning push (prefill)" % DAY_START)
    if live and holiday_now(now, office):
        if str(office or "") in PREFILL_OFFICES:
            return (False, True, "day off for this office (no first rounds): nobody "
                    "is sent -- reading numbers off resumes for the next push (prefill)")
        return live, None, "day off for this office: nothing pushes"
    if not (live and quiet_now(now)):
        return live, False, ""
    if str(office or "") in PREFILL_OFFICES:
        return (False, True, "weekend quiet window: nobody is sent -- reading "
                "numbers off resumes for the next push (prefill)")
    return live, None, "weekend quiet window (Fri 1pm - Sun 1pm): nothing pushes"


def quiet_now(now: Optional[dt.datetime] = None) -> bool:
    """The weekend quiet window: nothing pushes Friday 1pm -> Sunday 1pm
    (Carlos, 9/4). The Lucys' own rule, imported, not retyped. On top of it,
    an office in SUNDAY_START_HOUR_BY_OFFICE stays quiet on Sundays until its
    own later hour."""
    now = now or dt.datetime.now()
    from automations.applicant_push.window import quiet_window
    if quiet_window(now):
        return True
    if holiday_now(now):
        return True
    got = _listed()
    if got and now.weekday() == 6:
        start_h = SUNDAY_START_HOUR_BY_OFFICE.get(str(got[0]))
        if start_h and now.hour < start_h:
            return True
    return False


def in_window(now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now()
    hm = (now.hour, now.minute)
    return DAY_START <= hm < DAY_END


# --- state ---------------------------------------------------------------------
def _state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save_state(st: dict) -> None:
    try:
        C.APP_DIR.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(st, indent=2))
    except OSError:
        pass


def _note_signin(profile, how: str, tries=(), page=None) -> None:
    """EVERY sign-in, on the health row (Megan 12/9: the fault is filed once
    a day, so after Raf's first failure nobody could see what the next eight
    runs met). `how`: kept (the session was still good), in (signed in), or
    failed. Only the push's own browser -- the board signs in through this
    same function with its own profile, and its tries are not the push's.
    Never raises."""
    try:
        if Path(profile) != Path(PROFILE_DIR):
            return
        now = dt.datetime.now()
        st = _state()
        rec = {"at": now.isoformat(timespec="seconds"), "how": how,
               "tries": list(tries)}
        if page is not None:
            try:
                from automations.shared import ownerville_knocks as K
                rec["check"] = K.security_check_state(page)
                rec["title"] = (page.title() or "")[:40]
            except Exception:  # noqa: BLE001
                pass
        st["last_signin"] = rec
        day = now.date().isoformat()
        tally = st.get("signin_today") or {}
        if tally.get("day") != day:
            tally = {"day": day}
        tally[how] = int(tally.get(how) or 0) + 1
        st["signin_today"] = tally
        _save_state(st)
    except Exception:  # noqa: BLE001 -- the telling, never the work
        pass


def _note_skip(why: str) -> None:
    """A due push that stepped aside: when and why, for the health row."""
    st = _state()
    st["last_skip"] = {"at": dt.datetime.now().isoformat(timespec="seconds"),
                       "why": why}
    _save_state(st)


def _lock_held(now: Optional[float] = None) -> bool:
    """By AGE, not by pid: checking a pid on Windows with os.kill ENDS it."""
    try:
        started = float(LOCK_PATH.read_text().strip() or 0)
    except (OSError, ValueError):
        return False
    return ((now or time.time()) - started) < LOCK_STALE_MINUTES * 60


def _past_stop(now: dt.datetime, office: Optional[str] = None) -> bool:
    """30 min before this office's last interview slot today (Megan 10/28).
    Never stops a push on an error."""
    try:
        oid = office
        if not oid:
            got = _listed()
            if not got:
                return False
            oid = got[0]
        from automations.oat_processing import await_template as AT
        return AT.past_stop(oid, now)
    except Exception:  # noqa: BLE001
        return False


def _since(last: Optional[str], now: dt.datetime) -> Optional[dt.timedelta]:
    try:
        return now - dt.datetime.fromisoformat(last or "")
    except ValueError:
        return None


def _office_last_start(st: dict, oid: str, single: bool) -> Optional[str]:
    if single:
        return st.get("last_start")
    return ((st.get("by_office") or {}).get(oid) or {}).get("last_start")


# BIGGEST PILE FIRST (Megan 2026-11-15, after the weekend left Raf's 11280
# at 313 waiting while 24065 had 40: "yes build the biggest pile first").
# Among the offices that are due, the one with the most applicants left on
# its last run goes next -- but nobody waits longer than MAX_WAIT_MINUTES,
# so a small office is never starved while a big one drains.
MAX_WAIT_MINUTES = 45


def _office_queue(st: dict, oid: str) -> int:
    try:
        return int(((st.get("by_office") or {}).get(oid) or {}).get("queue") or 0)
    except (TypeError, ValueError):
        return 0


def pick_office(now: Optional[dt.datetime] = None,
                record: Optional[dict] = None) -> Optional[str]:
    """The office to push now, among those due (EVERY_MINUTES since ITS last
    start) and not past their own stop. Anyone waiting MAX_WAIT_MINUTES or
    more goes first (longest wait); otherwise the biggest pile left on its
    last run, ties to the longest wait. None = nobody is due."""
    now = now or dt.datetime.now()
    ids = office_ids(record)
    st = _state()
    due_now = []
    for oid in ids:
        if _past_stop(now, oid):
            continue
        gap = _since(_office_last_start(st, oid, len(ids) == 1), now)
        if night_now(now, oid):
            # once per clock hour, on the hour
            if ((now.hour, now.minute) > NIGHT_LAST_START
                    or (gap is not None
                        and now - gap >= now.replace(minute=0, second=0, microsecond=0))):
                continue
        elif not in_window(now):
            continue
        elif gap is not None and gap < dt.timedelta(minutes=EVERY_MINUTES):
            continue
        due_now.append((oid, gap if gap is not None else dt.timedelta(days=999)))
    if not due_now:
        return None
    overdue = [d for d in due_now
               if d[1] >= dt.timedelta(minutes=MAX_WAIT_MINUTES)]
    if overdue:
        return max(overdue, key=lambda d: d[1])[0]
    return max(due_now, key=lambda d: (_office_queue(st, d[0]), d[1]))[0]


def due(now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now()
    if not in_window(now) and not any(night_now(now, o) for o in office_ids()):
        return False
    if _lock_held(now.timestamp()):
        return False
    return pick_office(now) is not None


HEALTH_STAGE = "probe-push-health"
HEALTH_EVERY_MINUTES = 15


# The lines that say what happened to a PERSON. The relay keeps ~1,500
# characters of a row, and a raw tail filled that with attachment and Cloudflare
# chatter -- on 10/22 the row cut off right at "Jorge Banos" and nobody could
# tell whether he went through. These, newest last, short.
_KEY_LINES = ("[batch]", "would not take orders", "next run starts fresh", "SENT to AI", "SENT via", "override-sent", "FLAG_NO_PHONE",
              "DID NOT STICK", "why not sent",
              "read by the Mac itself", "phone read OFF THE SCREEN",
              "resume phone", "resume read BLOCKED", "QUEUE at", "removed",
              "Traceback", "Error", "OFFICE GUARD")


def _log_tail(n: int = 10) -> list:
    try:
        lines = LOG_PATH.read_text(errors="replace").splitlines()[-400:]
    except OSError:
        return []
    keep = [l.strip() for l in lines if any(k in l for k in _KEY_LINES)]
    return [l[:110] for l in keep[-n:]]


def _heartbeat(log=print, now: Optional[dt.datetime] = None) -> bool:
    """WHAT THE PUSH IS DOING, FROM THE AGENT'S OWN LOOP (Megan 2026-10-21:
    "We need to know it's working!"). The stats row only comes from a run
    that FINISHED a walk -- so a push that never starts, hangs holding the
    lock, or dies at sign-in says nothing at all, and that silence is exactly
    what we could not see through on 10/21 evening. This runs in the agent's
    tick, outside the push process, every HEALTH_EVERY_MINUTES: the release
    this computer is on, whether the push is switched on here, the lock, the
    last start / end / result, and the tail of the push log. Filed as a quiet
    probe (never posted) -- read off the ICD Faults tab. Never raises."""
    now = now or dt.datetime.now()
    rec = push_record()
    if not rec:
        return False
    st = _state()
    try:
        last = dt.datetime.fromisoformat(st.get("health_at") or "")
        if (now - last) < dt.timedelta(minutes=HEALTH_EVERY_MINUTES):
            return False
    except ValueError:
        pass
    try:
        from automations.icd_alerts import selfupdate as SU
        release = SU.applied_release()
    except Exception:  # noqa: BLE001
        release = "?"
    try:
        lock_min = round((time.time() - float(LOCK_PATH.read_text().strip()
                                              or 0)) / 60, 1)
    except (OSError, ValueError):
        lock_min = None
    body = {
        "release": release, "listed": _listed(rec) is not None,
        "armed": armed(rec), "creds": bool(C.appstream_creds()),
        "in_window": in_window(now), "lock_min": lock_min,
        "due": None, "last_start": st.get("last_start"),
        "last_end": st.get("last_end"), "last_result": st.get("last_result"),
        "last_live": st.get("last_live"), "wall_streak": st.get("wall_streak"),
        "wall_streaks": st.get("wall_streaks"),
        "sent_today": (st.get("sent_by_day") or {}).get(now.date().isoformat()),
        # Offices done for today (30 min before their last slot), so the stall
        # alert does not call a finished day stuck (Raf 23965, 11/30 ~4pm).
        "past_stop": [o for o in office_ids(rec) if _past_stop(now, o)],
        # A due push that stepped aside says so (Raf 12/9: due all morning,
        # one try an hour, and nothing here said why).
        "last_skip": st.get("last_skip"),
        "last_signin": st.get("last_signin"),
        "signin_today": ((st.get("signin_today") or {})
                         if (st.get("signin_today") or {}).get("day")
                         == now.date().isoformat() else None),
        "log_tail": _log_tail(),
    }
    try:
        body["due"] = due(now)
    except Exception:  # noqa: BLE001
        pass
    st["health_at"] = now.isoformat(timespec="seconds")
    _save_state(st)
    try:
        from automations.icd_alerts import relay as R
        return bool(R.report_fault(HEALTH_STAGE, "push health",
                                   json.dumps(body), log=log,
                                   office_key=str(rec.get("office_key") or "")))
    except Exception:  # noqa: BLE001
        return False


KICK_PATH = Path(__file__).resolve().parent / "batch_kick.json"
_TEST_ONLY = False


def _maybe_test_kick(log=print) -> bool:
    """A one-time DRY test run asked for in batch_kick.json (it ships with the
    code, so a release is how it is sent). Only for the office named in it,
    once per id, never while a push holds the lock. Sends nobody."""
    try:
        kick = json.loads(KICK_PATH.read_text())
    except Exception:  # noqa: BLE001
        return False
    kid = str(kick.get("id") or "")
    rec = push_record()
    if (not kid or str(rec.get("office_key") or "") != kick.get("office_key")
            or str(kick.get("office")) not in office_ids(rec)):
        return False
    st = _state()
    if st.get("test_kick_done") == kid or _lock_held():
        return False
    st["test_kick_done"] = kid
    _save_state(st)
    root = Path(__file__).resolve().parents[2]
    kw = {"cwd": str(root), "stdin": subprocess.DEVNULL}
    if IS_WINDOWS:
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200))
    else:
        kw["start_new_session"] = True
    C.APP_DIR.mkdir(parents=True, exist_ok=True)
    out = open(LOG_PATH, "a")
    subprocess.Popen([sys.executable, "-m", "automations.icd_alerts.resume_push",
                      "--scheduled", "--test-office", str(kick["office"])],
                     stdout=out, stderr=subprocess.STDOUT, **kw)
    log("resume push TEST RUN started for office %s (%s)" % (kick["office"], kid))
    return True


def maybe_kick(log=print) -> bool:
    """Called from every agent tick. Starts a push in its OWN process when one
    is due, and returns at once -- a push can take many minutes and must never
    hold up a credit-check sweep."""
    try:
        _heartbeat(log=log)
    except Exception:  # noqa: BLE001 -- the telling, never the work
        pass
    try:
        if _maybe_test_kick(log):
            return True
    except Exception:  # noqa: BLE001 -- a test request never costs a push
        pass
    if not enabled() or not due():
        return False
    root = Path(__file__).resolve().parents[2]
    kw = {"cwd": str(root), "stdin": subprocess.DEVNULL}
    if IS_WINDOWS:
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess,
                                         "CREATE_NEW_PROCESS_GROUP", 0x200))
    else:
        # Out of the tick's process group: launchd kills what is left in a
        # job's group when the job exits (Lucy 2, 2026-09-22).
        kw["start_new_session"] = True
    try:
        C.APP_DIR.mkdir(parents=True, exist_ok=True)
        out = open(LOG_PATH, "a")
        subprocess.Popen([sys.executable, "-m",
                          "automations.icd_alerts.resume_push",
                          "--live", "--scheduled"],
                         stdout=out, stderr=subprocess.STDOUT, **kw)
    except Exception as e:  # noqa: BLE001 — never lose a sweep to this
        log("resume push could not start: %s" % type(e).__name__)
        return False
    log("resume push started in the background")
    return True


# --- Lucy's Chrome -------------------------------------------------------------
def chrome_path() -> Optional[str]:
    if IS_MAC:
        for app in ("/Applications/Google Chrome.app",
                    str(Path.home() / "Applications" / "Google Chrome.app")):
            if Path(app).exists():
                return app
        return None
    if IS_WINDOWS:
        for base in (os.environ.get("ProgramFiles"),
                     os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA")):
            if base:
                exe = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
                if exe.exists():
                    return str(exe)
    return None


def _port_alive(port: int = 0) -> bool:
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/version" % (port or PORT),
                timeout=2):
            return True
    except Exception:  # noqa: BLE001
        return False


def launch_chrome(url: str, background: bool, profile=None,
                  port: int = 0) -> bool:
    """Start Lucy's Chrome on its own profile. In the background it never takes
    focus. False = it could not start (no Chrome, or nobody is logged in to the
    computer, which a real browser needs).

    `profile` and `port` name WHICH browser, and they default to the push's.
    The onboarding board runs its own (`icd_onboarding.board_chrome`) so that
    nothing either of them does can reach the other's tabs; everything that
    makes a browser usable on somebody's office computer -- the background
    flags, the stale singleton locks, the "is anybody logged in to this Mac"
    answer, the Windows startupinfo -- is here, and a second copy of it would
    be the one that rots.
    """
    app = chrome_path()
    if not app:
        _log("Google Chrome is not installed on this computer")
        return False
    profile = PROFILE_DIR if profile is None else profile
    port = port or PORT
    profile.mkdir(parents=True, exist_ok=True)
    for lock in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        try:
            (profile / lock).unlink()
        except OSError:
            pass
    args = ["--user-data-dir=%s" % profile,
            "--remote-debugging-port=%d" % port,
            "--no-first-run", "--no-default-browser-check", "--disable-sync",
            "--hide-crash-restore-bubble", "--window-size=1400,900"]
    args += _BACKGROUND_FLAGS + [url]
    if IS_MAC:
        # -n: a separate Chrome from theirs. -g -j: in the background,
        # hidden. Chrome still pulls itself forward once it is up, which is
        # what _FocusGuard is for.
        cmd = ["open", "-n"] + (["-g", "-j"] if background else []) + \
              ["-a", app, "--args"] + args
        rc = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL).returncode
        if rc != 0:
            _log("could not open Chrome -- is anybody logged in to this Mac?")
            return False
    else:
        kw = {}
        if IS_WINDOWS:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 7 if background else 1   # 7 = minimized, no focus
            kw["startupinfo"] = si
            kw["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0x8)
        subprocess.Popen([app] + args, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **kw)
    for _ in range(30):
        if _port_alive(port):
            return True
        time.sleep(1)
    _log("Chrome started but never answered")
    return False


def minimize(ctx, page) -> None:
    """Send this tab's window to the Dock / taskbar."""
    try:
        cdp = ctx.new_cdp_session(page)
        win = cdp.send("Browser.getWindowForTarget")
        cdp.send("Browser.setWindowBounds",
                 {"windowId": win["windowId"],
                  "bounds": {"windowState": "minimized"}})
    except Exception:  # noqa: BLE001 — a visible window is not a failure
        pass


class _FocusGuard:
    """Mac only: give focus back when Lucy's Chrome takes it by itself.

    Right after Lucy opened something (expect()), and for the WHOLE walk once
    hold() is called. The 4-second windows alone let most of the walk through
    (Carlos, 2026-10-21: "for sure takes up the computer"): every resume read
    calls bring_to_front twice -- the Indeed tab forward, then the queue tab
    back -- and each one pulls Chrome in front of whatever he was doing,
    outside any window. So during a walk it hides her Chrome every time.

    STANDS DOWN when a person is needed: once Indeed's "verify you are human"
    box walls the walk (stand_down() turns true), Chrome is left alone so
    somebody can bring it forward and tick the box.
    """

    WINDOW_SECONDS = 4.0
    POLL_SECONDS = 0.1
    # Each poll spawns lsappinfo twice. Fine for 4 seconds; for a 15-minute
    # held walk it is CPU the person feels, so a held guard polls slower --
    # Chrome can show for up to a quarter second before it is hidden.
    HELD_POLL_SECONDS = 0.25

    def __init__(self, pids=None):
        """`pids` names the processes to hide; Lucy's Chrome by default.

        A callable, not a list, because the app may not have started yet when
        the guard does -- and because Octo Browser's phone lookup reuses this
        guard rather than growing a second copy of it (2026-11-23). Anything
        that must run a REAL browser on an office computer has the same
        problem and deserves the same answer.
        """
        import threading
        self._pid_source = pids or _lucy_pids
        self._until = 0.0
        self._pids = set()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._held = False
        self._stand_down = None
        self.stood_down = False
        self.hidden = 0

    def start(self):
        if IS_MAC:
            self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    def expect(self, seconds: float = WINDOW_SECONDS) -> None:
        self._pids = set(self._pid_source())
        self._until = max(self._until, time.time() + seconds)

    def hold(self, stand_down=None) -> None:
        """Keep Chrome hidden until stop(), or until stand_down() is true."""
        self._pids = set(self._pid_source())
        self._stand_down = stand_down
        self._held = True

    def _active(self) -> bool:
        if self._held and self._stand_down is not None:
            try:
                if self._stand_down():
                    self._held = False
                    self.stood_down = True
            except Exception:  # noqa: BLE001
                pass
        return self._held or time.time() < self._until

    def _loop(self):
        theirs = 0
        while not self._stop.is_set():
            if self._active():
                pid = _front_pid()
                if pid and (pid in self._pids or pid in _lucy_pids()):
                    # HIDE FIRST, THEN HAND BACK. Measured 2026-10-05:
                    #   hide first   -> Lucy in front ~75ms per window, then
                    #                   whatever macOS picks next (often THEIR
                    #                   Chrome) for ~0.4s, then the right app
                    #   hand back 1st -> Lucy in front ~0.5s per window
                    # Hiding alone never got the right app back, so both.
                    _hide_app(pid)
                    if theirs:
                        _activate_app(theirs)
                    self.hidden += 1
                elif pid:
                    theirs = pid
            self._stop.wait(self.HELD_POLL_SECONDS if self._held
                            else self.POLL_SECONDS)


def _lucy_pids(profile=None):
    try:
        out = subprocess.run(
            ["pgrep", "-f",
             "user-data-dir=%s" % (PROFILE_DIR if profile is None else profile)],
            capture_output=True, text=True).stdout
        return [int(x) for x in out.split()]
    except Exception:  # noqa: BLE001
        return []


def _front_pid() -> int:
    """The app in front, by pid. lsappinfo, because Lucy's Chrome and theirs
    have the same name and bundle id -- System Events reports the wrong one."""
    import re
    try:
        asn = subprocess.run(["lsappinfo", "front"], capture_output=True,
                             text=True).stdout.strip()
        out = subprocess.run(["lsappinfo", "info", "-only", "pid", asn],
                             capture_output=True, text=True).stdout
        found = re.findall(r"(\d+)", out)
        return int(found[-1]) if found else 0
    except Exception:  # noqa: BLE001
        return 0


def _hide_app(pid: int) -> None:
    """[[NSRunningApplication runningApplicationWithProcessIdentifier:] hide],
    through ctypes so the agent needs no extra package."""
    _running_app(pid, b"hide")


def _activate_app(pid: int) -> None:
    _running_app(pid, b"activateWithOptions:", 2)   # IgnoringOtherApps


def _running_app(pid: int, selector: bytes, arg=None) -> None:
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary(ctypes.util.find_library("AppKit"))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]

        def msg(restype, *argtypes):
            return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p,
                                    *argtypes)(("objc_msgSend", objc))
        app = msg(ctypes.c_void_p, ctypes.c_int)(
            objc.objc_getClass(b"NSRunningApplication"),
            objc.sel_registerName(b"runningApplicationWithProcessIdentifier:"),
            pid)
        if app and arg is None:
            msg(ctypes.c_bool)(app, objc.sel_registerName(selector))
        elif app:
            msg(ctypes.c_bool, ctypes.c_ulong)(
                app, objc.sel_registerName(selector), arg)
    except Exception:  # noqa: BLE001 — a visible window is not a failure
        pass


# --- signing in ----------------------------------------------------------------
def _rqst_tokens(ctx):
    return [c["name"][len("rqst_"):] for c in ctx.cookies()
            if c.get("name", "").startswith("rqst_")]


_OFFICE_TITLE = re.compile(r"\((\d{3,6})\)\s*-?\s*$")


def _signed_in_here(page, ctx) -> bool:
    """On the office console -- by the office switcher (#searchMC), OR, for a
    login that sees ONE office, by the office page itself.

    AN OFFICE-ONLY LOGIN HAS NO SWITCHER (10/25 test run): Jennifer's and
    Rashad's computers landed on "Figspire Management, Inc. (23132) -" and
    "Elevate Specialized Acquisitions, Inc (23411) -" and were reported as
    "sign-in failed", because the proof was #searchMC and only an account that
    sees many offices has one -- the exact office-only login Megan wants every
    office on. So the office page counts too: a live session token (rqst_
    cookie) AND a title naming an office id. Which office it is gets decided
    later by the Office ID banner on the queue (_pin_office), never here."""
    try:
        if page.locator(CONSOLE).count() > 0:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        title = page.title() or ""
    except Exception:  # noqa: BLE001
        return False
    return bool(_OFFICE_TITLE.search(title)) and bool(_rqst_tokens(ctx))


def _on_console(page, ctx) -> bool:
    """On the office console, or one token hop from it. A page that rendered
    is not proof -- a wrong username renders one too."""
    if _signed_in_here(page, ctx):
        return True
    for tok in _rqst_tokens(ctx):
        try:
            page.goto("%s?rqst=%s&p=701" % (AS_BASE, tok),
                      wait_until="domcontentloaded", timeout=25_000)
        except Exception:  # noqa: BLE001
            continue
        for _ in range(10):
            if _signed_in_here(page, ctx):
                return True
            page.wait_for_timeout(1000)
    return False


def sign_in(page, ctx, log=_log, profile=None) -> bool:
    """Reach this office's AppStream console as THEIR account.

    `profile` is the browser profile being signed in, and it matters: the
    marker that says whose account this browser already holds lives in it.
    The board's browser is a second profile, so its first run signs itself in
    -- by itself, the way `resources/lucy-login-standard.md` says every login
    on these machines does.
    """
    from automations.shared import ownerville_knocks as K
    cr = C.appstream_creds()
    if not cr:
        log("no AppStream login saved on this computer")
        return False
    profile = PROFILE_DIR if profile is None else profile
    marker = profile / ".appstream_account"
    try:
        last = marker.read_text().strip() if marker.exists() else ""
    except OSError:
        last = ""
    if last != cr["username"]:
        # A session another username left here is not this office's.
        ctx.clear_cookies()
    else:
        try:
            page.goto(AS_BASE, wait_until="domcontentloaded", timeout=45_000)
        except Exception:  # noqa: BLE001
            pass
        if _on_console(page, ctx):
            _note_signin(profile, "kept")
            return True

    log("signing in to AppStream as %s" % cr["username"])
    # NEVER AN EMPTY FORM (12/9, Raf + Trang from ~7:40): the form went in
    # while the security box was still thinking, and AppStream sent back a
    # fresh login page. Wait for the box's own pass; if it never comes, a
    # fresh page gets a fresh box -- ONE more go, then the next tick.
    tries = []
    for attempt in (1, 2):
        try:
            K.login(page, cr["username"], cr["password"], log=log,
                    url=AS_HOME, wait_for_pass=True)
            tries.append("sent")
            break
        except K.SecurityCheckPending as e:
            tries.append("check never passed")
            log("%s (try %d of 2)" % (e, attempt))
        except Exception as e:  # noqa: BLE001
            tries.append(type(e).__name__)
            log("the AppStream sign-in page did not behave (%s)"
                % type(e).__name__)
            break
    deadline = time.time() + LOGIN_POLL_SECONDS
    while time.time() < deadline:
        if _on_console(page, ctx):
            try:
                marker.write_text(cr["username"])
            except OSError:
                pass
            log("AppStream is signed in")
            _note_signin(profile, "in", tries)
            return True
        page.wait_for_timeout(5000)
    global LAST_SIGNIN_PAGE
    LAST_SIGNIN_PAGE = describe_page(page, ctx)
    _note_signin(profile, "failed", tries, page=page)
    log("Lucy could not confirm the AppStream office page. What her Chrome "
        "showed:")
    for line in LAST_SIGNIN_PAGE.splitlines():
        log("  " + line)
    return False


# WHAT THE PAGE WAS, WHEN THE PROOF FAILS. Drew, 2026-10-06: Lucy signed in --
# he watched AppStream open -- and the check still said "never opened". The
# proof is #searchMC, the office SWITCHER, and every account it was learned on
# sees many offices; an office's own login sees one. Whether that page has no
# switcher is a guess until we see it, so a failure now says what was there.
LAST_SIGNIN_PAGE = ""
SIGNIN_SHOT = C.APP_DIR / "resume-push-signin.png"


def _no_tokens(url: str) -> str:
    """rqst is a live session token: it never leaves the machine."""
    import re
    return re.sub(r"(rqst=)[^&#]+", r"\1<hidden>", url or "")


def describe_page(page, ctx) -> str:
    """URL (token hidden), title, the markers that decide signed-in, and the
    opening text. Never raises; a screenshot stays on this computer."""
    from automations.shared import ownerville_knocks as K
    out = []

    def add(label, fn):
        try:
            out.append("%s: %s" % (label, fn()))
        except Exception as e:  # noqa: BLE001
            out.append("%s: ? (%s)" % (label, type(e).__name__))

    add("url", lambda: _no_tokens(page.url))
    add("title", lambda: page.title())
    add("office switcher #searchMC", lambda: page.locator(CONSOLE).count())
    add("password box", lambda: page.locator(K._PASSWORD_SELECTOR).count())
    add("security check frame", lambda: page.locator(
        'iframe[src*="challenges.cloudflare"]').count())
    add("security check pass", lambda: K.security_check_state(page))
    add("session cookies (rqst_)", lambda: len(_rqst_tokens(ctx)))
    add("tabs", lambda: len(ctx.pages))
    add("text", lambda: " ".join(page.inner_text("body").split())[:300])
    try:
        page.screenshot(path=str(SIGNIN_SHOT))
        out.append("screenshot on this computer: %s" % SIGNIN_SHOT)
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(out)


# A CHROME WITH NO WINDOW CANNOT BE DRIVEN. On a Mac, closing Lucy's last
# Chrome window leaves Chrome running -- port 9247 still answers -- but Chrome
# unloads the profile behind it, and connect_over_cdp then dies on its first
# call: "Protocol error (Browser.setDownloadBehavior): Browser context
# management is not supported." Drew, 2026-10-06; reproduced here on Chrome
# 154 + patchright 1.60 (window open: fine; windows closed: that exact error).
# Not a version mismatch, and nothing a password can fix.
_NO_PROFILE = "context management is not supported"


def _page_count(port: int = 0) -> int:
    """Open tabs in Lucy's Chrome; -1 when it cannot be asked."""
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % (port or PORT),
                timeout=5) as r:
            return sum(1 for t in json.loads(r.read())
                       if t.get("type") == "page")
    except Exception:  # noqa: BLE001
        return -1


def _open_window(url: str, port: int = 0) -> bool:
    """Ask Lucy's Chrome for a new window over plain HTTP. That loads her
    profile again, which is all connect_over_cdp was missing. Measured: it
    brings a windowless Chrome back without restarting it, on any OS."""
    import urllib.parse
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/json/new?%s"
            % (port or PORT, urllib.parse.quote(url, safe=":/?=&")),
            method="PUT")
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:  # noqa: BLE001
        return False
    for _ in range(10):
        if _page_count(port) > 0:
            return True
        time.sleep(0.5)
    return False


MAX_TABS = 4


def _trim_tabs(keep: int = MAX_TABS, port: int = 0) -> int:
    """Close Lucy's extra tabs over plain HTTP BEFORE taking control (Raf's
    MacBook 11/30: connect_over_cdp hung 180s nine times -- 'ws connected',
    then nothing -- and every crash quit Chrome, so every next run met a fresh
    Indeed check). Taking control attaches to every open tab; walled Indeed
    pages kept for a person and Resume Helper's tabs piled up. Keeps the
    first tab and the newest Indeed page. Returns how many were closed."""
    port = port or PORT
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % port, timeout=5) as r:
            pages = [t for t in json.loads(r.read()) if t.get("type") == "page"]
    except Exception:  # noqa: BLE001
        return 0
    if len(pages) <= keep:
        return 0
    indeed = [t for t in pages if "indeed.com" in (t.get("url") or "")]
    save = {pages[0].get("id")}
    if indeed:
        save.add(indeed[0].get("id"))    # /json/list is newest-first
    closed = 0
    for t in pages:
        if t.get("id") in save:
            continue
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/json/close/%s"
                                        % (port, t.get("id")), timeout=5):
                closed += 1
        except Exception:  # noqa: BLE001
            pass
    return closed


def _connect(p, background: bool, url: str = AS_BASE, guard=None,
             profile=None, port: int = 0):
    """(browser, ctx, page) on Lucy's Chrome, starting it if needed.

    `profile` and `port` name WHICH browser; they default to the push's own.
    The onboarding board passes its own pair, and that is the whole reason
    this function grew them: it keeps `ctx.pages[0]` and CLOSES EVERY OTHER
    TAB, which is right for one runner and was wrong the moment an office
    started running its board in the Chrome the push walks Indeed in. Two
    runners in one browser is not something a lock can fix for good -- the
    loser gets `TargetClosedError` on a browser that is perfectly healthy --
    so they get a browser each ([[feedback_machines_never_depend_on_each_other]],
    applied to two jobs on one box).
    """
    profile = PROFILE_DIR if profile is None else profile
    port = port or PORT
    if guard:
        guard.expect(30)            # a cold Chrome takes a while to come up
    if _port_alive(port):
        if _page_count(port) == 0:
            _log("Lucy's Chrome was open with no window -- opening one")
            _open_window(url, port)
    elif not launch_chrome(url, background, profile=profile, port=port):
        return None, None, None
    cdp = "http://127.0.0.1:%d" % port
    try:
        n = _trim_tabs(port=port)
        if n:
            _log("closed %d extra tab(s) in Lucy's Chrome before connecting" % n)
    except Exception:  # noqa: BLE001
        pass
    try:
        browser = p.chromium.connect_over_cdp(cdp)
    except Exception as e:  # noqa: BLE001
        # The window check above can lose a race with a window closing; the
        # message is the proof, so give it one more window and one more try.
        if _NO_PROFILE not in str(e).lower() or not _open_window(url, port):
            raise
        _log("Lucy's Chrome had no window -- opened one, connecting again")
        browser = p.chromium.connect_over_cdp(cdp)
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    for extra in list(ctx.pages)[1:]:
        try:
            extra.close()
        except Exception:  # noqa: BLE001
            pass
    if background:
        if IS_MAC and guard:
            # A Chrome the installer left on screen gets tucked away -- unless
            # it is in front, which means somebody is looking at it.
            lucy = _lucy_pids(profile)
            if _front_pid() not in lucy:
                for pid in lucy:
                    _hide_app(pid)        # helpers are not apps; a no-op
            guard.expect()
            # The walk opens each Indeed resume in a tab of its own, and
            # Chrome comes forward with it. Give the focus straight back.
            ctx.on("page", lambda pg: guard.expect())
        else:
            minimize(ctx, page)
            ctx.on("page", lambda pg: minimize(ctx, pg))
    return browser, ctx, page


# --- the jobs ------------------------------------------------------------------
NO_CHROME = 3


def check_login(log=_log) -> int:
    """For the installer: sign in where they can see it. 0 ok, 1 no, 2 none,
    3 Lucy's Chrome would not open (so the login was never even tried)."""
    if not C.appstream_creds():
        log("no AppStream login saved on this computer")
        return 2
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser, ctx, page = _connect(p, background=False)
        if not page:
            return NO_CHROME
        # THE RED BAR (Megan's recap, 2026-10-20). This is the one AppStream
        # sign-in a person watches, and the helpful thing to do with a
        # half-finished login is finish it -- which is what breaks it. Only
        # here: it rides this connection, so the scheduled push, where a
        # person may be asked to tick Indeed's box, never shows it.
        from automations.shared import browser_banner
        browser_banner.attach(ctx, detail=(
            "Lucy is signing herself in to AppStream. The security check "
            "clears by itself in 20-30 seconds. Don't type anything and "
            "don't click the box -- just leave this window alone."))
        return 0 if sign_in(page, ctx, log) else 1


# --- when the setup check fails ------------------------------------------------
# Drew, 2026-10-06: the setup screen said "Resume pushing  failed (Error)" and
# nothing else. "Error" is patchright's base class -- it named the library,
# not the problem -- and the message holding the real reason was thrown away,
# with nothing sent to us. Raf was sure the login was right, and it probably
# was: a wrong login says "still needs signing in", never "failed".
_CLOSED = ("has been closed", "target closed", "browser closed",
           "connection closed", "browser has disconnected")


# A STUCK CHROME HEALS ITSELF (Raf's MacBook, 2026-11-05: Lucy's Chrome had
# been up 38 hours; from 7:44am connect_over_cdp timed out, then every run for
# two hours died on "Network.setCacheDisabled ... session closed" -- Chrome
# alive, its control port dead, and nothing ever restarted it). A crash that
# says Lucy cannot drive her own Chrome quits THAT Chrome (her profile only,
# never the person's), so the next run launches a fresh one.
_STUCK_SIGNS = ("connect_over_cdp", "session closed", "target closed",
                "browser has been closed", "setcachedisabled",
                "websocket", "econnrefused")


def _hang_snapshot() -> str:
    """WHY DID LUCY'S CHROME STOP ANSWERING? (Megan 2026-11-30: "why is it
    hung? this can't keep happening"). Taken right before a stuck Chrome is
    quit: the open tabs, Chrome's CPU and run state, and whether macOS had it
    napping (a hidden app on a MacBook). Never raises."""
    bits = []
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % PORT,
                                    timeout=5) as r:
            tabs = [t for t in json.loads(r.read()) if t.get("type") == "page"]
        bits.append("tabs=%d" % len(tabs))
        bits.append("urls=" + "|".join((t.get("url") or "")[:60] for t in tabs[:8]))
    except Exception as e:  # noqa: BLE001
        bits.append("tabs=? (%s)" % type(e).__name__)
    if not IS_WINDOWS:
        try:
            pids = _lucy_pids()
            bits.append("procs=%d" % len(pids))
            if pids:
                out = subprocess.run(["ps", "-o", "pid=,%cpu=,stat=,etime=", "-p",
                                      ",".join(str(p) for p in pids[:12])],
                                     capture_output=True, text=True, timeout=10).stdout
                top = sorted((l.split() for l in out.splitlines() if l.strip()),
                             key=lambda x: -float(x[1]) if len(x) > 1 else 0)[:3]
                bits.append("cpu=" + ";".join(" ".join(x) for x in top))
        except Exception as e:  # noqa: BLE001
            bits.append("ps=? (%s)" % type(e).__name__)
        if IS_MAC:
            try:
                owner = _port_owner_pid()
                if owner:
                    info = subprocess.run(["lsappinfo", "info", "-only",
                                           "ApplicationType,LSUIElement,IsHidden,AppNap",
                                           "-app", "pid=%d" % owner],
                                          capture_output=True, text=True,
                                          timeout=10).stdout.strip()
                    bits.append("app=" + " ".join(info.split())[:160])
                pm = subprocess.run(["pmset", "-g", "batt"], capture_output=True,
                                    text=True, timeout=10).stdout
                bits.append("power=" + ("battery" if "Battery Power" in pm else "AC"))
            except Exception as e:  # noqa: BLE001
                bits.append("mac=? (%s)" % type(e).__name__)
    return " ; ".join(bits)[:900]


def _is_stuck_chrome(e: BaseException) -> bool:
    low = ("%s %s" % (type(e).__name__, e)).lower()
    return any(s in low for s in _STUCK_SIGNS)


def _board_pass_running() -> bool:
    """Is this box's onboarding board reading ApplicantStream right now?

    NOT THE SAME CHROME ANY MORE, and still worth asking. Until 2026-12-03
    the board read through this browser, and the reason for this check was
    that quitting it or walking into it mid-read took the board's page,
    context and browser with it:

        page closed=True; context pages=0; browser connected=False

    The board has its own browser now (`icd_onboarding.board_chrome`), so
    neither can reach the other's tabs and that failure is gone at the root.
    WHAT IS STILL SHARED IS THE ACCOUNT. Both sign in to AppStream as the
    office's one login, and nothing here knows whether AppStream will hold two
    sessions for it at once; a session it drops is a walk or a read that fails
    for a reason neither job could explain. So they still take turns, which
    costs the push a tick and costs nobody a browser.

    The board pass holds `eco_job`'s lock for exactly as long as it is
    working, so this asks it. Unreadable, missing, or an older copy with no
    such module means no pass is running, which keeps the push's own recovery
    working.
    """
    try:
        from automations.icd_onboarding import eco_job as EJ
        return bool(EJ.board_lock_held())
    except Exception:  # noqa: BLE001 -- not an ECO box, or an older copy
        return False


def _take_chrome_lock() -> bool:
    """Claim this box's AppStream account for the push's walk. False = not an
    ECO box.

    THE SAME LOCK THE BOARD PASS TAKES, on purpose, and its reason moved on
    2026-12-03. It was written because the two drove one Chrome: `_connect`
    keeps `ctx.pages[0]` and closes every other tab, so the push closed the
    board's ApplicantStream tab and the board answered

        TargetClosedError: Locator.count: Target page, context or browser
        has been closed

    at `applicantstream._focus_search_box` -- the traceback Raf's box handed
    back on 2026-12-02 with an Indeed resume tab open beside AppStream in the
    same minute's probe. A lock makes two owners take turns, which is not the
    same as not colliding, and the symptom survived four releases of taking
    turns. The board has its own browser now, which is what actually fixed it.

    THIS LOCK STAYS FOR WHAT IS STILL SHARED: the office's one AppStream
    login. Two browsers signed in as it at the same moment is not something
    either job can see the far side of, so they do not try it.
    """
    try:
        from automations.icd_onboarding import eco_job as EJ
        # NAMED. Its walk is minutes long, and a board pass refused in that
        # window used to be told "the scheduled board pass is running", which
        # was not true of it.
        EJ.take_board_lock(owner="the resume push, walking Indeed")
        return True
    except Exception:  # noqa: BLE001 -- not an ECO box, or an older copy
        return False


def _drop_chrome_lock() -> None:
    try:
        from automations.icd_onboarding import eco_job as EJ
        EJ.drop_board_lock()
    except Exception:  # noqa: BLE001
        pass


def _quit_lucy_chrome(force: bool = False) -> int:
    """Kill Lucy's own Chrome (by its profile folder). Returns how many
    processes were asked to stop. Never touches another Chrome.

    WAITS FOR THE BOARD unless `force`. It can no longer take the board's
    browser with it -- that one is found by its own profile folder
    (`icd_onboarding.board_chrome`) and this pgreps the push's -- but a quit
    here is followed by a fresh sign-in, and that is the office's one
    AppStream account, which the board may be mid-read on. The board pass is
    minutes long, not hours; the next push tick quits it instead.
    """
    if not force and _board_pass_running():
        _log("Lucy's Chrome is being used by the onboarding board right now "
             "-- leaving it alone; the next run will quit it if it needs to")
        return 0
    try:
        if IS_WINDOWS:
            ps = ("Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
                  "Where-Object { $_.CommandLine -like '*%s*' } | "
                  "ForEach-Object { Stop-Process -Id $_.ProcessId -Force; 1 }"
                  % str(PROFILE_DIR).replace("'", "''"))
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                                 capture_output=True, text=True,
                                 timeout=60).stdout
            return out.count("1")
        pids = _lucy_pids()
        for pid in pids:
            try:
                os.kill(pid, 15)
            except OSError:
                pass
        time.sleep(3)
        for pid in _lucy_pids():
            try:
                os.kill(pid, 9)
            except OSError:
                pass
        return len(pids)
    except Exception:  # noqa: BLE001
        return 0


def explain_failure(e: BaseException) -> "tuple[str, str]":
    """(reason, hint) for a crash in the setup check, in plain words.

    The reason goes on the summary line; the hint says what to do. A cause we
    do not recognise keeps its own full message -- a guess would hide it.
    """
    msg = str(e).strip()
    low = msg.lower()
    if _NO_PROFILE in low:      # first: its call log can mention closing
        return ("Lucy's Chrome was running with no window open",
                "Quit Lucy's Chrome (right-click Chrome in the Dock > Quit), "
                "then run this again.")
    if any(s in low for s in _CLOSED):
        return ("Lucy's Chrome window was closed before the check finished",
                "Run this again and leave the Chrome window that opens alone "
                "until this screen says it is done.")
    if "connect_over_cdp" in low or ("127.0.0.1:%d" % PORT) in low:
        return ("could not take control of Lucy's Chrome (port %d)" % PORT,
                "Quit every Chrome window Lucy opened (right-click Chrome in "
                "the Dock > Quit), then run this again.")
    first = msg.splitlines()[0].strip() if msg else ""
    return ("%s: %s" % (type(e).__name__, first) if first
            else type(e).__name__, "")


def report_setup_failure(summary: str, detail: str = "", log=_log) -> bool:
    """File a failed setup check to #claudecorrections-and-requests, the same
    road the scheduled push's faults take. Not de-duplicated like those: a
    person runs setup by hand, so every failed run is news. Never raises."""
    try:
        from automations.icd_alerts import relay as R
        return R.report_fault("resume_push",
                              "Resume pushing setup failed: %s" % summary,
                              detail, log=log,
                              office_key=str(push_record().get("office_key")
                                             or ""))
    except Exception:  # noqa: BLE001
        return False


def _report_once(result: str, summary: str, detail: str = "") -> None:
    """To #claudecorrections-and-requests, never an office channel -- and only
    when the result CHANGES, or a 10-minute job repeats one fault all day."""
    st = _state()
    if st.get("reported") == result:
        return
    try:
        from automations.icd_alerts import relay as R
        R.report_fault("resume_push", summary, detail, log=_log,
                       office_key=str(push_record().get("office_key") or ""))
    except Exception:  # noqa: BLE001
        pass
    st["reported"] = result
    _save_state(st)


# --- the walk --------------------------------------------------------------------
def _point_walk_here(office_id: str, record: dict) -> None:
    """Aim the shared walk at THIS office, with THIS machine's rules.

    The walk's defaults are Carlos's office; applicant_push/offices.py
    rebinds them per office on the Lucys. Here the same rebinding, with the
    rules every office machine gets -- stated, never inherited:
      * never remove anyone for missing contact info (Carlos, 9/13),
      * never text an applicant (texting is 11580/23467 only, on Lucy 2),
      * never remove on a blocked or unreadable resume read.
    """
    from automations.oat_processing import config as OC
    OC.OFFICE_ID = str(office_id)
    OC.OFFICE_HINT = str(record.get("owner") or record.get("office_key") or "")
    OC.FILE_SUFFIX = "-%s" % office_id
    OC.WALK_DIAG_TAB = "OAT Walk Diag %s" % office_id
    OC.REMOVE_NO_PHONE = False
    OC.ALLOW_RETEXT = False
    OC.REMOVE_BLOCKED_READ = False
    # THE CLOCK IS THE LIMIT, NOT A COUNT (2026-12-13). A pass stopped at 60
    # applicants worked; on a deep queue that took the whole tick, and once each
    # applicant got faster the pass would have stopped early and sat idle until
    # the next tick while 150 waited. The walk's own deadline still ends it.
    OC.MAX_PER_RUN = max(int(getattr(OC, "MAX_PER_RUN", 60) or 60), 100)
    OC.PREFILL_ONLY = bool(PREFILL)
    # CARLOS'S OWN RULES FOR HIS OWN OFFICE (2026-12-13): no-contact removal
    # only when the resume AND Indeed were both seen without a number, at most
    # one a week; the 9/13 "no one removed for no contact info" stays for
    # every other office.
    OC.REMOVE_NO_CONTACT_CONFIRMED = str(office_id) in NO_CONTACT_OFFICES
    OC.OVERRIDE_WHEN_OFFERED = str(office_id) in OVERRIDE_OFFICES
    _wm = walk_minutes(record)
    OC.MAX_WALK_SECONDS = _wm * 60
    OC.WALK_DEADLINE_EPOCH = time.time() + _wm * 60


def _pin_office(seen: Optional[str], record: dict) -> "tuple[bool, str]":
    """(ok, why). Is the queue on screen THIS office's, by the number stated
    in PUSH_OFFICES? Checked before a single applicant is read; the walk then
    re-checks the banner before every click."""
    got = _listed(record)
    if not got:
        return False, "this office is not in PUSH_OFFICES"
    if not seen:
        return False, "no Office ID on the One App at a time page"
    if seen != got[0]:
        return False, ("AppStream shows office %s, but this computer pushes "
                       "office %s" % (seen, got[0]))
    return True, ""


def _keep_minimized(ctx):
    """Windows: put Lucy's Chrome back in the taskbar every time the walk
    brings a tab to the front (the Mac guard does the same job by hiding).
    Patched on the Page class for THIS process only -- the office push is
    the only thing running in it. Returns the undo."""
    try:
        from patchright.sync_api._generated import Page
    except Exception:  # noqa: BLE001
        return lambda: None
    original = Page.bring_to_front

    def bring_to_front(self, *a, **k):
        out = original(self, *a, **k)
        try:
            from automations.oat_processing import run as OAT
            if not OAT._cf_walled():     # a person may need it now
                minimize(ctx, self)
        except Exception:  # noqa: BLE001
            pass
        return out
    Page.bring_to_front = bring_to_front
    return lambda: setattr(Page, "bring_to_front", original)


def _walled() -> bool:
    try:
        from automations.oat_processing import run as OAT
        return bool(OAT._cf_walled())
    except Exception:  # noqa: BLE001
        return False


# A READ FIX MEANS THE "NO NUMBER" LIST IS WRONG. Bump this when a change lets
# the walk read numbers it could not before, and the next walk on every office
# computer re-reads everyone it had written off -- once, not every run (the
# list exists so dead-end resumes are not reopened every ten minutes).
#   2026-10-22-mac-ocr: the Mac reads picture resumes itself (Jorge Banos).
#   2026-10-22-mac-pdf: the Mac reads downloaded PDF resumes itself -- office
#     computers have no PDF library, so every PDF read as "no phone".
READ_FIX = "2026-10-22-mac-pdf"

# ONE OFFICE ASKS FOR A FRESH READ (Carlos 2026-11-15, 30 still waiting at
# 8:40pm, 19 of them filed "no phone number anywhere": "it just needs to try
# to read through the resumes again to get all the information"). A confirmed
# no-number resume is otherwise left alone for a week. Put the office here
# with a new stamp and its NEXT walk re-reads everyone it had written off --
# once, the same archive-not-delete reset as READ_FIX, and no other office is
# touched. Bump the stamp to ask again.
RECHECK_BY_OFFICE = {"11580": "2026-11-15"}


def _recheck_once_per_fix(OAT, office: Optional[str] = None) -> None:
    st = _state()
    asked = RECHECK_BY_OFFICE.get(str(office or ""))
    done = st.get("recheck_office") or {}
    if not isinstance(done, dict):
        done = {}
    fix_due = st.get("recheck_for") != READ_FIX
    office_due = bool(asked) and done.get(str(office)) != asked
    if not (fix_due or office_due):
        return
    try:
        OAT.reset_nophone_cache()   # renames to .bak, never deletes
    except Exception as e:  # noqa: BLE001
        _log("could not clear the no-number list: %s" % type(e).__name__)
        return
    if office_due:
        _log("office %s asked for a fresh read (%s) -- re-reading everyone "
             "filed as no number" % (office, asked))
        done[str(office)] = asked
        st["recheck_office"] = done
    st["recheck_for"] = READ_FIX
    _save_state(st)


def _walk(page, live: bool, record: dict) -> dict:
    """One walk of the office's One App at a time queue. Returns
    {'reached', 'office', 'rc', 'sent', 'walled', 'why'}."""
    from automations.oat_processing import run as OAT
    OAT.attach_dialog_accept(page)
    # A LOGIN THAT SEES MANY OFFICES (Carlos's computer holds the six-office
    # `Lucy Resume Pushing`, Megan 2026-10-20: "fine for his") lands on
    # whichever office it was on last, and Lucy 2/4 move that same account
    # around all day. So switch to THIS office first, with the Lucys' own
    # switch. An office-only login has no switcher (#searchMC) and skips this.
    # The banner check below still decides; the switch only makes it pass.
    #
    # BEST EFFORT, AND NEVER WHEN ALREADY THERE (Carlos's computer, 10/21
    # 7:53-9:45am: five runs crashed in _switch_office waiting for "11580" in
    # the office search list). A relay stays on ONE office, so after its first
    # switch every run starts already on it, and the list does not offer it
    # back. Lucy 2 never met this: she moves between offices every tick. So:
    # skip the switch when the console title already names the office, and a
    # switch that fails is logged, not fatal -- the Office ID banner on the
    # One App at a time page (_pin_office, below) is what decides.
    listed = _listed(record)
    if listed and page.locator(CONSOLE).count() > 0:
        try:
            title = page.title() or ""
        except Exception:  # noqa: BLE001
            title = ""
        if "(%s)" % listed[0] in title:
            _log("already on office %s -- no switch needed" % listed[0])
        else:
            from automations.recruiting_report import fetch_office as FO
            try:
                ok = FO._switch_office(page, listed[0], "")
            except Exception as e:  # noqa: BLE001
                ok = False
                _log("office switch raised %s -- the Office ID check decides"
                     % type(e).__name__)
            if not ok:
                _log("could not switch to office %s; checking which office "
                     "the queue shows" % listed[0])
    if not OAT.open_oat(page):
        return {"reached": False, "why": "could not open One App at a time"}
    page.wait_for_timeout(1500)
    seen = OAT.office_on_page(page)
    ok, why = _pin_office(seen, record)
    if not ok:
        return {"reached": True, "office": seen, "rc": 2, "why": why}
    _point_walk_here(seen, record)
    _recheck_once_per_fix(OAT, seen)
    batch = {}
    if live:
        # The Await text's interview times follow the clock (Carlos 10/28;
        # Megan: every office that pushes). Only offices with their windows on
        # file are touched; a failed edit is logged and never stops the push.
        try:
            from automations.oat_processing import await_template as AT
            AT.set_logger(_log)
            AT.ensure_await_template(page, seen, apply=True)
        except Exception as e:  # noqa: BLE001
            _log("await template step skipped: %s" % type(e).__name__)
    before = len(OAT._ACTIVITY_ROWS)
    OAT.LAST_WALK = {}
    # LEAVE INDEED'S BOX UP FOR THE PERSON THE DM ASKS (Megan 2026-11-04 on
    # Raf's MacBook: "nothing is popped up to clear"). The box only existed
    # during the walk's 150s wait, then the tab closed -- 40 walled runs and
    # nothing for anyone to tick. From the run that sends the DM on, a walled
    # read keeps its tab and puts it in front IN LUCY'S CHROME when the walk
    # ends; it never pulls Chrome over what the person is doing.
    # THIS OFFICE'S COUNT, not the computer's (Raf 12/9): see office_walls.
    try:
        OAT.KEEP_WALL_TAB = (office_wall_streak(seen) >= WALL_RUNS - 1)
    except Exception:  # noqa: BLE001
        OAT.KEEP_WALL_TAB = False
    # A REQUESTED TEST RUN SKIPS THE WALK (Megan 2026-11-27: "why can't it be
    # done now?") -- it is there to try the batch, which runs right after.
    OAT.config.PREFILL_ONLY = bool(PREFILL)
    rc = 0 if _TEST_ONLY else OAT.run_walk(page, live=live or PREFILL)
    if OAT.wall_tab_kept():
        OAT.show_wall_tab()
        _log("left Indeed's 'Verify you are human' page open in Lucy's Chrome")
    walk = dict(OAT.LAST_WALK or {})
    if live and not PREFILL and not _TEST_ONLY and str(seen) in SPAM_SWEEP_OFFICES:
        try:
            OAT.sweep_noreply_spam(page, live=True)
        except Exception as e:  # noqa: BLE001 -- never costs the pass
            _log("no-reply spam sweep skipped: %s" % type(e).__name__)
    # The day's LAST push leaves tomorrow morning's text in place, so anyone
    # texted when the AI's hours open is offered that day's slots.
    if live:
        try:
            from automations.oat_processing import await_template as AT
            if AT.last_push_of_day(seen, EVERY_MINUTES):
                AT.ensure_await_template(page, seen, apply=True,
                                         next_morning=True)
        except Exception as e:  # noqa: BLE001
            _log("next-morning await step skipped: %s" % type(e).__name__)
    rows = OAT._ACTIVITY_ROWS[before:] if live else []
    sent = sum(1 for r in rows if len(r) > 5
               and str(r[5]).startswith("sent"))
    # RESUME HELPER BATCH, TRIAL (Megan 2026-11-25, Raf's 24065 only), AFTER
    # the one-at-a-time walk: run first it left the page on AppStream's v2
    # screens and the 10:25 run could not get back to One App at a time, so
    # nothing was pushed or reported. Here a stuck page costs nothing -- the
    # next run reconnects from the console. See batch_push.py.
    try:
        from automations.icd_alerts import batch_push as BP
        if BP.mode_for(seen):
            BP.set_logger(_log)
            BP.TRY_APPSTREAM_EXTRACT = bool(_TEST_ONLY)
            # A requested test run presses Start too: the batch only fills in
            # phone numbers (no send), so it is safe to try outside push hours.
            batch = BP.run(page, seen, PROFILE_DIR, live_allowed=live or _TEST_ONLY,
                           signin=lambda pg: sign_in(pg, pg.context))
            sent += int(batch.get("sent") or 0)
    except Exception as e:  # noqa: BLE001 -- the trial never costs the walk
        _log("batch trial skipped: %s" % type(e).__name__)
        batch = {"error": type(e).__name__}
    return {"reached": True, "office": seen, "rc": rc, "sent": sent,
            "queue_start": walk.get("start"), "queue_end": walk.get("end"),
            "unconfirmed": int((walk.get("counts") or {}).get(
                "send_unconfirmed", 0)),
            "walled": bool(OAT._cf_walled()),
            "why_left": dict(walk.get("why_left") or {}),
            "batch": batch,
            "cf": dict(getattr(OAT, "CF_STATS", {}) or {}),
            "why": "" if rc == 0 else "the walk stopped (rc=%s)" % rc}


# INDEED'S HUMAN CHECK -> A DM TO THE PEOPLE WHO CAN TICK IT (Megan
# 2026-10-21). Filed as stage "signin-indeed": the poster turns that into ONE
# group DM to the owner, their helpers, Megan and Eve (post.SYSTEMS "indeed"),
# once a day, never the corrections channel.
#
# NOT ON THE FIRST WALLED RUN. Indeed's box often clears by itself on the next
# fresh session -- Carlos's came up at 1:07pm on 10/21 and he watched it push
# again by 1:43 with nobody touching it. A DM for that is noise that teaches
# people to ignore the one that matters, so it waits for WALL_RUNS in a row.
# 2, down from 3 (Megan 2026-10-29: "I want to catch issues as early as
# possible"): at one run every 15 minutes, 3 meant 30-45 minutes of no
# pushing before anyone heard; 2 is 15-30, still past a one-off blip.
WALL_RUNS = 2


# A CHROME THAT STAYS WALLED GETS RESTARTED (Raf's MacBook, 11/24-11/25:
# Lucy's Chrome up ~7 days and self-updated 156 -> 158 underneath; Indeed's
# check came up on every run, never cleared, and there was no box on screen
# for Megan to tick). Every RESTART_AFTER_WALLS walled runs in a row, the
# Chrome is quit after the run; the next one starts fresh, which is what
# clears a stale session. Lucy's own profile only.
RESTART_AFTER_WALLS = 4
# ONLY A STALE CHROME (Megan 2026-11-25 evening: "it's blocking a lot of human
# clears"). Restarting every 4th walled run also quit Chromes that had just
# been restarted or just been ticked -- a fresh Chrome always meets a new
# check, and the tick a person made went with it (Raf: restarted ~2:55pm,
# every run after walled). The week-old, self-updated Chrome was the case
# this was for, so only one up this long is restarted.
RESTART_MIN_AGE_MIN = 24 * 60

# APPSTREAM'S CHECK NEVER PASSING IS A DIFFERENT STALL (Raf 12/9, Megan: "yes
# build it"). From ~7:40 every sign-in in Raf's push Chrome sat on the
# security box -- two tries a run, 2.5 min each, never a pass -- while the
# board's Chrome on the SAME computer read ApplicantStream fine. So it is that
# browser, not the machine: quit it after such a run and the next run starts
# a fresh one. Nothing is lost by it -- a push that cannot sign in reads no
# Indeed page, so there is no person's Indeed tick to throw away. An hour's
# floor so a fresh Chrome that also cannot pass is not restarted every run.
CHECK_RESTART_MIN_AGE_MIN = 60


def check_restart_due(signin: Optional[dict],
                      chrome_up_min: Optional[int]) -> bool:
    """Quit this Chrome after the run? Only when EVERY try of the sign-in
    just recorded ended with the security check unpassed, and the Chrome has
    been up at least CHECK_RESTART_MIN_AGE_MIN."""
    if not signin or signin.get("how") != "failed":
        return False
    tries = signin.get("tries") or []
    if not tries or any(t != "check never passed" for t in tries):
        return False
    return chrome_up_min is not None and \
        chrome_up_min >= CHECK_RESTART_MIN_AGE_MIN


def restart_due(streak: int, chrome_up_min: Optional[int] = None) -> bool:
    if chrome_up_min is None or chrome_up_min < RESTART_MIN_AGE_MIN:
        return False
    return streak > 0 and streak % RESTART_AFTER_WALLS == 0


# COUNTED PER OFFICE (Raf's MacBook, 12/9; Megan: "yes, fix it"). One
# computer, three offices, one count: 24065 hit Indeed's check at 12:14, 12:41
# and 1:21 with 8 people stuck, but 11280 read clean in between, and every
# clean 11280 run put the count back to 0 -- so 24065 never reached two in a
# row, its box was never left up and nobody was asked to tick it. Megan was AT
# the laptop and found nothing to tick. Each office now keeps its own count for
# the kept tab, the DM and the "good to go"; `wall_streak` stays the computer's
# runs-in-a-row, which is what the stale-Chrome restart is about.
def office_walls(st: dict) -> dict:
    w = st.get("wall_streaks")
    return dict(w) if isinstance(w, dict) else {}


def office_wall_streak(office) -> int:
    try:
        return int(office_walls(_state()).get(str(office or "").strip()) or 0)
    except Exception:  # noqa: BLE001
        return 0


def _note_wall(walled: bool, office=None) -> None:
    st = _state()
    st["wall_streak"] = (int(st.get("wall_streak") or 0) + 1) if walled else 0
    walls = office_walls(st)
    key = str(office or "").strip()
    before = int(walls.get(key) or 0)
    streak = before + 1 if walled else 0
    walls[key] = streak
    st["wall_streaks"] = walls
    _save_state(st)
    if not walled and before >= WALL_RUNS:
        # CLEARED AFTER AN ALERT WENT OUT: the proof the poster needs for its
        # "good to go" (Megan 2026-10-21). A probe- stage is filed and never
        # posted (post.notify_faults), and post._SIGNIN_PROOF["indeed"] reads it.
        try:
            from automations.icd_alerts import relay as R
            R.report_fault("probe-indeed-clear",
                           "a push got past Indeed's check again",
                           "", log=_log, office_key=str(
                               push_record().get("office_key") or ""))
        except Exception:  # noqa: BLE001
            pass
        return
    # ONCE PER DAY WHILE IT LASTS, not only the moment the count hits the limit
    # (Megan 2026-10-30: "atef didn't get a dm alert"). His count carried over
    # from 10/29 (alerted 3:47pm) and walked past the limit, so the next
    # morning's block said nothing.
    if streak < WALL_RUNS:
        return
    today = dt.date.today().isoformat()
    if st.get("wall_alert_day") == today:
        return
    if night_now(None, key):
        return                  # nobody is at that desk at 2 AM; the first push alerts
    st["wall_alert_day"] = today
    _save_state(st)
    try:
        from automations.icd_alerts import relay as R
        R.report_fault(
            "signin-indeed",
            "Indeed is asking to verify a human on this office's computer "
            "(%d runs in a row); no phone numbers are being read" % streak,
            "Someone at that desk: click Lucy's Chrome in the Dock / taskbar "
            "and tick the box once. Nobody is removed meanwhile.",
            log=_log, office_key=str(push_record().get("office_key") or ""))
    except Exception:  # noqa: BLE001 -- the telling, never the work
        pass


# EVERY RUN SAYS WHAT IT DID (Megan 2026-10-21: "you should be able to know
# if it's running based on the number of apps. We need to know it's
# working!"). One quiet probe row per office per day on the relay -- the
# relay upserts on (office, day, stage, summary), so the summary is constant:
# Count = runs today, Last At = the last run, Detail = the newest numbers.
# Read by automations/push_report/run.py for the hourly push report. A
# probe- stage is filed, never posted (post.notify_faults).
STATS_STAGE = "probe-push-stats"


def stats_summary(record: dict, office: Optional[str]) -> str:
    """The relay row's summary for one office's numbers. The relay upserts on
    (office key, day, stage, summary), so a machine with several offices puts
    the office number in the SUMMARY ("push stats 11280") and keeps three rows.

    NOT in the office key: the relay only accepts a key that is enrolled, and
    "raf-11280" is not -- every stats row from Raf's computer was refused "not
    authorised" on 11/3 and the push report showed nothing (Megan: "check the
    push report bug now")."""
    if len(office_ids(record)) > 1 and office:
        return "push stats %s" % office
    return "push stats"


def _etime_min(et: str) -> Optional[int]:
    """ps etime '[[dd-]hh:]mm:ss' -> whole minutes (macOS and Linux)."""
    try:
        days, _, rest = et.strip().rpartition("-")
        parts = [int(x) for x in rest.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0)
        h, m, _s = parts
        return (int(days or 0) * 24 + h) * 60 + m
    except Exception:  # noqa: BLE001
        return None


def _port_owner_pid() -> Optional[int]:
    """The Chrome process Lucy actually drives: the one LISTENING on her
    control port. None when it cannot be told (or on Windows)."""
    if IS_WINDOWS:
        return None
    try:
        out = subprocess.run(["lsof", "-nP", "-iTCP:%d" % PORT,
                              "-sTCP:LISTEN", "-t"],
                             capture_output=True, text=True,
                             timeout=10).stdout.split()
        return int(out[0]) if out else None
    except Exception:  # noqa: BLE001
        return None


def _ppid(pid: int) -> int:
    try:
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)],
                             capture_output=True, text=True,
                             timeout=10).stdout.strip()
        return int(out) if out.isdigit() else 0
    except Exception:  # noqa: BLE001
        return 0


def _belongs_to(pid: int, root: int) -> bool:
    """Is `pid` the root process or one of its children/grandchildren?"""
    for _ in range(12):
        if pid == root:
            return True
        if pid <= 1:
            return False
        pid = _ppid(pid)
    return False


def _chrome_up_min() -> Optional[int]:
    """Minutes the Chrome Lucy DRIVES has been running, or None.

    Measured on the process holding her control port. The first version took
    the oldest process that named her profile folder, and on Raf's MacBook
    (11/5) it still read ~41 hours right after his Chrome was quit and a fresh
    one had taken over -- it was timing a leftover, not her Chrome."""
    try:
        owner = _port_owner_pid()
        if not owner:
            return None
        et = subprocess.run(["ps", "-o", "etime=", "-p", str(owner)],
                            capture_output=True, text=True).stdout.strip()
        return _etime_min(et)
    except Exception:  # noqa: BLE001
        return None


def _reap_stray_chrome() -> int:
    """Quit leftover processes of Lucy's profile that are NOT part of the
    Chrome she drives (an old Chrome that never fully went away keeps her
    profile busy -- the kind of thing that leaves a Chrome she cannot
    control). Only her profile; only when the live Chrome is known. Returns
    how many were stopped. Never raises."""
    try:
        owner = _port_owner_pid()
        if not owner:
            return 0
        n = 0
        for pid in _lucy_pids():
            if _belongs_to(pid, owner):
                continue
            try:
                os.kill(pid, 15)
                n += 1
            except OSError:
                pass
        return n
    except Exception:  # noqa: BLE001
        return 0


def _file_stats(out: dict, live: bool, sent_today: int, result: str) -> None:
    try:
        from automations.icd_alerts import relay as R
        try:
            from automations.oat_processing import await_template as AT
            await_text = dict(AT.LAST_RESULT)
        except Exception:  # noqa: BLE001
            await_text = {}
        rec = push_record()
        R.report_fault(STATS_STAGE, stats_summary(rec, out.get("office")),
                       json.dumps({
            "await": await_text,
            "office": out.get("office"), "live": bool(live),
            "start": out.get("queue_start"), "end": out.get("queue_end"),
            "sent_run": int(out.get("sent") or 0), "sent_today": sent_today,
            "unconfirmed": int(out.get("unconfirmed") or 0),
            "walled": bool(out.get("walled")), "result": result,
            "why_left": out.get("why_left") or {},
            "batch": out.get("batch") or {},
            "cf": out.get("cf") or {},
            "chrome": out.get("chrome") or "",
            "chrome_up_min": out.get("chrome_up_min"),
            "chrome_strays": out.get("chrome_strays") or 0,
            # times Lucy's Chrome came forward and had to be hidden
            "screen_taken": out.get("screen_taken"),
            "at": dt.datetime.now().strftime("%H:%M")}),
            log=_log, office_key=str(rec.get("office_key") or ""))
    except Exception:  # noqa: BLE001 -- the telling, never the work
        pass


# THE TO-DO LIST, FROM THE OFFICE'S OWN COMPUTER (Carlos 2026-11-15: the
# noon/4pm "recruiting to-do" post in his channel -- who the walk could not
# find a number for, grouped by the Indeed account they applied through --
# stopped the day 11580 left Lucy 2 for his computer, 10/20, and nobody
# noticed for 26 days). The walk still writes its flagged snapshot here
# (oat_processing/run._write_flagged_snapshot), but an office machine holds
# no Slack token by design, so the list sat on this disk. This files the
# snapshot through the relay as a quiet probe row, one per office per day
# (the relay upserts on office/day/stage/summary; Detail = the newest walk's
# list), and Lucy 1's poster renders and posts it at noon and 4pm
# (automations/icd_alerts/push_todo.py). A probe- stage is filed, never
# posted as a fault (post.notify_faults).
TODO_STAGE = "probe-push-todo"
# relay._scrub cuts a detail at 6000 characters. Stay under it with room, and
# say how many names were left off rather than let the cut land mid-name.
TODO_DETAIL_MAX = 5500
# What the walk writes when a record came back without a name: it falls
# back to the applicant's EMAIL (oat_processing/run.py), and the relay
# scrubs every email address off a fault before it leaves the machine, so
# that would arrive as "[email]". Say the honest thing instead.
UNREADABLE_NAME = "(name unreadable \u2014 find them in the queue)"


def todo_summary(record: dict, office: Optional[str]) -> str:
    """The relay row's summary for one office's list -- same shape and same
    reason as stats_summary: a machine with several offices (Raf's) keeps
    one row per office by putting the number in the SUMMARY, never in the
    office key (the relay refuses a key that is not enrolled)."""
    if len(office_ids(record)) > 1 and office:
        return "push todo %s" % office
    return "push todo"


def _account_domain(account) -> str:
    """'jobs@fasttrack-strategies.com' -> 'fasttrack-strategies.com'.

    The relay scrubs EVERY email address off a fault before it leaves the
    machine (relay._scrub, "no customer data leaves the laptop"), so an
    account sent as its address would land as "[email]" and every name
    would fall under "No account listed". The post groups by the DOMAIN
    anyway (summary._account_name), so the domain is all that travels, and
    it survives the scrub untouched. Not a weakening of the scrub: it
    still runs on this, and an applicant's address never rides along."""
    a = str(account or "").strip().lower()
    return a.split("@", 1)[1].strip() if "@" in a else a


def _todo_entries(bucket) -> list:
    """[(name, domain, days, ad)] for one snapshot bucket. Tolerates the
    older shapes the snapshot has had (bare names; entries without days or
    ad)."""
    out = []
    for it in bucket or []:
        ad = ""
        if isinstance(it, dict):
            nm = str(it.get("name") or "").strip()
            dom = _account_domain(it.get("account"))
            days = it.get("days")
            ad = str(it.get("ad") or "").strip()[:40]
        else:
            nm, dom, days = str(it or "").strip(), "", None
        if not nm:
            continue
        if "@" in nm:
            nm = UNREADABLE_NAME
        if not isinstance(days, int) or isinstance(days, bool):
            days = None
        out.append((nm, dom, days, ad))
    return out


def todo_detail(body: dict) -> str:
    """The row's Detail cell: the body as compact JSON. ensure_ascii off so a
    name with an accent costs its own characters, not six (the 6000 cut
    applies to THIS string)."""
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def pack_todo(snap: dict, office, live: bool) -> dict:
    """The flagged snapshot, compact enough for one relay row.

    Names grouped under their account's domain, each as [name, days], so a
    hundred applicants across four accounts fit where a hundred
    {"name","account","days"} dicts would not. Carries what the post needs
    to label itself honestly (complete / covered / queue_start, the
    2026-09-13 partial-walk rule). When even the compact form is too long
    for the relay, names are dropped from the END of the longer bucket and
    counted in "cut", so the post can say "N more not shown" instead of
    arriving as half a JSON object."""
    flat = {"nophone": _todo_entries(snap.get("nophone")),
            "retext": _todo_entries(snap.get("retext"))}
    body = {"office": str(office or ""), "date": snap.get("date"),
            "at": snap.get("at"), "complete": bool(snap.get("complete", True)),
            "covered": snap.get("covered"),
            "queue_start": snap.get("queue_start"),
            "queue_total": snap.get("queue_total"),
            "live": bool(live), "nophone": {}, "retext": {}, "cut": 0}

    def _grouped(entries):
        groups = {}
        for nm, dom, days, ad in entries:
            groups.setdefault(dom, []).append([nm, days, ad] if ad else [nm, days])
        return groups

    while True:
        body["nophone"] = _grouped(flat["nophone"])
        body["retext"] = _grouped(flat["retext"])
        if len(todo_detail(body)) <= TODO_DETAIL_MAX:
            return body
        if not flat["nophone"] and not flat["retext"]:
            return body
        longer = ("nophone" if len(flat["nophone"]) >= len(flat["retext"])
                  else "retext")
        flat[longer].pop()
        body["cut"] += 1


def unpack_todo(body: dict) -> dict:
    """The poster's half: a relayed body back into the snapshot shape
    summary._entries_of reads -- {"nophone": [{"name","account","days"}],
    "retext": [...]} -- with the account as the domain the office sent
    (summary._account_name takes either spelling). Order within an account
    is the walk's own, which is all render_section keeps."""
    out = {}
    for bucket in ("nophone", "retext"):
        groups = body.get(bucket) or {}
        entries = []
        if isinstance(groups, dict):
            for dom, people in groups.items():
                for p in people or []:
                    if isinstance(p, (list, tuple)) and p:
                        ad = str(p[2]).strip() if len(p) > 2 and p[2] else ""
                        # "Name — Ad" so the person knows which posting to
                        # open; render_section adds "— N days" after it.
                        entries.append({"name": str(p[0]) + (" — " + ad if ad else ""),
                                        "account": str(dom or ""),
                                        "days": p[1] if len(p) > 1 else None})
        out[bucket] = entries
    return out


def _todo_snapshot(today: Optional[dt.date] = None) -> dict:
    """The flagged snapshot this office's walk left today
    (output/oat-flagged-<date><suffix>.json, suffix "-<office>" set by
    _point_walk_here), or {}. Read back from disk rather than from the
    walk's return: the FILE is the day's best list -- a partial walk never
    overwrites a complete one (_write_flagged_snapshot), and that rule
    should reach Slack unchanged."""
    from automations.oat_processing import config as OC
    today = today or dt.date.today()
    path = Path("output") / ("oat-flagged-%s%s.json"
                             % (today.isoformat(), OC.FILE_SUFFIX))
    try:
        return json.loads(path.read_text()) or {}
    except (OSError, ValueError):
        return {}


def _file_todo(out: dict, live: bool) -> None:
    """After a walk that finished, relay its to-do list. LIVE walks only: a
    dry-run office has nobody working a list we would post, and applicant
    names leave this machine only for an office that is really being
    pushed. Best effort, never raises -- the telling, never the work."""
    try:
        if not live or out.get("rc") != 0 or not out.get("office"):
            return
        snap = _todo_snapshot()
        if not snap:
            _log("no flagged snapshot today -- no to-do list to relay")
            return
        rec = push_record()
        body = pack_todo(snap, out.get("office"), live)
        from automations.icd_alerts import relay as R
        ok = R.report_fault(TODO_STAGE, todo_summary(rec, out.get("office")),
                            todo_detail(body), log=_log,
                            office_key=str(rec.get("office_key") or ""))
        n_num = sum(len(v) for v in body["nophone"].values())
        n_txt = sum(len(v) for v in body["retext"].values())
        _log("to-do list %s: %d need a number, %d need a manual text%s%s"
             % ("relayed" if ok else "NOT accepted by the relay", n_num, n_txt,
                "" if body["complete"] else " (partial walk)",
                ", %d more left off (row full)" % body["cut"]
                if body["cut"] else ""))
    except Exception as e:  # noqa: BLE001 -- the telling, never the work
        _log("could not relay the to-do list: %s" % type(e).__name__)


def push(live: bool, scheduled: bool = False,
         force_office: Optional[str] = None) -> int:
    """One push. 0 = done (or nothing to do), 1 = failed."""
    if not C.appstream_creds():
        _log("no AppStream login saved -- nothing to push with")
        return 1
    record = push_record()
    if _listed(record) is None:
        _log("office %r is not switched on for resume pushing yet "
             "(PUSH_OFFICES) -- nothing to do" % (record.get("office_key") or "?"))
        return 0
    if live and not armed(record):
        _log("DRY RUN: office %r is switched on for reading only "
             "(PUSH_OFFICES) -- nothing is sent" % record.get("office_key"))
        live = False
    global _CURRENT_OFFICE
    ids = office_ids(record)
    multi = len(ids) > 1
    if force_office and force_office in ids:
        global _TEST_ONLY
        _TEST_ONLY = True
        live = False                 # a requested test run sends nobody
        _CURRENT_OFFICE = force_office
        _log("TEST RUN (dry) for office %s" % force_office)
    elif multi:
        pick = pick_office(record=record)
        if pick is None and not scheduled:
            pick = ids[0]            # a hand run always does something
        if pick is None:
            _log("none of offices %s is due -- nothing to do" % ", ".join(ids))
            return 0
        _CURRENT_OFFICE = pick
        _log("this computer pushes %s; this run: office %s"
             % (", ".join(ids), pick))
    global PREFILL
    live, PREFILL, _why = weekend_mode(live, _CURRENT_OFFICE or (ids[0] if ids else ""))
    if _why:
        _log(_why)
    if PREFILL is None:
        PREFILL = False
        return 0
    # THE BOARD IS ON THIS OFFICE'S APPSTREAM ACCOUNT: wait, do not sign in
    # beside it. It has its own browser now, so this is no longer about tabs
    # (`_take_chrome_lock` has the history) -- it is the one login.
    if _board_pass_running():
        _log("the onboarding board is reading ApplicantStream right now -- "
             "not signing in beside it on the same account; the next tick "
             "will push")
        _note_skip("the onboarding board was reading ApplicantStream")
        return 0
    C.APP_DIR.mkdir(parents=True, exist_ok=True)
    LOCK_PATH.write_text(str(time.time()))
    st = _state()
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    st["last_start"] = now_iso
    if multi:
        bo = st.setdefault("by_office", {})
        bo.setdefault(_CURRENT_OFFICE, {})["last_start"] = now_iso
    _save_state(st)
    result, out, guard = "ok", {}, None
    restart_chrome = False
    restart_for_check = False
    # HELD FOR THE WHOLE WALK, and given back in the `finally` below -- so the
    # board pass defers instead of having its tab closed mid-read.
    _took_chrome = _take_chrome_lock()
    try:
        from patchright.sync_api import sync_playwright
        guard = _FocusGuard().start() if scheduled else None
        with sync_playwright() as p:
            browser, ctx, page = _connect(p, background=scheduled, guard=guard)
            if not page:
                result = "no_browser"
                _report_once(result, "could not open Lucy's Chrome for the "
                                     "resume push (nobody logged in?)")
                return 1
            if not sign_in(page, ctx):
                result = "login"
                _report_once(result, "AppStream sign-in failed on the office "
                                     "machine; resumes are not being pushed",
                             LAST_SIGNIN_PAGE)
                try:
                    restart_for_check = check_restart_due(
                        _state().get("last_signin"), _chrome_up_min())
                except Exception:  # noqa: BLE001
                    restart_for_check = False
                return 1
            # IN THE BACKGROUND FOR THE WHOLE WALK (Megan 2026-10-21: "we
            # want it running in the background"), not only the moments
            # after a new tab opens.
            # The walk opens resumes in tabs that never come forward; the
            # guard below is the backstop (oat_processing QUIET_TABS).
            from automations.oat_processing import run as OAT
            OAT.QUIET_TABS = bool(scheduled)
            undo = lambda: None   # noqa: E731
            if scheduled:
                if guard:
                    guard.hold(stand_down=_walled)
                if IS_WINDOWS:
                    undo = _keep_minimized(ctx)
            try:
                out = _walk(page, live, record)
            finally:
                undo()
            try:
                out["chrome"] = browser.version
            except Exception:  # noqa: BLE001
                pass
            out["chrome_up_min"] = _chrome_up_min()
            out["screen_taken"] = int(getattr(guard, "hidden", 0) or 0)
            out["chrome_strays"] = _reap_stray_chrome()
            if out["chrome_strays"]:
                _log("quit %d leftover process(es) of an old Lucy's Chrome"
                     % out["chrome_strays"])
            if not out.get("reached"):
                result = "no_queue_page"
                _report_once(result, "the resume push could not open One App "
                                     "at a time on AppStream")
                return 1
            if out.get("rc") == 2 and out.get("why", "").startswith(
                    ("AppStream shows", "no Office ID")):
                result = "wrong_office"
                _report_once(result, "resume push refused: %s" % out["why"],
                             "Nothing was sent. The login saved on this "
                             "computer is showing another office: fix the "
                             "login, or the number in PUSH_OFFICES.")
                return 1
            _note_wall(bool(out.get("walled")), out.get("office"))
            if out.get("walled"):
                result = "walled"
                if restart_due(int(_state().get("wall_streak") or 0),
                               _chrome_up_min()):
                    restart_chrome = True
            # LEAVE CHROME RUNNING, minimized. The next tick reuses it, so the
            # session and the security check it already passed carry over.
            _log("%s: office %s, %d sent to AI%s"
                 % ("LIVE" if live else "DRY RUN", out.get("office"),
                    out.get("sent", 0),
                    " -- Indeed's check is up" if out.get("walled") else ""))
            return 0 if out.get("rc") == 0 else 1
    except Exception as e:  # noqa: BLE001
        result = "crash"
        if _is_stuck_chrome(e):
            snap = _hang_snapshot()
            _log("HANG SNAPSHOT: " + snap)
            try:
                from automations.icd_alerts import relay as R
                R.report_fault("probe-chrome-hang", "lucy's chrome stopped answering",
                               snap, log=_log, office_key=str(
                                   push_record().get("office_key") or ""))
            except Exception:  # noqa: BLE001
                pass
            # FORCED: this Chrome has stopped answering, so nothing is
            # reading through it productively -- the board included. Waiting
            # for a board pass here would leave a hung browser hung.
            n = _quit_lucy_chrome(force=True)
            _log("Lucy's Chrome would not take orders (%s) -- quit it (%d "
                 "process(es)); the next run starts a fresh one"
                 % (type(e).__name__, n))
        import traceback
        _report_once(result, "resume push crashed: %s" % type(e).__name__,
                     traceback.format_exc())
        return 1
    finally:
        # GIVEN BACK FIRST, before anything else in here can raise: a lock
        # left held blocks every board pass until it goes stale, which is the
        # one failure worse than the collision it prevents.
        if _took_chrome:
            _drop_chrome_lock()
        if restart_chrome:
            n = _quit_lucy_chrome()
            _log("Indeed blocked %d runs in a row -- quit Lucy's Chrome (%d "
                 "process(es)) so the next run starts fresh"
                 % (int(_state().get("wall_streak") or 0), n))
        if restart_for_check:
            n = _quit_lucy_chrome()
            _log("AppStream's security check never passed in this Chrome -- "
                 "quit it (%d process(es)) so the next run starts fresh" % n)
            try:
                st = _state()
                if isinstance(st.get("last_signin"), dict):
                    st["last_signin"]["restarted"] = n
                    _save_state(st)
            except Exception:  # noqa: BLE001
                pass
        if guard:
            guard.stop()
            if guard.hidden:
                _log("gave the screen back %d time(s)" % guard.hidden)
        st = _state()
        st["last_end"] = dt.datetime.now().isoformat(timespec="seconds")
        st["last_result"] = result
        st["last_live"] = bool(live)
        if out:
            day = dt.date.today().isoformat()
            sent = st.get("sent_by_day") or {}
            sent = {k: v for k, v in sent.items() if k >= (
                dt.date.today() - dt.timedelta(days=14)).isoformat()}
            sent[day] = int(sent.get(day, 0)) + int(out.get("sent", 0))
            st["sent_by_day"] = sent
            st["office"] = out.get("office")
            sent_office_today = int(sent[day])
            if multi and _CURRENT_OFFICE:
                ob = st.setdefault("by_office", {}).setdefault(
                    _CURRENT_OFFICE, {})
                osent = {k: v for k, v in (ob.get("sent_by_day") or {}).items()
                         if k >= (dt.date.today()
                                  - dt.timedelta(days=14)).isoformat()}
                osent[day] = int(osent.get(day, 0)) + int(out.get("sent", 0))
                ob["sent_by_day"] = osent
                sent_office_today = int(osent[day])
                if isinstance(out.get("queue_end"), int):
                    ob["queue"] = out["queue_end"]   # for biggest-pile-first
            if out.get("reached") and out.get("office"):
                _file_stats(out, live, sent_office_today, result)
                _file_todo(out, live)
        if result == "ok":
            st.pop("reported", None)    # the next fault is news again
        _save_state(st)
        try:
            LOCK_PATH.unlink()
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Push this office's resumes")
    ap.add_argument("--live", action="store_true",
                    help="really Send to AI (cannot be undone)")
    ap.add_argument("--scheduled", action="store_true",
                    help="what the agent's tick runs: in the background")
    ap.add_argument("--setup", action="store_true",
                    help="nothing to install any more (kept so old "
                         "instructions do not error)")
    ap.add_argument("--check-login", action="store_true",
                    help="sign in to AppStream and stop")
    ap.add_argument("--test-office", default="",
                    help="a DRY test run of this office (batch_kick.json)")
    args = ap.parse_args(argv)
    if args.setup:
        _log("nothing to set up: the push no longer uses Resume Helper")
        return 0
    if args.check_login:
        rc = check_login()
        if rc == NO_CHROME:
            _log("could not open Lucy's Chrome, so the login was not tried")
        return rc
    if args.test_office:
        return push(live=False, scheduled=args.scheduled,
                    force_office=args.test_office)
    return push(live=args.live, scheduled=args.scheduled)


if __name__ == "__main__":
    sys.exit(main())
